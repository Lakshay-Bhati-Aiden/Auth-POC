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

## Quick start (Windows, PowerShell)

**Prerequisites:** Python 3.12, PostgreSQL 18 (`psql` on your PATH).

```powershell
# 1. Virtual environment + packages
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Database (choose your own password; you can also run these in pgAdmin)
psql -U postgres -c "CREATE USER aiden_user WITH PASSWORD 'choose-a-password';"
psql -U postgres -c "CREATE DATABASE db_auth OWNER aiden_user;"

# 3. Settings
copy .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(32))"   # run twice: JWT_SECRET_KEY and SESSION_SECRET_KEY
#   → edit .env: DATABASE_URL (your password), the two secrets, REFRESH_COOKIE_SECURE=false for local http

# 4. Tables + seed data (departments, roles, permissions)
alembic upgrade head

# 5. First admin (asks for email, name and a hidden password)
python -m scripts.create_admin

# 6. Run
uvicorn app.main:app --reload
```

Open **http://127.0.0.1:8000** for the app and **http://127.0.0.1:8000/docs** for Swagger.

> Use `127.0.0.1` everywhere (not `localhost`). Cookies belong to one exact host, and the Google
> redirect URI is registered for `127.0.0.1`.

## Google sign-in (optional)

The app runs without it; the Google endpoints then answer "not configured".

1. Google Cloud console (your account needs **2-Step Verification** turned on) → create a project.
2. **Google Auth Platform** → **Get started**: app name, support email, Audience **External**.
3. **Clients** → **Create client** → **Web application** → Authorized redirect URI, exactly:
   `http://127.0.0.1:8000/api/auth/oauth/google/callback`
4. Copy the Client ID and Client secret into `.env` (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`).
   The secret is shown only once. Never commit `.env`.
5. Restart Uvicorn and use **Sign in with Google** on the login page.

## Running the tests

```powershell
psql -U postgres -c "CREATE DATABASE db_auth_test OWNER aiden_user;"
# add to .env: TEST_DATABASE_URL=postgresql+psycopg://aiden_user:YOUR-PASSWORD@localhost:5432/db_auth_test
pytest
```

Expected: `18 passed`. The tests refuse to run unless the database name contains `db_auth_test`,
because they empty the `users` table before every test.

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
