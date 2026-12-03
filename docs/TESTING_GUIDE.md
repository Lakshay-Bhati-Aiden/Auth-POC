# Auth POC — Installation, Running and Testing Guide

> Follow this from top to bottom on a fresh Windows machine. Every command is explained **before** it is
> shown. All commands run in the VS Code terminal (PowerShell) inside `C:\dev\auth-poc` unless stated.
> For a quick lookup of any command, see **COMMANDS.md**.

## Contents
1. [What runs where](#1-what-runs-where)
2. [Fresh installation — 14 steps](#2-fresh-installation--14-steps)
3. [Optional: Google sign-in setup](#3-optional-google-sign-in-setup)
4. [Day-to-day: start, stop, restart](#4-day-to-day-start-stop-restart)
5. [Common configuration errors](#5-common-configuration-errors)
6. [Inspecting database records](#6-inspecting-database-records)
7. [Manual testing checklist](#7-manual-testing-checklist)

---

## 1. What runs where

```
┌─ Windows service ─────────────┐   always on in the background
│ PostgreSQL 18 (port 5432)     │
└───────────────────────────────┘
┌─ VS Code terminal 1 ──────────┐   keep open while you work
│ uvicorn app.main:app --reload │   the web server on http://127.0.0.1:8000
└───────────────────────────────┘
┌─ VS Code terminal 2 ──────────┐   your "command" terminal
│ pytest · alembic · psql ·      │
│ python -m scripts.create_admin│
└───────────────────────────────┘
┌─ Browser ─────────────────────┐
│ http://127.0.0.1:8000/  (app) │
│ http://127.0.0.1:8000/docs    │   Swagger UI
└───────────────────────────────┘
```
- Open a second terminal with the **+** button in VS Code's terminal panel. Activate the venv in **each** terminal.
- **Simultaneously required:** PostgreSQL + Uvicorn (for the app and Swagger). **Not** required for `pytest`
  (tests run the app in memory) — only PostgreSQL is.
- Google sign-in additionally needs internet access from your machine.

---

## 2. Fresh installation — 14 steps

### Step 1 — Install prerequisites
| Software | How | Notes |
|---|---|---|
| **Python 3.12** | Installer from python.org | Tick **"Add python.exe to PATH"** |
| **PostgreSQL 18** | EnterpriseDB installer (includes pgAdmin) | Remember the **postgres** superuser password; keep port **5432** |
| **VS Code** | code.visualstudio.com | Install the **Python** extension |
| **Git** (optional) | git-scm.com | For version control |
| **Browser** | Chrome/Edge/Brave | DevTools (F12) are used in the tests |

After installing PostgreSQL, add its tools to your PATH: Windows Settings → *Edit environment variables for
your account* → `Path` → *New* → `C:\Program Files\PostgreSQL\18\bin` → OK. **Restart VS Code.**

### Step 2 — Configure Python
Check that the right Python is found (expected `Python 3.12.x`) and that `psql` works (expected
`psql (PostgreSQL) 18.x`):
```powershell
python --version
psql --version
```

### Step 3 — Create a virtual environment
Creates the private `.venv` folder for this project's packages, then switches the terminal to it (your prompt
gains `(.venv)`):
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```
If PowerShell says *running scripts is disabled*, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`,
answer `Y`, and activate again. In VS Code also pick the interpreter: `Ctrl+Shift+P` → *Python: Select
Interpreter* → `.venv`.

### Step 4 — Install packages
Installs the exact versions listed in `requirements.txt` (FastAPI, SQLAlchemy, Alembic, Argon2, PyJWT,
Authlib, pytest, …). Expected: `Successfully installed …`.
```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### Step 5 — Configure the `.env` file
Copy the documented template to the real settings file (which Git ignores):
```powershell
copy .env.example .env
```
Generate **two different** random secrets (run twice; each prints ~43 characters):
```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
```
Edit `.env` in VS Code and set:

| Variable | Value |
|---|---|
| `DATABASE_URL` | `postgresql+psycopg://aiden_user:YOUR-DB-PASSWORD@localhost:5432/db_auth` (Step 7 creates this user/DB) |
| `JWT_SECRET_KEY` | First generated secret |
| `SESSION_SECRET_KEY` | Second generated secret |
| `REFRESH_COOKIE_SECURE` | `false` (local `http://` only; `true` in production) |
| `TEST_DATABASE_URL` | Same as `DATABASE_URL` but ending in `/db_auth_test` |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Leave empty for now (§3) |

Rules: one `NAME=value` per line, no quotes, no spaces around `=`. The app **refuses to start** with secrets
shorter than 32 characters.

### Step 6 — Start PostgreSQL
The installer registers PostgreSQL as a Windows service that starts automatically. Check it (expected status
`Running`):
```powershell
Get-Service -Name postgresql*
```
If it shows `Stopped`, open PowerShell **as Administrator** and start it with the name shown, e.g.
`Start-Service postgresql-x64-18`.

### Step 7 — Create the application database
Create the app's own database user and a database it owns (each command asks for the **postgres** password;
expected `CREATE ROLE` and `CREATE DATABASE`). Skip the first line if `aiden_user` already exists.
```powershell
psql -U postgres -c "CREATE USER aiden_user WITH PASSWORD 'YOUR-DB-PASSWORD';"
psql -U postgres -c "CREATE DATABASE db_auth OWNER aiden_user;"
```
Use the same password in `DATABASE_URL`.

### Step 8 — Run Alembic migrations
Creates all 8 tables (plus `alembic_version`) in `db_auth` by running the 4 migration files in order. You'll
see one `Running upgrade … -> …` line per migration.
```powershell
alembic upgrade head
alembic current
```
`alembic current` should print `5b09919592b5 (head)`.

### Step 9 — Seed data
The 4th migration **is** the seed: it already inserted 3 departments, 3 roles, 7 permissions and the
role→permission links in Step 8. Verify (expected `admin`, `employee`, `manager`):
```powershell
psql -U aiden_user -d db_auth -c "SELECT name FROM roles ORDER BY name;"
```

### Step 10 — Create the initial administrator
Registration always creates employees, so the first admin is created from the command line. It asks for email,
full name and the password twice (typing is hidden). Expected: `Admin created: admin@example.com (id 1)`.
```powershell
python -m scripts.create_admin
```
Password rules: 12–128 characters and must not contain the part of the email before `@` (e.g. "admin").

### Step 11 — Start the FastAPI application
Starts the web server; `--reload` restarts it when you save a `.py` file. **Keep this terminal open.**
Expected: `Uvicorn running on http://127.0.0.1:8000` and `Application startup complete.`
```powershell
uvicorn app.main:app --reload
```
Quick check from terminal 2 (expected `{"status":"ok","database":"ok"}`):
```powershell
curl.exe http://127.0.0.1:8000/api/health
```

### Step 12 — Open the frontend
Browse to **`http://127.0.0.1:8000/`** (always `127.0.0.1`, not `localhost` — cookies belong to one exact
host). Sign in with the admin account → you land on `app.html` with your profile and the *People* table.

### Step 13 — Access Swagger UI
Browse to **`http://127.0.0.1:8000/docs`**. Click **Authorize 🔒**, enter the admin email as `username` and the
password, leave client fields empty, **Authorize**, **Close**. Every endpoint now has a working **Try it out**.

### Step 14 — Run automated tests
Create the separate test database once (expected `CREATE DATABASE`), then run pytest from terminal 2
(expected `18 passed`). The server can keep running.
```powershell
psql -U postgres -c "CREATE DATABASE db_auth_test OWNER aiden_user;"
pytest
```
The tests build tables in `db_auth_test` automatically and **never touch `db_auth`**.

---

## 3. Optional: Google sign-in setup

1. Go to **console.cloud.google.com** with a Google account that has **2-Step Verification** turned on
   (otherwise you'll see *"Google Cloud access blocked"*). Dismiss any free-trial banner — no billing is needed.
2. Project picker (top bar) → **New Project** (e.g. `auth-poc`) → **Create** → select it.
3. Open **Google Auth Platform** (`https://console.cloud.google.com/auth/overview`) → **Get started**:
   App name (e.g. `Auth POC`), support email, Audience **External**, contact email, accept the policy → **Create**.
4. **Clients** → **Create client** → *Web application* → name (e.g. `Auth local dev`) → leave *JavaScript
   origins* empty → *Authorized redirect URIs* → add exactly
   `http://127.0.0.1:8000/api/auth/oauth/google/callback` → **Create**.
5. Copy the **Client ID** and **Client secret** into `.env` (`GOOGLE_CLIENT_ID=…`, `GOOGLE_CLIENT_SECRET=…`).
   The secret is shown only once (if lost: open the client → *Add secret*).
6. Restart Uvicorn (`Ctrl+C`, run again). Check (expected `True`):
   ```powershell
   python -c "from app.core.oauth import google_enabled; print(google_enabled())"
   ```
7. On `http://127.0.0.1:8000/` click **Sign in with Google**.

Apps that request only `openid email profile` don't need a test-user list; you may still add yourself under
**Audience → Test users**. New Google settings can take a few minutes to start working.

---

## 4. Day-to-day: start, stop, restart

| Task | How |
|---|---|
| Start working | Terminal 1: `.venv\Scripts\Activate.ps1` → `uvicorn app.main:app --reload`. Terminal 2: activate the venv. |
| Stop the server | Click terminal 1 → `Ctrl+C` (wait for `Finished server process`) |
| Restart the server | `Ctrl+C`, then `uvicorn app.main:app --reload` again |
| **Must restart?** | After editing **`.env`** (read only at startup). After installing packages. Not after saving `.py` files (auto-reload). Not after editing `frontend/` files (served fresh — just reload the browser with `Ctrl+F5`). |
| After pulling new migrations | `alembic upgrade head` (server can keep running) |
| Server seems to run old code | `netstat -ano \| findstr :8000` → more than one `LISTENING` PID → `taskkill /PID <pid> /F` → start again |

(In the last row, type the command without the backslash: `netstat -ano | findstr :8000`.)

---

## 5. Common configuration errors

| You see | Cause | Fix |
|---|---|---|
| `database_url  Field required` at startup | `DATABASE_URL` missing from `.env`, or the server was started outside the project folder | Fix `.env`; start from `C:\dev\auth-poc` |
| `jwt_secret_key … at least 32 characters` (or `session_secret_key`) | Placeholder secret | Generate with `secrets.token_urlsafe(32)` |
| `password authentication failed for user "aiden_user"` | Wrong password in `DATABASE_URL` | Correct it (URL-encode special characters) |
| `database "db_auth" does not exist` | Step 7 skipped | Create the database |
| `connection refused` / health 503 | PostgreSQL service stopped | `Get-Service -Name postgresql*` → start it |
| `relation "users" does not exist` | Migrations not applied | `alembic upgrade head` |
| `RuntimeError: Seed data missing: the 'employee' role was not found` on register | Seed migration not applied | `alembic upgrade head` |
| `'psql' is not recognized` | PostgreSQL `bin` not on PATH | Add it; restart VS Code |
| `ModuleNotFoundError: No module named 'app'` | Wrong folder, or `python scripts/create_admin.py` | Run from the project root; use `python -m scripts.create_admin` |
| After login, the app sends you back to the login page; `/refresh` says "No refresh token" | Secure cookie refused on http, or mixing `localhost`/`127.0.0.1` | `REFRESH_COOKIE_SECURE=false`, restart, use `127.0.0.1` only |
| `/refresh` → 403 `Origin not allowed` | App opened on a different host/port | Use `http://127.0.0.1:8000` |
| `{"detail":"Google sign-in is not configured"}` | Google ID/secret missing | §3 step 5, restart |
| Google: `Error 400: redirect_uri_mismatch` | Console URI ≠ `http://127.0.0.1:8000/api/auth/oauth/google/callback` | Fix it character by character; wait a few minutes |
| Google: `Error 401: invalid_client` | Wrong ID/secret | Fix `.env`, restart |
| pytest: `RuntimeError: Set TEST_DATABASE_URL in .env …` | Line missing, or name lacks `db_auth_test` | Add the line |
| pytest: `database "db_auth_test" does not exist` | Test DB not created | Step 14 |

---

## 6. Inspecting database records

Open psql on the app database:
```powershell
psql -U aiden_user -d db_auth
```
Useful queries (end each with `;`, quit with `\q`):

```sql
-- people with department and role
SELECT u.id, u.email, d.name AS dept, r.name AS role, u.is_active
FROM users u
LEFT JOIN departments d ON d.id = u.department_id
LEFT JOIN user_roles ur ON ur.user_id = u.id
LEFT JOIN roles r ON r.id = ur.role_id
ORDER BY u.id;

-- latest sessions (hash prefix only)
SELECT id, user_id, left(token_hash, 12) AS hash_start, expires_at, revoked_at
FROM refresh_tokens ORDER BY id DESC LIMIT 5;

-- department ids (the UI shows ids)
SELECT id, name FROM departments;
```
More queries: COMMANDS.md §6. pgAdmin works too, but it shows only the **last** statement's result when you
run several at once.

---

## 7. Manual testing checklist

### 7.0 Test data setup (once)

You need an admin (Step 10) plus three users. Do it **through the API** in Swagger, authorized as the admin:

1. **Register three users** — `POST /api/auth/register` (no login needed), one at a time, with your own
   12+ character passwords that don't contain the name:
   `neha@example.com`, `ravi@example.com`, `sara@example.com`.
2. **Find ids:** `GET /api/users` (as admin) and `SELECT id, name FROM departments;` in psql.
3. **Departments:** `PATCH /api/users/{neha_id}` `{"department_id": <Engineering id>}`; same for Ravi;
   `PATCH /api/users/{sara_id}` `{"department_id": <Sales id>}`.
4. **Make Ravi a manager:** `PUT /api/users/{ravi_id}/roles` `{"roles": ["manager"]}`.

Result: admin (no dept), Ravi = manager/Engineering, Neha = employee/Engineering, Sara = employee/Sales.

In each check below: **Action → Endpoint → Expected status → Expected response → DB change → Why it proves it.**
Keep DevTools (F12) open on the **Network** tab with **Preserve log** ticked.

### ✅ 1. Register a user
| | |
|---|---|
| Action | Swagger `POST /api/auth/register` `{"email":"test1@example.com","full_name":"Test One","password":"<12+ chars>"}`; then repeat the same email; then add `"role":"admin"` |
| Endpoint | `POST /api/auth/register` |
| Status | **201**; repeat → **409**; extra field → **422** |
| Response | `UserOut` (id, email, full_name, …, `is_active: true`) — **no `password_hash`**; `{"detail":"Email already registered"}`; 422 list with `"Extra inputs are not permitted"` |
| DB | `users` +1 row (hash starts `$argon2id$`); `user_roles` +1 (employee) |
| Proves | Validation, Argon2id hashing, default role, duplicate protection, no self-chosen role, response allowlist |

### ✅ 2. Log in with email and password
| | |
|---|---|
| Action | `http://127.0.0.1:8000/` → Neha's email/password → **Sign in**. Then try a wrong password, and an unknown email |
| Endpoint | `POST /api/auth/login` (form data) → then `POST /api/auth/refresh` and `GET /api/me` from `app.html` |
| Status | **200**; wrong password **401**; unknown email **401** |
| Response | `{"access_token":"eyJ…","token_type":"bearer","expires_in":900}` + response header `set-cookie: refresh_token=…; HttpOnly; Max-Age=604800; Path=/api/auth; SameSite=strict`; both failures → `{"detail":"Invalid email or password"}` |
| DB | `users.last_login_at` updated; `refresh_tokens` +1 at login, then rotated by `app.html` (old row `revoked_at` set, +1 new) |
| Proves | Credential check, generic errors (no enumeration), session start, cookie flags. In the Console, `document.cookie` does **not** show `refresh_token` (HttpOnly) |

### ✅ 3. Log in with Google (requires §3)
| | |
|---|---|
| Action | Log out → **Sign in with Google** → choose an account. Repeat once. Then press **Cancel** at Google |
| Endpoints | `GET /api/auth/oauth/google/login` → Google → `GET /api/auth/oauth/google/callback` |
| Status | `/login` **302** (to `accounts.google.com`, URL contains `state`, `nonce`, `code_challenge`, `code_challenge_method=S256`); `/callback` **303** to `/app.html`; Cancel → **303** to `/?error=google_failed` |
| Response | Lands on `app.html` as an employee (new account) or as the existing user (verified email match); Cancel → "Google sign-in didn't complete. Please try again." |
| DB | New person: `users` +1 (`password_hash` NULL), `user_roles` +1, `user_identities` +1; second sign-in: no new user/identity, just `last_login_at` + a refresh row |
| Proves | OIDC with PKCE/state/nonce; matching by `sub`; verified-email linking; same session model as password login |

### ✅ 4. Retrieve `/api/me`
| | |
|---|---|
| Action | Swagger, authorized as Neha → `GET /api/me`; then Logout in the Authorize dialog and try again |
| Endpoint | `GET /api/me` |
| Status | **200**; without a token **401** |
| Response | Profile + `"roles":["employee"]`, `"permissions":["profile:update"]`; `{"detail":"Not authenticated"}` |
| DB | None (reads only) |
| Proves | Bearer authentication; roles/permissions computed from the DB |

### ✅ 5. Create users
| | |
|---|---|
| Action | As admin: `POST /api/users` `{"email":"arjun@example.com","full_name":"Arjun","password":"<12+>","department_id":<Sales id>}`; then same email; then `"roles":["superuser"]`; then `"department_id":999`; then as Ravi |
| Endpoint | `POST /api/users` |
| Status | **201**; **409**; **400**; **400**; Ravi **403** |
| Response | `UserOut` (department set); `Email already registered`; `Unknown role(s): superuser`; `Department does not exist`; `You do not have permission to do this` |
| DB | `users` +1, `user_roles` +1 (employee) only for the first call |
| Proves | `users:create` permission, data checks, default role |

### ✅ 6. Assign roles
| | |
|---|---|
| Action | As admin: `GET /api/roles`; `PUT /api/users/{sara_id}/roles` `{"roles":["manager"]}`; then `{"roles":[]}`; then your **own** id |
| Endpoints | `GET /api/roles`, `PUT /api/users/{id}/roles` |
| Status | **200**; **200**; **422**; **403** |
| Response | 3 roles with permissions; `{"user_id":…, "roles":["manager"]}`; validation error; `You cannot change your own roles` |
| DB | `user_roles` for Sara: old row deleted, manager row inserted |
| Proves | `roles:manage`, replace semantics, self-guard. Sara's **existing** token immediately has manager permissions (check her `/api/me`). Set her back to `employee` afterwards |

### ✅ 7. Retrieve users within scope
| | |
|---|---|
| Action | Log in to the app as Ravi; then as admin; as Neha |
| Endpoint | `GET /api/users` |
| Status | Ravi **200**; admin **200**; Neha **403** (no table shown in the UI) |
| Response | Ravi: only Engineering users ("Your department"); admin: everyone ("Everyone") |
| DB | None |
| Proves | Permission check + department scope on lists |

### ✅ 8. Update user details
| | |
|---|---|
| Action | As Ravi in the app: **Edit** on Neha → the dialog shows only Phone and Job title → set Job title → **Save** |
| Endpoint | `PATCH /api/users/{neha_id}` `{"job_title":"Senior Engineer"}` |
| Status | **200** |
| Response | `UserOut` with the new title; the table reloads |
| DB | `users.job_title` and `updated_at` changed for Neha |
| Proves | Field rules per role; only changed fields are sent |

### ✅ 9. Attempt unauthorized field updates
| | |
|---|---|
| Action | (a) As Ravi, in the Console: `const {api} = await import("/js/api.js"); const r = await api("/api/users/NEHA_ID", {method:"PATCH", headers:{"Content-Type":"application/json"}, body: JSON.stringify({is_active:false})}); [r.status, await r.json()]` (b) As Neha in Swagger: `PATCH /api/me` `{"is_active": false}` (c) `PATCH /api/me` `{"phone":"call me"}` |
| Endpoints | `PATCH /api/users/{id}`, `PATCH /api/me` |
| Status | (a) **403** (b) **422** (c) **422** |
| Response | (a) `You may not change: is_active` (b) `Extra inputs are not permitted` (c) pattern error |
| DB | No change |
| Proves | Field-level authorization (server-side, even when the UI is bypassed) and mass-assignment protection |

### ✅ 10. Attempt cross-department access
| | |
|---|---|
| Action | As Ravi (Swagger): `GET /api/users/{sara_id}`, `GET /api/users/999999`, `PATCH /api/users/{sara_id}` `{"job_title":"x"}` |
| Endpoints | `GET` / `PATCH /api/users/{id}` |
| Status | **404**, **404**, **404** |
| Response | All `{"detail":"User not found"}` — identical |
| DB | No change |
| Proves | Object-level authorization (no IDOR) and no information leak about other departments |

### ✅ 11. Attempt privilege escalation
| | |
|---|---|
| Action | As Neha: `PUT /api/users/{neha_id}/roles` `{"roles":["admin"]}`; `PATCH /api/me` `{"roles":["admin"]}`; `POST /api/auth/register` with `"role":"admin"`. As admin: `PATCH /api/users/{admin_id}` `{"is_active":false}` |
| Status | **403**; **422**; **422**; **403** |
| Response | `You do not have permission to do this`; extra-field errors; `Use PATCH /api/me to edit your own profile` |
| DB | No change |
| Proves | Role endpoints need `roles:manage`; schemas don't contain `roles`; no self-edit. (The `users:create`-without-`roles:manage` case is proven by automated test `test_users_create_cannot_be_used_to_make_an_admin`.) |

### ✅ 12. Test access-token expiration
| | |
|---|---|
| Action | Set `ACCESS_TOKEN_EXPIRE_MINUTES=1` in `.env`, restart Uvicorn, log in to the app, wait ~70 s, click **Edit → Save** on a row (as admin/manager). In Swagger: authorize, wait, call `GET /api/me`. **Set it back to 15 and restart.** |
| Endpoints | Any API call → `POST /api/auth/refresh` → retry |
| Status | App: first call **401** `Token expired`, then `/refresh` **200**, then the retry **200** (visible in Network). Swagger: **401** `Token expired` (Swagger doesn't refresh) |
| DB | One rotation in `refresh_tokens` |
| Proves | Short-lived tokens and silent refresh in `api.js` |

### ✅ 13. Test refresh-token rotation
| | |
|---|---|
| Action | On `app.html`, press **F5** three times; watch Network and DevTools → Application → Cookies |
| Endpoint | `POST /api/auth/refresh` on each load |
| Status | **200** each time |
| Response | New `access_token`; a **different** `refresh_token` cookie value each time |
| DB | Per reload: previous row `revoked_at` set + one new row (`SELECT … FROM refresh_tokens ORDER BY id DESC LIMIT 5;`) |
| Proves | Single-use rotation with sliding expiry |

### ✅ 14. Test refresh-token reuse detection
| | |
|---|---|
| Action | Copy the current `refresh_token` cookie value → press F5 (rotates it) → in terminal 2: `curl.exe -i -X POST http://127.0.0.1:8000/api/auth/refresh -H "Cookie: refresh_token=PASTE_OLD_VALUE"` → then press F5 in the app |
| Endpoint | `POST /api/auth/refresh` |
| Status | curl **401**; the app then also gets **401** and returns to the login page |
| Response | `{"detail":"Refresh token reuse detected; please log in again"}` |
| DB | **Every** active row of that user gets `revoked_at` |
| Proves | Stolen tokens become useless; the theft is contained |

### ✅ 15. Test logout
| | |
|---|---|
| Action | **Log out** in the app; check Cookies; press **Back**; `curl.exe -i -X POST http://127.0.0.1:8000/api/auth/refresh -H "Origin: https://evil.example"` |
| Endpoint | `POST /api/auth/logout` |
| Status | **204**; back on `app.html` → `/refresh` **401** → login page; curl **403** |
| Response | Cookie removed; `No refresh token`; `Origin not allowed` |
| DB | The session row's `revoked_at` set (row **kept**, not deleted) |
| Proves | Server-side revocation, cookie clearing, Origin check. ⚠️ An access token copied **before** logout still works until it expires (≤15 min) — by design of stateless JWTs |

### ✅ 16. Test account deactivation
| | |
|---|---|
| Action | Browser 1: log in as Neha. Browser 2 (or private window): log in as admin → **Edit** Neha → untick **Active** → **Save**. Back in browser 1, press F5. Then try to log in as Neha. Finally reactivate her |
| Endpoints | `PATCH /api/users/{neha_id}` `{"is_active": false}`; then Neha's `/api/auth/refresh`; `POST /api/auth/login` |
| Status | **200**; Neha's refresh **401** (`Credentials no longer valid`) → login page; login **403** |
| Response | Table shows "Deactivated"; "This account is deactivated." |
| DB | `users.is_active = false`; Neha's session row revoked on her refresh attempt |
| Proves | Deactivation applies immediately because every request reloads the user; no DELETE needed |

### ✅ 17. Run all 18 automated tests
| | |
|---|---|
| Action | Terminal 2: `pytest -v` |
| Status | `18 passed` |
| DB | Only `db_auth_test` is touched (users emptied before each test) |
| Proves | Every rule above is re-checked automatically in seconds |

The 18 tests: `test_smoke.py` (2) — `test_health`, `test_register_then_login_sets_refresh_cookie`;
`test_sessions.py` (6) — `test_wrong_password_and_unknown_email_look_the_same`,
`test_me_requires_a_valid_token`, `test_refresh_rotates_and_reuse_revokes_everything`,
`test_logout_revokes_token_and_clears_cookie`, `test_refresh_rejects_foreign_origin`,
`test_deactivated_user_cannot_refresh`; `test_authorization.py` (10) —
`test_employee_cannot_list_users_or_roles`, `test_manager_sees_only_own_department`,
`test_out_of_scope_user_looks_exactly_like_a_missing_user`, `test_admin_sees_everyone`,
`test_manager_field_rules`, `test_nobody_edits_themselves_through_the_users_endpoint`,
`test_profile_update_blocks_mass_assignment`, `test_role_change_applies_to_an_existing_token`,
`test_admin_cannot_change_own_roles_or_assign_unknown_ones`, `test_users_create_cannot_be_used_to_make_an_admin`.

**Prove the tests protect you:** temporarily add `"is_active"` to `MANAGER_FIELDS` in
`app/services/user_service.py`, run `pytest` → `test_manager_field_rules` fails; undo the change → all pass.
EOF
wc -l /mnt/user-data/outputs/auth-poc/docs/TESTING_GUIDE.md