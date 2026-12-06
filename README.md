# Auth POC

A proof of concept for **authentication and authorization** in a web application with users,
departments and roles.
Users sign in with a password or with **Google (OpenID Connect)**, get short-lived access tokens plus a
rotating refresh token in an HttpOnly cookie, and can only see and change what their **role-based
permissions**, **department** and **field rules** allow.

---

## Stack

| Layer | Technology |
|---|---|
| API | Python 3.12, FastAPI, Uvicorn |
| Database | PostgreSQL 18, SQLAlchemy 2 (ORM), Alembic (migrations + seed data) |
| Validation | Pydantic v2, pydantic-settings (`.env`) |
| Passwords | Argon2id (`argon2-cffi`) |
| Tokens | JWT access tokens (`PyJWT`, HS256), opaque refresh tokens (SHA-256 hashed in the DB) |
| External login | Google OIDC via Authlib (Authorization Code + PKCE) |
| Frontend | Plain HTML, CSS and JavaScript modules, served by FastAPI |
| Tests | pytest + FastAPI `TestClient` against a separate test database |

## Features

- Register, log in, log out; Google sign-in with safe account linking
- Access token (15 min, in JS memory) + refresh token (7 days, HttpOnly cookie, single-use rotation)
- Refresh-token **reuse detection** (a replayed token revokes every session of that user)
- RBAC with four checks: logged in → permission → department scope → allowed fields
- Admin tools: create users, assign roles, edit users; a CLI to create the first admin
- 18 automated tests covering the security rules

---

## Documentation — read in this order

Six guides in [`docs/`](docs/) explain the project in depth. They're written for someone learning backend
development and security, and they only describe what the code actually does.

| Step | Read | Use it to… | When |
|:-:|---|---|---|
| 1 | **README.md** (this file) | Get the overview, run the app, run the tests | First |
| 2 | [`docs/TESTING_GUIDE.md`](docs/TESTING_GUIDE.md) | Install everything from scratch in 14 steps, learn what runs in which terminal, fix common setup errors, then work through the 17-item manual test checklist | When setting up a new machine, and to see every feature working |
| 3 | [`docs/ARCHITECTURE_AND_EXECUTION_FLOW.md`](docs/ARCHITECTURE_AND_EXECUTION_FLOW.md) | See **how everything connects**, step by step: the big picture, each component, how the files talk to each other, the life of one request, the nine main flows, authorization, the database, and one complete example from login to a new user's first login | Once the app runs, before reading the code |
| 4 | [`docs/ARCHITECTURE_DEEP_DIVE.md`](docs/ARCHITECTURE_DEEP_DIVE.md) | Go deeper into the same architecture: the data and its **format** between every pair of files, the **full life of the access and refresh tokens** (storage, rotation, reuse detection, refresh across tabs), Google sign-in, authorization and the database, with a function card for each important function and one complete end-to-end story | After step 3, when you want every detail |
| 5 | [`docs/AUTH_POC_COMPLETE_GUIDE.md`](docs/AUTH_POC_COMPLETE_GUIDE.md) | Understand **how and why** it was built, stage by stage: config, database, authentication, authorization, sessions, frontend, Google, tests — plus a file-by-file reference and interview questions | Once the app runs |
| 6 | [`docs/SECURITY_DESIGN.md`](docs/SECURITY_DESIGN.md) | See what each security choice protects against, where it's implemented, what breaks if it's wrong, and what production still needs | Before reviews, interviews or going live |
| — | [`docs/COMMANDS.md`](docs/COMMANDS.md) | Look up any command (venv, PostgreSQL, Alembic, server, pytest, Git, debugging) with its expected output | Keep it open the whole time |
| — | [`docs/architecture-explorer.html`](docs/architecture-explorer.html) | Click through the same flows interactively: watch a request move between the files, with the real code and SQL at each step (open the file in a browser) | Alongside step 3 |

**Quick finder**

| I want to… | Go to |
|---|---|
| Run the app on a new computer | `TESTING_GUIDE.md` §2 |
| Find a command | `COMMANDS.md` |
| Know what a file or function does | `AUTH_POC_COMPLETE_GUIDE.md` §12 |
| See how the parts connect | `ARCHITECTURE_AND_EXECUTION_FLOW.md` §1–§3 |
| Follow a request (e.g. `PATCH /api/users/{id}`) end to end | `ARCHITECTURE_AND_EXECUTION_FLOW.md` §4, §5H |
| Understand a 401 / 403 / 404 / 422 | `ARCHITECTURE_AND_EXECUTION_FLOW.md` §4.3, §6 |
| See which SQL runs and when | `ARCHITECTURE_AND_EXECUTION_FLOW.md` §7.4–§7.6 |
| See what data, in what format, passes between files | `ARCHITECTURE_DEEP_DIVE.md` §1–§2 |
| Follow the access and refresh tokens through their whole life | `ARCHITECTURE_DEEP_DIVE.md` §4–§5 |
| Understand Google sign-in step by step | `ARCHITECTURE_DEEP_DIVE.md` §6 |
| See which model each function uses, with which SQLAlchemy method, and when | `ARCHITECTURE_DEEP_DIVE.md` §9.3 |
| See which page and which click reads or writes which table | `ARCHITECTURE_DEEP_DIVE.md` §9.4 |
| Fix a setup error | `TESTING_GUIDE.md` §5, `COMMANDS.md` §16 |
| Prepare for an interview | `AUTH_POC_COMPLETE_GUIDE.md` §15, `SECURITY_DESIGN.md` |

> The Mermaid diagrams render on GitHub. In VS Code, install the *Markdown Preview Mermaid Support*
> extension and open a file with `Ctrl+Shift+V`.

---

## Running the application

Windows + PowerShell, from the project folder. Full explanations: [`docs/TESTING_GUIDE.md`](docs/TESTING_GUIDE.md).

**Prerequisites:** Python 3.12, PostgreSQL 18 (with `psql` on your PATH), VS Code.

### First-time setup (once)

```powershell
# 1. Virtual environment + packages
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Database user and database (each asks for the postgres password)
psql -U postgres -c "CREATE USER aiden_user WITH PASSWORD 'choose-a-password';"
psql -U postgres -c "CREATE DATABASE db_auth OWNER aiden_user;"

# 3. Settings: copy the template, then generate two different secrets
copy .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(32))"
```
Edit `.env`: set `DATABASE_URL` (your password), `JWT_SECRET_KEY` and `SESSION_SECRET_KEY` (the two secrets),
and `REFRESH_COOKIE_SECURE=false` (local `http` only).

```powershell
# 4. Create the tables and seed data (departments, roles, permissions)
alembic upgrade head

# 5. Create the first admin (asks for email, name and a hidden password)
python -m scripts.create_admin
```

### Every day

| Terminal | Command | Keep it running? |
|---|---|---|
| **1 — server** | `.venv\Scripts\Activate.ps1` then `uvicorn app.main:app --reload` | Yes. Wait for `Application startup complete.` |
| **2 — commands** | `.venv\Scripts\Activate.ps1` then `pytest`, `alembic`, `psql`, … | — |

| Open | URL |
|---|---|
| The app (login page) | **http://127.0.0.1:8000** |
| Swagger UI (try every endpoint) | **http://127.0.0.1:8000/docs** |
| Health check | http://127.0.0.1:8000/api/health → `{"status":"ok","database":"ok"}` |

- **Stop** the server: `Ctrl+C` in terminal 1. **Restart** it after editing `.env` (it's only read at startup).
  Saving `.py` files reloads automatically; frontend files just need a browser refresh.
- Use **`127.0.0.1`** everywhere (not `localhost`): cookies belong to one exact host, and the Origin check and
  the Google redirect URI expect `127.0.0.1:8000`.

## Google sign-in (optional)

The app runs without it; the Google endpoints then answer "not configured".

1. Google Cloud console (your account needs **2-Step Verification** turned on) → create a project.
2. **Google Auth Platform** → **Get started**: app name, support email, Audience **External**.
3. **Clients** → **Create client** → **Web application** → Authorized redirect URI, exactly:
   `http://127.0.0.1:8000/api/auth/oauth/google/callback`
4. Copy the Client ID and Client secret into `.env` (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`).
   The secret is shown only once. Never commit `.env`.
5. Restart Uvicorn and use **Sign in with Google** on the login page.

Step by step: [`docs/TESTING_GUIDE.md`](docs/TESTING_GUIDE.md) §3.

## Testing the application

### Automated tests (pytest)

One-time preparation — a **separate** test database, so tests never touch your real data:
```powershell
psql -U postgres -c "CREATE DATABASE db_auth_test OWNER aiden_user;"
```
Add to `.env`:
```
TEST_DATABASE_URL=postgresql+psycopg://aiden_user:YOUR-PASSWORD@localhost:5432/db_auth_test
```
Run (the server doesn't need to be running):

| Command | Runs | Expected |
|---|---|---|
| `pytest` | All 18 tests | `18 passed` |
| `pytest -v` | All, one line per test | `… PASSED` × 18 |
| `pytest tests/test_sessions.py` | Login, rotation, reuse detection, logout, Origin, deactivation (6) | `6 passed` |
| `pytest tests/test_authorization.py` | Permissions, department scope, field rules, roles, privilege escalation (10) | `10 passed` |
| `pytest tests/test_smoke.py` | Health + register/login (2) | `2 passed` |
| `pytest -x` | Stop at the first failure | — |

The tests build the tables in `db_auth_test` automatically and refuse to run unless the database name contains
`db_auth_test` (they empty the `users` table before every test).

### Manual tests (browser + Swagger)

1. **Create test accounts** — as admin in Swagger: register `neha@`, `ravi@`, `sara@example.com`
   (`POST /api/auth/register`); put Neha and Ravi in Engineering and Sara in Sales
   (`PATCH /api/users/{id}` `{"department_id": …}`); make Ravi a manager (`PUT /api/users/{id}/roles`
   `{"roles": ["manager"]}`).
2. **Try each role in the app** (http://127.0.0.1:8000):

| Sign in as | You should see |
|---|---|
| Neha (employee) | Only her profile — no People table |
| Ravi (manager) | People: **Engineering only**; *Edit* shows just Phone and Job title |
| Admin | People: **everyone**; *Edit* shows all fields including *Active* |

3. **Check the security rules** (expected status in brackets): Ravi opening Sara via
   `GET /api/users/{sara_id}` (**404**); Ravi setting `is_active` on Neha (**403**); Neha sending
   `{"is_active": false}` to `PATCH /api/me` (**422**); refreshing the page rotates the cookie
   (DevTools → Application → Cookies); replaying an old refresh cookie with curl (**401** "reuse detected");
   logging out (**204**, cookie gone); deactivating a user (**401** on their next request, **403** at login).

The complete 17-item checklist — action, endpoint, expected status, response, database change and what each
result proves — is in [`docs/TESTING_GUIDE.md`](docs/TESTING_GUIDE.md) §7.

---

## Project structure

```
auth-poc/
├── alembic/              migrations: schema + seed data
├── app/
│   ├── core/             config, security (hashing, JWT, refresh tokens), cookies, OAuth client, Principal
│   ├── db/               SQLAlchemy Base (naming conventions) + session
│   ├── dependencies/     get_current_user, require_any_permission, check_origin
│   ├── models/           8 tables
│   ├── repositories/     database queries only
│   ├── routers/          HTTP endpoints (thin)
│   ├── schemas/          Pydantic request/response shapes = allowlists
│   ├── services/         business and security rules
│   └── main.py           app, middleware, routers, static frontend
├── frontend/             index.html (login), app.html, css/, js/ (api.js, auth.js, app.js)
├── docs/                 the 6 guides + architecture-explorer.html (see "Documentation")
├── scripts/              create_admin.py
├── tests/                conftest.py + smoke, session and authorization tests
├── .env.example          every setting, documented (no secrets)
├── alembic.ini · pytest.ini · requirements.txt
```

Request flow: **router → service → repository → model**, with `core/` used by all layers.

**Tables:** `departments`, `users`, `roles`, `permissions`, `user_roles`, `role_permissions`,
`refresh_tokens`, `user_identities`.

## API endpoints

| Method & path | Who can call it |
|---|---|
| `GET /api/health` | Anyone |
| `POST /api/auth/register`, `POST /api/auth/login` | Anyone |
| `POST /api/auth/refresh`, `POST /api/auth/logout` | Refresh-cookie holder; Origin must be allowed |
| `GET /api/auth/oauth/google/login`, `.../callback` | Anyone (browser goes to Google and back) |
| `GET /api/me` | Any logged-in user |
| `PATCH /api/me` | `profile:update` — only `full_name`, `phone` |
| `GET /api/users`, `GET /api/users/{id}` | `users:read:all`, or `users:read:dept` (own department; others → 404) |
| `PATCH /api/users/{id}` | `users:update:all` or `users:update:dept`, with field rules (below) |
| `POST /api/users` | `users:create`; any role other than `employee` also needs `roles:manage` |
| `GET /api/roles`, `PUT /api/users/{id}/roles` | `roles:manage` |

## Roles and permissions (seed data)

| Permission | employee | manager | admin |
|---|:-:|:-:|:-:|
| `profile:update` | ✓ | ✓ | ✓ |
| `users:read:dept` | | ✓ | |
| `users:update:dept` | | ✓ | |
| `users:read:all` | | | ✓ |
| `users:update:all` | | | ✓ |
| `users:create` | | | ✓ |
| `roles:manage` | | | ✓ |

**Field rules for `PATCH /api/users/{id}`:** managers may change `phone`, `job_title` (own department
only); admins may change `full_name`, `phone`, `job_title`, `department_id`, `is_active`. Nobody edits
themselves through this endpoint (use `/api/me`). Email, password and roles are never editable here.

Admins **assign** roles through the API; which permissions a role has is defined in **migrations**,
so policy changes go through code review.

---

## Security design

### Tokens and cookies

| | Access token | Refresh token |
|---|---|---|
| Format | JWT (HS256): `sub`, `type`, `iat`, `exp`, `jti` | 256-bit random string, meaningless on its own |
| Lifetime | 15 minutes | 7 days, sliding |
| Browser storage | JS memory only (never localStorage) | Cookie: `HttpOnly`, `Secure`, `SameSite=Strict`, `Path=/api/auth` |
| Server storage | None (stateless) | SHA-256 hash in `refresh_tokens` |
| Used for | `Authorization: Bearer` on every API call | Only `/refresh` and `/logout` |

- **Rotation:** every refresh revokes the old token and issues a new one, in one transaction.
- **Reuse detection:** a revoked token presented again → all of that user's sessions are revoked.
- **Race safety:** `SELECT … FOR UPDATE` on the token row; the frontend shares one refresh per tab and
  uses the Web Locks API across tabs.
- **CSRF:** `SameSite=Strict` plus an `Origin` allowlist on the cookie endpoints; API calls use Bearer
  headers, which browsers never attach automatically.
- **Deactivation and role changes apply immediately:** the user, their permissions and their department
  are read from the database on every request — never trusted from the token.

### Passwords

Argon2id with automatic re-hashing when parameters change. Unknown emails are checked against a dummy
hash so response timing doesn't reveal which emails exist, and both cases return the same message.

### Authorization (in order)

1. **Logged in** — valid, unexpired access token for an active user → otherwise **401**
2. **Permission** — `require_any_permission(...)` on the endpoint → otherwise **403**
3. **Scope** — managers only reach their own department; out-of-scope records return **404**, exactly
   like missing ones, so IDs can't be probed
4. **Fields** — request schemas use `extra="forbid"` (unknown fields → **422**); per-role field
   allowlists in the service (forbidden fields → **403**)

Plus: no self-edit or self-role-change, and no privilege escalation through `users:create`.

### Google sign-in (OIDC)

`state` (CSRF), `nonce` (replay), PKCE S256 (stolen code), ID token signature/issuer/audience/expiry
checked by Authlib, redirect URI taken from settings (never from the `Host` header). Accounts are
matched by Google's permanent `sub`; an existing account is linked only when Google says the email is
**verified**. Any failure sends the browser back to the login page with a fixed error code.

### Frontend

Data is only written with `textContent` (never `innerHTML`); no inline scripts (ready for a strict
CSP); error messages come from a fixed list, never from URL text. Validation errors returned by the API
don't echo submitted values.

---

## Known limitations / production checklist

- [ ] HTTPS everywhere; `REFRESH_COOKIE_SECURE=true`; real origin in `ALLOWED_ORIGINS` and in the
      Google redirect URI
- [ ] Rate limiting / lockout on `/api/auth/login`
- [ ] Revoke the previous refresh token at login; scheduled clean-up of old `refresh_tokens` rows
- [ ] Access tokens can't be revoked before expiry (≤15 min); add a `jti` blocklist if needed
- [ ] `Content-Security-Policy` and other security headers
- [ ] Check Google's `hd` claim before linking non-Gmail addresses
- [ ] MFA for password users (TOTP); audit logging; invite links instead of admin-set passwords
- [ ] Return department names (not IDs) to the UI

## Troubleshooting

| Symptom | Fix |
|---|---|
| `/refresh` says "No refresh token" right after login | Add `REFRESH_COOKIE_SECURE=false` to `.env` (local http), restart, log in again; use `127.0.0.1` consistently |
| Google: `redirect_uri_mismatch` | Registered URI must match `GOOGLE_REDIRECT_URI` character for character; wait a few minutes after saving |
| Google Cloud: "access blocked" | Turn on 2-Step Verification for the Google account |
| App won't start: `... Field required` / `at least 32 characters` | A setting is missing or too short in `.env` |

## 5-minute demo

1. **Neha (employee)** signs in → sees only her profile.
2. **Ravi (manager, Engineering)** → *People* lists Engineering only; *Edit* on Neha shows just Phone
   and Job title.
3. **Admin** → everyone; moves Sara to Engineering → Ravi now sees her without logging in again.
4. **DevTools:** `document.cookie` doesn't show the refresh token; in the Console, Neha calling
   `/api/users` gets **403** even though the UI hid the table.
5. **Reload** → still signed in (Network shows `/refresh` rotating the cookie); **Log out** → cookie gone.
6. **Sign in with Google** → a new employee is created, or an existing verified email is linked.
7. `pytest` → **18 passed**.
