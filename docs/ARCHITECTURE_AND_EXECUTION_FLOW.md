# Auth POC — Architecture and Execution Flow

> This document traces **every request through every function**, using the real file and function names
> from the repository. Read AUTH_POC_COMPLETE_GUIDE.md first if a term is unfamiliar.
>
> **Diagrams:** plain-text diagrams work everywhere. The ```` ```mermaid ```` blocks render on GitHub and in
> VS Code with the *Markdown Preview Mermaid Support* extension; elsewhere, read them as text.

## Contents
- [3.1 Overall architecture](#31-overall-architecture)
- [3.2 Project file communication](#32-project-file-communication)
- [3.3 Authentication execution flows](#33-authentication-execution-flows)
- [3.4 Authorization execution flows](#34-authorization-execution-flows)
- [3.5 CRUD execution flows](#35-crud-execution-flows)
- [3.6 Database execution and relationships](#36-database-execution-and-relationships)
- [3.7 Real-world execution scenarios](#37-real-world-execution-scenarios)

---

## 3.1 Overall architecture

```
┌──────────────────────────────── BROWSER (http://127.0.0.1:8000) ────────────────────────────────┐
│  index.html + css/style.css + js/auth.js         app.html + css/style.css + js/app.js           │
│                    │                                        │                                    │
│                    └──────────────┬─────────────────────────┘                                    │
│                                   ▼                                                              │
│                              js/api.js   accessToken (memory) · refreshing (Promise) · Web Lock  │
│  Cookie jar: refresh_token (HttpOnly, Strict, Path=/api/auth) · oauth_session (HttpOnly, Lax,    │
│              Path=/api/auth/oauth, 10 min)                                                       │
└───────────────┬───────────────────────────────────────────────────────────────▲─────────────────┘
                │ HTTP: JSON / form data, Authorization: Bearer, cookies          │ JSON, Set-Cookie,
                ▼                                                                  │ 302/303 redirects
┌──────────────────────────────── FASTAPI APP (app/main.py, run by Uvicorn) ──────┴─────────────────┐
│ Middleware: SessionMiddleware (oauth_session)      Exception handler: RequestValidationError→422  │
│ StaticFiles mount "/"  ──▶ serves frontend/ (anything that isn't an API route)                    │
│                                                                                                   │
│ Routers (app/routers/)  health · auth · me · users · roles · google                               │
│   │                                                                                               │
│   ├─ Dependencies (app/dependencies/)                                                             │
│   │    auth.py:  oauth2_scheme → get_current_user (AUTHENTICATION, 401)                           │
│   │              → get_principal → require_any_permission(...) (AUTHORIZATION: permission, 403)   │
│   │    origin.py: check_origin (CSRF lock for /refresh, /logout, 403)                             │
│   │    db/session.py: get_db (one SQLAlchemy Session per request)                                 │
│   ▼                                                                                               │
│ Services (app/services/)  auth_service · user_service · role_service · oauth_service              │
│   (business + security rules: scope 404, fields 403, escalation 403, rotation, reuse; COMMIT)     │
│   │                         uses core/: config · security · cookies · principal · oauth           │
│   ▼                                                                                               │
│ Repositories (app/repositories/)  user_repo · role_repo · token_repo · identity_repo ·      │
│                                   department_repo                                                 │
│   ▼                                                                                               │
│ SQLAlchemy ORM: models (app/models/) + Session/engine (app/db/session.py)                         │
└───┬───────────────────────────────────────────────────────────────────────┬───────────────────────┘
    │ SQL over psycopg 3 (connection pool)                                  │ HTTPS (Authlib + httpx)
    ▼                                                                       ▼
┌─────────────────────────── POSTGRESQL (db_auth) ───────────┐   ┌──── GOOGLE (accounts.google.com) ───┐
│ users · departments · roles · permissions · user_roles ·   │   │ discovery doc · authorize · token ·  │
│ role_permissions · refresh_tokens (sessions) ·             │   │ JWKS keys (ID-token signatures)      │
│ user_identities · alembic_version                          │   └─────────────────────────────────────┘
└────────────────────────────────────────────────────────────┘
```

### Responsibilities

| Component | Responsibility | Knows about |
|---|---|---|
| **HTML/CSS** | Structure and look of the two pages | Nothing about tokens |
| **auth.js / app.js** | Page behaviour: forms, table, dialog, navigation | Calls `api.js`; never touches the refresh cookie |
| **api.js** | All authenticated HTTP: Bearer header, silent refresh (once per tab, Web Lock across tabs), logout | Access token (memory) |
| **Browser cookie jar** | Stores and auto-sends `refresh_token` / `oauth_session` | Path/SameSite/Secure rules |
| **Uvicorn** | Network server: turns HTTP bytes into calls to the FastAPI app | — |
| **SessionMiddleware** | Loads/saves `request.session` (signed `oauth_session` cookie) | Only used by Google sign-in |
| **Routers** | Map method+path → function; declare dependencies, request/response schemas, status codes | Services, schemas, dependencies |
| **Authentication dependency** | Bearer token → verified, active `User` | `security.decode_access_token`, `users` table |
| **Authorization dependency** | `User` → `Principal` (permission codes) → permission check | `user_repo.get_permission_codes` |
| **Services** | Business + security rules; transaction boundaries (`commit`/`rollback`) | Repositories, `core/` |
| **Repositories** | Build and run SQL through the Session | Models |
| **SQLAlchemy** | Turns Python objects/statements into SQL; unit of work; connection pool | PostgreSQL |
| **PostgreSQL** | Durable storage + constraints (unique, FK, check) as the last safety net | — |
| **Refresh-token sessions** | `refresh_tokens` rows (hash, expiry, revoked) + the cookie | `auth_service`, `token_repo` |
| **Google** | Authenticates the person; issues a signed ID token | Our client ID, redirect URI |

### How information travels (one authenticated request)

```
app.js ──api("/api/users")──▶ api.js adds "Authorization: Bearer eyJ…" ──fetch──▶ Uvicorn ──▶ FastAPI routing
   ──▶ routers/users.py list_users  (needs principal, db)
        ├─ get_db()                          → Session
        ├─ oauth2_scheme                     → token string            (missing → 401)
        ├─ get_current_user(token, db)       → User                    (bad/expired/inactive → 401)
        ├─ get_principal(user, db)           → Principal(user, {codes})
        └─ checker(principal)                → Principal               (no permission → 403)
   ──▶ user_service.list_visible_users(db, principal) → list[User]
        └─ user_repo.list_users / list_users_in_department → SELECT … → rows → User objects
   ◀── response_model=list[UserOut] filters fields → JSON 200
app.js ◀── res.json() → loadUsers builds rows with textContent
```

---

## 3.2 Project file communication

### The generic chain (real names)

```
frontend/js/app.js ── api() in frontend/js/api.js ── HTTP ──▶ app/main.py (router lookup)
  ──▶ app/routers/<file>.py  <route function>
        ├─ app/db/session.py            get_db()
        ├─ app/dependencies/auth.py     get_current_user() → get_principal() → require_any_permission(...).checker()
        │     ├─ app/core/security.py   decode_access_token()
        │     └─ app/repositories/user_repo.py  get_permission_codes()
        └─ app/dependencies/origin.py   check_origin()          (only /refresh, /logout)
  ──▶ app/services/<file>.py  <service function>     (rules; HTTPException on failure; db.commit())
        └─ app/repositories/<file>.py  <query function>  ──▶ SQLAlchemy ──▶ PostgreSQL
  ◀── service returns ORM object / Pydantic model / tuple
  ◀── route returns it; FastAPI applies response_model (allowlist) → JSON (+ Set-Cookie)
  ◀── api.js returns Response → app.js updates the DOM with textContent
```

### Endpoint map

| Endpoint | Route function (file) | Dependencies | Service function(s) | Repository functions | Tables | Success |
|---|---|---|---|---|---|---|
| `GET /api/health` | `health` (health.py) | `get_db` | — | — (`SELECT 1`) | — | 200 |
| `POST /api/auth/register` | `register` (auth.py) | `get_db` | `auth_service.register_user` | `user_repo.get_by_email`, `role_repo.get_by_name`, `user_repo.add_user`, `user_repo.add_user_role` | users, roles, user_roles | 201 `UserOut` |
| `POST /api/auth/login` | `login` (auth.py) | `OAuth2PasswordRequestForm`, `get_db` | `auth_service.login` → `issue_refresh_token` | `user_repo.get_by_email`, `token_repo.add` | users, refresh_tokens | 200 `TokenOut` + cookie |
| `POST /api/auth/refresh` | `refresh` (auth.py) | `check_origin`, `Cookie`, `get_db` | `auth_service.refresh` | `token_repo.get_by_hash_for_update`, `token_repo.revoke_all_for_user`, `user_repo.get_by_id`, `token_repo.add` | refresh_tokens, users | 200 `TokenOut` + new cookie |
| `POST /api/auth/logout` | `logout` (auth.py) | `check_origin`, `Cookie`, `get_db` | `auth_service.logout` | `token_repo.get_by_hash_for_update` | refresh_tokens | 204 + cookie cleared |
| `GET /api/me` | `read_me` (me.py) | `get_current_user`, `get_db` | `user_service.build_me` | `user_repo.get_role_names`, `get_permission_codes` | users, roles, user_roles, permissions, role_permissions | 200 `MeOut` |
| `PATCH /api/me` | `update_me` (me.py) | `require_any_permission("profile:update")`, `get_db` | `user_service.update_me` → `build_me` | (ORM update) + role/permission queries | users (+ joins) | 200 `MeOut` |
| `GET /api/users` | `list_users` (users.py) | `require_any_permission("users:read:all","users:read:dept")` | `user_service.list_visible_users` | `user_repo.list_users` / `list_users_in_department` | users | 200 `list[UserOut]` |
| `GET /api/users/{user_id}` | `get_user` (users.py) | same | `user_service.get_visible_user` → `can_see` | `user_repo.get_by_id` | users | 200 `UserOut` |
| `PATCH /api/users/{user_id}` | `update_user` (users.py) | `require_any_permission("users:update:all","users:update:dept")` | `user_service.update_user` → `get_visible_user`, `editable_fields` | `user_repo.get_by_id`, `department_repo.get_by_id` | users, departments | 200 `UserOut` |
| `POST /api/users` | `create_user` (users.py) | `require_any_permission("users:create")` | `user_service.create_user` → `role_service.resolve_roles` | `user_repo.get_by_email`, `role_repo.get_by_names`, `department_repo.get_by_id`, `user_repo.add_user`, `user_repo.set_user_roles` | users, roles, departments, user_roles | 201 `UserOut` |
| `GET /api/roles` | `list_roles` (roles.py) | `dependencies=[Depends(manage_roles)]` | `role_service.list_roles` | `role_repo.list_role_permissions` | roles, role_permissions, permissions | 200 `list[RoleOut]` |
| `PUT /api/users/{user_id}/roles` | `set_user_roles` (roles.py) | `manage_roles` | `role_service.set_user_roles` → `resolve_roles` | `user_repo.get_by_id`, `role_repo.get_by_names`, `user_repo.set_user_roles` | users, roles, user_roles | 200 `UserRolesOut` |
| `GET /api/auth/oauth/google/login` | `google_login` (google.py) | — (uses `request.session`) | Authlib `authorize_redirect` | — | — | 302 to Google |
| `GET /api/auth/oauth/google/callback` | `google_callback` (google.py) | `get_db` | Authlib `authorize_access_token`; `oauth_service.sign_in_with_google` | `identity_repo.get/add`, `user_repo.get_by_id/get_by_email/add_user/add_user_role`, `role_repo.get_by_name`, `token_repo.add` | user_identities, users, roles, user_roles, refresh_tokens | 303 to `/app.html` + cookie |

### What each layer passes and returns

| From → To | Passes | Returns |
|---|---|---|
| `api.js` → server | path, method, JSON or form body, `Authorization` header; browser adds cookies | `Response` |
| Route → dependency | FastAPI injects headers/cookies/form | `Session`, `User`, `Principal`, or nothing (`check_origin`) |
| Route → service | `db`, validated schema object, `Principal`/`User`, path ids, raw cookie | ORM `User`, list of `User`, `MeOut`, `RoleOut`s, `UserRolesOut`, `(access, refresh)` tuple, raw refresh string, `None` |
| Service → repository | `db`, ids, emails, names, hashes, ORM objects | ORM objects, lists, tuples, `None` |
| Repository → SQLAlchemy | `select()/update()/delete()` statements; `db.add()`; `db.get()` | Rows mapped to objects |
| Route → client | Return value filtered through `response_model` | JSON body + status (+ `Set-Cookie`) |

### Where database operations happen
Only in **repositories** (queries), **services** (`commit`, `rollback`, `refresh`, attribute changes that
become UPDATEs), `dependencies/auth.py` (`db.get(User, …)` in `get_current_user`), `routers/health.py`
(`SELECT 1`), `scripts/create_admin.py`, Alembic migrations and test fixtures.

### How errors travel back to the frontend

```
service raises HTTPException(403, "You may not change: is_active")
  → FastAPI stops the request, rolls nothing forward (no commit happened)
  → get_db's finally: db.close()  (uncommitted work discarded, connection back to pool)
  → HTTP 403 {"detail": "You may not change: is_active"}
  → api.js returns the Response unchanged (it only reacts to 401)
  → app.js submit handler: !res.ok → showEditError(await res.json()) → textContent in #edit-error
```
| Status | Typical source | Frontend reaction |
|---|---|---|
| 401 | `oauth2_scheme`, `get_current_user`, `auth_service.login/refresh` | `api.js` refreshes once and retries; still 401 → `app.js` → `toLogin()`; login form shows "Invalid email or password." |
| 403 | `checker`, services, `check_origin`, `login` (deactivated) | Edit dialog shows `detail`; login form shows "This account is deactivated." |
| 404 | `get_visible_user`, `set_user_roles` | Shown in the dialog (`detail`) |
| 400 / 409 | Services (unknown dept/role, duplicate email) | Shown in the dialog (`detail`) / Swagger |
| 422 | Pydantic + custom handler (`detail` is a list without `input`) | `showEditError` joins each `msg` |
| 303 `/?error=…` | `google_callback` | `auth.js` shows a fixed message from `ERRORS` |

EOF
wc -l /mnt/user-data/outputs/auth-poc/docs/ARCHITECTURE_AND_EXECUTION_FLOW.md---

## 3.3 Authentication execution flows

Each flow ends with an **execution card**. "S/I/U/D" = SELECT / INSERT / UPDATE / DELETE.

### Flow 1 — User registration

```
Swagger/curl          routers/auth.py         services/auth_service.py        repositories              PostgreSQL
    │ POST /api/auth/register {email, full_name, password}
    │───────────────────────▶ register(data, db)
    │                (Pydantic RegisterRequest: 422 if invalid)
    │                           │──register_user(db, data)──▶
    │                           │                  user_repo.get_by_email ──────────────────▶ SELECT users WHERE email
    │                           │                  (found → 409)
    │                           │                  role_repo.get_by_name("employee") ────────▶ SELECT roles WHERE name
    │                           │                  hash_password(password)  (Argon2id, in Python)
    │                           │                  user_repo.add_user → add + flush ─────────▶ INSERT users … RETURNING id
    │                           │                  user_repo.add_user_role ──────────────────▶ (pending)
    │                           │                  db.commit() ───────────────────────────────▶ INSERT user_roles; COMMIT
    │                           │                  db.refresh(user) ──────────────────────────▶ SELECT users WHERE id
    │◀── 201 UserOut JSON (no password_hash)
```
| Item | Value |
|---|---|
| Initiator | A person using Swagger (`/docs`) or curl — **no frontend page exists** |
| Frontend function | — |
| Endpoint | `POST /api/auth/register` (JSON) |
| Route function | `register` in `routers/auth.py` |
| Dependencies | `get_db` |
| Services | `auth_service.register_user` |
| Security functions | `RegisterRequest` validators; `hash_password` |
| Tables | `users`, `roles`, `user_roles` |
| Data | S users, S roles, I users, I user_roles, S users (refresh) |
| Commit | Once, after both inserts. `IntegrityError` → `rollback` + 409 |
| Response | 201 `UserOut`; 409 duplicate; 422 invalid input |

### Flow 2 — Email/password login

```mermaid
sequenceDiagram
    participant B as Browser (auth.js)
    participant R as routers/auth.py login
    participant S as auth_service.login
    participant DB as PostgreSQL
    B->>R: POST /api/auth/login (form: username, password)
    R->>S: login(db, username, password)
    S->>DB: SELECT users WHERE email = ?
    S->>S: verify_password (Argon2id) / dummy hash if unknown
    alt unknown email or wrong password
        S-->>B: 401 Invalid email or password
    else deactivated
        S-->>B: 403 Account is deactivated
    else ok
        S->>S: needs_rehash? set last_login_at
        S->>S: issue_refresh_token -> new_refresh_token (secrets + SHA-256)
        S->>DB: UPDATE users, INSERT refresh_tokens, COMMIT
        S->>S: create_access_token (JWT HS256)
        S-->>R: (access_token, raw_refresh)
        R-->>B: 200 TokenOut + Set-Cookie refresh_token (HttpOnly, Strict, Path=/api/auth)
        B->>B: location.replace("/app.html")
    end
```
| Item | Value |
|---|---|
| Initiator | User clicks **Sign in** on `index.html` |
| Frontend function | submit listener in `auth.js` → `fetch("/api/auth/login", {method: "POST", body: new URLSearchParams(...)})` |
| Endpoint | `POST /api/auth/login` (form data) |
| Route function | `login` in `routers/auth.py` |
| Dependencies | `OAuth2PasswordRequestForm` (parses form), `get_db` |
| Services | `auth_service.login` → `issue_refresh_token` |
| Security functions | `verify_password`, `needs_rehash`, `hash_password` (only if rehash), `new_refresh_token`, `hash_refresh_token`, `create_access_token`, `set_refresh_cookie` |
| Tables | `users`, `refresh_tokens` |
| Data | S users; U users (`last_login_at`, `updated_at`, maybe `password_hash`); I refresh_tokens |
| Commit | Once, at the end of `login` (failure paths commit nothing) |
| Response | 200 `{"access_token", "token_type": "bearer", "expires_in": 900}` + `Set-Cookie`; 401 / 403 / 422 |
| Then | `auth.js` navigates to `/app.html` → Flow 7 (rotation) gives the page its own access token |

### Flow 3 — Google sign-in

```mermaid
sequenceDiagram
    participant B as Browser
    participant L as google.py google_login
    participant G as Google
    participant C as google.py google_callback
    participant O as oauth_service
    participant DB as PostgreSQL
    B->>L: GET /api/auth/oauth/google/login (link click)
    L->>L: authorize_redirect: create state, nonce, PKCE verifier, save in request.session
    L-->>B: 302 to Google + Set-Cookie oauth_session (signed, Lax, 10 min)
    B->>G: account chooser + consent
    G-->>B: 302 /api/auth/oauth/google/callback?code&state
    B->>C: GET callback (oauth_session cookie sent: Lax)
    C->>G: authorize_access_token: check state, POST code + verifier + secret
    G-->>C: tokens incl. ID token
    C->>C: validate ID token (JWKS signature, iss, aud, exp, nonce) -> claims
    C->>O: run_in_threadpool(sign_in_with_google, db, claims)
    O->>DB: SELECT user_identities (google, sub)
    O->>DB: [new] SELECT users by email, [none] INSERT users + user_roles, INSERT user_identities
    O->>DB: UPDATE users.last_login_at, INSERT refresh_tokens, COMMIT
    O-->>C: raw refresh token
    C-->>B: 303 /app.html + Set-Cookie refresh_token (+ oauth_session deleted)
```
| Item | Value |
|---|---|
| Initiator | User clicks **Sign in with Google** (`<a href="/api/auth/oauth/google/login">`) |
| Frontend function | None for the redirect (normal navigation); afterwards `app.js` `main()`; on error `auth.js` maps `?error=` |
| Endpoints | `GET /api/auth/oauth/google/login`, then `GET /api/auth/oauth/google/callback` |
| Route functions | `google_login`, `google_callback` in `routers/google.py` |
| Dependencies | `SessionMiddleware` (`request.session`), `get_db` (callback) |
| Services | Authlib `authorize_redirect` / `authorize_access_token`; `oauth_service.sign_in_with_google` → `_find_link_or_create`; `auth_service.issue_refresh_token` |
| Security functions | state, nonce, PKCE S256 (Authlib); ID-token validation (Authlib + JWKS); `email_verified is True` check; `new_refresh_token`; `set_refresh_cookie` |
| Tables | `user_identities`, `users`, `roles`, `user_roles`, `refresh_tokens` |
| Data | S user_identities; S users; [create] I users (+flush), S roles, I user_roles; [link/create] I user_identities; U users.last_login_at; I refresh_tokens |
| Commit | Once in `sign_in_with_google` (a `GoogleSignInError` is raised before commit → nothing saved) |
| Response | 303 `/app.html` + cookie; or 303 `/?error=google_failed \| google_unavailable \| unverified_email \| deactivated`; `/login` returns 503 if Google isn't configured |

### Flow 4 — Access-token generation

Access tokens are created in exactly **two** places: `auth_service.login` and `auth_service.refresh`, both via:
```python
create_access_token(user.id)   # app/core/security.py
```
→ payload `{sub: "<id>", type: "access", iat, exp: iat+15min, jti}` → `jwt.encode(…, JWT_SECRET_KEY, "HS256")`.
No database access. Google sign-in does **not** return an access token; the browser gets one from Flow 7.

| Item | Value |
|---|---|
| Initiator | Successful login or refresh |
| Tables | none (pure computation) |
| Response | Inside `TokenOut.access_token`; `expires_in = ACCESS_TOKEN_EXPIRE_MINUTES * 60` |
| Frontend | `api.js` `refreshAccessToken` stores it in `accessToken`; `auth.js` ignores the one from `/login` |

### Flow 5 — Access-token validation

```
Request with  Authorization: Bearer <jwt>
  └─ oauth2_scheme (FastAPI)            header missing / not "Bearer" → 401 {"detail":"Not authenticated"}
  └─ get_current_user(token, db)
       └─ decode_access_token(token)    signature (HS256, JWT_SECRET_KEY) · exp · required claims · type=="access"
             ExpiredSignatureError       → 401 "Token expired"
             InvalidTokenError           → 401 "Invalid token"
       └─ db.get(User, int(sub))         SELECT users WHERE id = :id
             None or is_active false     → 401 "Credentials no longer valid"
       └─ returns User
```
| Item | Value |
|---|---|
| Initiator | Any call to a protected endpoint (`/api/me`, `/api/users…`, `/api/roles…`) |
| Frontend function | `api()` in `api.js` adds the header |
| Dependencies | `oauth2_scheme`, `get_db`, `get_current_user` (and then `get_principal` / `checker` for permission-protected routes) |
| Security functions | `decode_access_token` |
| Tables | `users` (and the permission join for `get_principal`) |
| Data | S only |
| Commit | none |
| Response | Continues to the endpoint, or 401 with `WWW-Authenticate: Bearer` |

### Flow 6 — Refresh-token generation

```python
raw = secrets.token_urlsafe(32)                 # new_refresh_token()  — cookie value
token_hash = hashlib.sha256(raw.encode()).hexdigest()  # stored in DB
expires_at = now + timedelta(days=7)            # issue_refresh_token()
db.add(RefreshToken(user_id=…, token_hash=…, expires_at=…))   # token_repo.add — INSERT at commit
response.set_cookie("refresh_token", raw, httponly=True, secure=…, samesite="strict",
                    path="/api/auth", max_age=7*24*3600)    # set_refresh_cookie
```
| Item | Value |
|---|---|
| Initiator | `auth_service.login`, `auth_service.refresh`, `oauth_service.sign_in_with_google` |
| Tables | `refresh_tokens` |
| Data | I refresh_tokens (`user_id`, `token_hash`, `expires_at`; `created_at` by DB; `revoked_at` NULL) |
| Commit | By the calling service |
| Response | The raw token only travels in `Set-Cookie`; never in JSON |

### Flow 7 — Refresh-token rotation (every page load of `app.html`)

```mermaid
sequenceDiagram
    participant A as app.js main()
    participant P as api.js refreshAccessToken
    participant R as routers/auth.py refresh
    participant S as auth_service.refresh
    participant DB as PostgreSQL
    A->>P: refreshAccessToken()
    P->>P: navigator.locks.request("auth-poc-refresh")
    P->>R: POST /api/auth/refresh (Cookie refresh_token, Origin)
    R->>R: check_origin (403 if foreign)
    R->>S: refresh(db, raw)
    S->>DB: SELECT ... FROM refresh_tokens WHERE token_hash=? FOR UPDATE
    S->>DB: SELECT users WHERE id=?
    S->>DB: UPDATE refresh_tokens SET revoked_at=now (old row)
    S->>DB: INSERT refresh_tokens (new row), COMMIT
    S-->>R: (access_token, new_raw)
    R-->>P: 200 TokenOut + Set-Cookie (new refresh_token)
    P->>P: accessToken = data.access_token, release lock
    P-->>A: true
    A->>A: api("/api/me") ...
```
| Item | Value |
|---|---|
| Initiator | `app.html` load (`main()`), `index.html` load (`auth.js`), or any 401 inside `api()` |
| Frontend function | `refreshAccessToken` (shared Promise per tab + Web Lock across tabs) |
| Endpoint | `POST /api/auth/refresh` |
| Route function | `refresh` in `routers/auth.py` |
| Dependencies | `check_origin`, `Cookie(alias="refresh_token")`, `get_db` |
| Services | `auth_service.refresh` → `issue_refresh_token` |
| Security functions | `hash_refresh_token`, row lock, `new_refresh_token`, `create_access_token`, `set_refresh_cookie` |
| Tables | `refresh_tokens`, `users` |
| Data | S (FOR UPDATE) refresh_tokens; S users; U old row `revoked_at`; I new row |
| Commit | Once, after revoke + insert |
| Response | 200 + new cookie; 401 "No refresh token" / "Invalid refresh token" / "Refresh token expired" / "Credentials no longer valid"; 403 "Origin not allowed" |

### Flow 8 — Refresh-token reuse detection

```
Attacker (curl) sends an OLD token that was already rotated or logged out
  → refresh(db, raw)
      SELECT … FOR UPDATE           → row found, revoked_at IS NOT NULL
      token_repo.revoke_all_for_user(db, row.user_id, now)
          UPDATE refresh_tokens SET revoked_at = :now
          WHERE user_id = :uid AND revoked_at IS NULL      ← kills EVERY active session of the user
      db.commit()                   ← commit BEFORE raising, or the UPDATE would be rolled back
      raise 401 "Refresh token reuse detected; please log in again"
Real user's next refresh → their (now revoked) token → same branch → 401 → login page
```
| Item | Value |
|---|---|
| Initiator | Anyone presenting a revoked token (attacker, or a race that slipped past the locks) |
| Tables | `refresh_tokens` |
| Data | S (FOR UPDATE); U all active rows of that user |
| Commit | Yes, then 401 |
| Response | 401; all sessions for that user must log in again |

### Flow 9 — Logout

```
app.js  #logout click → api.js logout(): accessToken = null → fetch POST /api/auth/logout (cookie + Origin)
  → routers/auth.py logout: check_origin → auth_service.logout(db, raw)
        no cookie → return
        SELECT … FOR UPDATE by hash → if active: UPDATE revoked_at = now → COMMIT
  → clear_refresh_cookie(response) → Set-Cookie refresh_token=""; Max-Age=0; Path=/api/auth
  → 204
app.js → toLogin() → index.html → auth.js refreshAccessToken() → 401 "No refresh token" → form stays
```
| Item | Value |
|---|---|
| Initiator | **Log out** button in `app.html` |
| Frontend function | logout click handler in `app.js` → `logout()` in `api.js` → `toLogin()` |
| Endpoint / route | `POST /api/auth/logout` → `logout` (`routers/auth.py`) |
| Dependencies | `check_origin`, `Cookie`, `get_db` |
| Services | `auth_service.logout` |
| Security functions | `hash_refresh_token`, `clear_refresh_cookie` |
| Tables / data | `refresh_tokens`: S (FOR UPDATE), U `revoked_at` (row kept, **not deleted**) |
| Commit | Only if a row was revoked |
| Response | Always 204 (or 403 for a foreign Origin) |
| ⚠️ | The access token itself stays valid until `exp` (≤15 min); the browser has forgotten it |

### Flow 10 — Account deactivation

```
Admin: Edit dialog → untick "Active" → Save
  app.js submit handler → collectChanges → {"is_active": false}
  → api(PATCH /api/users/{id}) → routers/users.py update_user
      require_any_permission("users:update:all","users:update:dept") → Principal
  → user_service.update_user: get_visible_user (scope) → not self → editable_fields = ADMIN_FIELDS
      → "is_active" allowed → setattr(target, "is_active", False) → COMMIT
         UPDATE users SET is_active=false, updated_at=now() WHERE id = :id
  → 200 UserOut → dialog closes → loadUsers(me) → row shows "Deactivated"

Deactivated user, any tab:
  next API call → get_current_user → 401 "Credentials no longer valid"
  → api.js refreshAccessToken → auth_service.refresh → user inactive → UPDATE that row revoked_at; COMMIT → 401
  → app.js toLogin()
  password login → 403 "This account is deactivated."   Google → /?error=deactivated
```
| Item | Value |
|---|---|
| Initiator | Admin in the Edit dialog (managers don't see the Active box; the server would answer 403) |
| Endpoint / route | `PATCH /api/users/{user_id}` → `update_user` |
| Services | `user_service.update_user` |
| Tables / data | `users`: S target, U `is_active`, `updated_at`. Later: `refresh_tokens` U (lazily, on the next refresh attempt) |
| Commit | In `update_user` |
| Response | 200 `UserOut` with `"is_active": false` |
| ⚠️ | Existing refresh rows aren't revoked at the moment of deactivation; they're revoked when next used. Access is still blocked immediately because every request checks `is_active`. Reactivation = the same PATCH with `true`. |

---

## 3.4 Authorization execution flows

### The order of checks

```
                 HTTP request
                      │
      ┌───────────────▼────────────────┐
      │ Pydantic: body / path / form   │──invalid──▶ 422  (custom handler, no "input")
      └───────────────┬────────────────┘
      ┌───────────────▼────────────────┐
  1   │ oauth2_scheme: Bearer header?  │──missing──▶ 401 "Not authenticated"
      └───────────────┬────────────────┘
      ┌───────────────▼────────────────┐
  1   │ get_current_user: JWT valid?   │──expired/invalid──▶ 401
      │   user exists AND is_active?   │──no──▶ 401 "Credentials no longer valid"
      └───────────────┬────────────────┘
      ┌───────────────▼────────────────┐
  2   │ get_principal → checker:       │
      │   has_any(required codes)?     │──no──▶ 403 "You do not have permission to do this"
      └───────────────┬────────────────┘
      ┌───────────────▼────────────────┐
  3   │ service scope: can_see / list  │──out of scope──▶ 404 "User not found" (single) / fewer rows (list)
      └───────────────┬────────────────┘
      ┌───────────────▼────────────────┐
  3b  │ self guard (update/roles)      │──self──▶ 403
      └───────────────┬────────────────┘
      ┌───────────────▼────────────────┐
  4   │ field check: editable_fields   │──forbidden field──▶ 403 "You may not change: …"
      │ escalation: roles != employee  │──without roles:manage──▶ 403
      └───────────────┬────────────────┘
      ┌───────────────▼────────────────┐
      │ data checks: dept/role exists, │──no──▶ 400 ;  duplicate email ──▶ 409
      │ email unique                   │
      └───────────────┬────────────────┘
                 commit → 200/201
```
⚠️ Strictly, FastAPI resolves the body/path validation and the dependencies together *before* the endpoint
runs, so a request that is both unauthenticated **and** malformed may get either 401 or 422. Everything
after the dependencies (scope, self, fields, data) runs inside the service in the order shown.

### How each question is answered

| Question | Code that answers it | How |
|---|---|---|
| Is the user authenticated? | `get_current_user` (`dependencies/auth.py`) | Valid HS256 signature, not expired, `type=="access"`, required claims |
| Is the account active? | `get_current_user`; also `auth_service.login/refresh`, `oauth_service.sign_in_with_google` | `user.is_active` from a fresh SELECT |
| Which roles are assigned? | `user_repo.get_role_names` (used by `build_me`) | `roles JOIN user_roles WHERE user_id` |
| Which permissions? | `user_repo.get_permission_codes` (used by `get_principal`, `build_me`) | `permissions JOIN role_permissions JOIN user_roles WHERE user_id`, DISTINCT |
| Does the endpoint allow it? | `require_any_permission(...)` → `Principal.has_any` | At least one listed code |
| Does a department restriction apply? | `list_visible_users`, `can_see`, `editable_fields` (`user_service.py`) | `users:read:all`/`users:update:all` → no restriction; `…:dept` → caller's `department_id` must equal the target's (and not be NULL) |
| Can this field be modified? | Schema allowlist (`MeUpdate`/`UserUpdate`, `extra="forbid"`) + `editable_fields` | Unknown field → 422; known but not allowed for the role → 403 |
| Is privilege escalation attempted? | `create_user` (`roles != ["employee"]` needs `roles:manage`); `set_user_roles` (no self); `require_any_permission("roles:manage")` on role endpoints; no `roles` field in `MeUpdate`/`UserUpdate` | 403 / 422 |

### Status codes explained

| Code | Meaning in this app | Examples |
|---|---|---|
| **401 Unauthorized** | "We don't know who you are (any more)." Identity is missing or invalid | No/garbage/expired token; user deactivated or deleted; wrong password; refresh token missing/invalid/expired/reused |
| **403 Forbidden** | "We know who you are, but no." | Missing permission; editing yourself via `/api/users`; forbidden field; changing own roles; escalation; correct password but deactivated (login); foreign `Origin` |
| **404 Not Found** | "Doesn't exist — **or** you may not know it exists." | Other department's user id; non-existent id (identical body) |
| **400 Bad Request** | Well-formed, but refers to something that doesn't exist | `Department does not exist`; `Unknown role(s): superuser` |
| **409 Conflict** | Clashes with existing data | `Email already registered` |
| **422 Unprocessable Entity** | Input fails the schema | Extra field (`is_active` on `/api/me`), bad email, short password, `user_id` not an integer, `phone` pattern, `roles: []` |

---

## 3.5 CRUD execution flows

### GET — list users and display them (frontend: yes)

| # | Step | Implementation |
|---|---|---|
| 1 | Frontend event | `app.html` loads; `main()` runs |
| 2 | JavaScript | `main()` → `refreshAccessToken()` → `api("/api/me")` → if permitted `loadUsers(me)` → `api("/api/users")` |
| 3 | HTTP | `GET /api/users` with `Authorization: Bearer …` |
| 4 | Endpoint | `list_users` (`routers/users.py`) |
| 5 | Authentication | `oauth2_scheme` → `get_current_user` |
| 6 | Permission | `require_any_permission("users:read:all", "users:read:dept")` |
| 7 | Scope | `user_service.list_visible_users` — all, own department, or `[]` |
| 8 | Field validation | Output only: `response_model=list[UserOut]` (no `password_hash`) |
| 9 | Service | `list_visible_users(db, principal)` |
| 10 | SQLAlchemy | `select(User).order_by(User.id)` or `select(User).where(User.department_id == dept_id).order_by(User.id)` |
| 11 | PostgreSQL | `SELECT users.id, users.email, … FROM users [WHERE users.department_id = %(id)s] ORDER BY users.id` |
| 12 | Transaction | Read-only; nothing committed; session closed by `get_db` |
| 13 | Response | 200 JSON array |
| 14 | Frontend update | `loadUsers` → `row()`/`el()` (textContent) → `#users-body`; scope label "Everyone"/"Your department"; Edit buttons |

**GET one user** (`GET /api/users/{user_id}` → `get_user` → `user_service.get_visible_user` →
`user_repo.get_by_id` = `db.get(User, id)` → `SELECT … WHERE users.id = …` → `can_see` → 200 or 404).
⚠️ The frontend doesn't call this endpoint; use Swagger.

**GET me** (`GET /api/me` → `read_me` → `get_current_user` only → `build_me` → two join queries → `MeOut`) —
used by `main()`; rendered by `renderProfile`.

### POST — create a user and assign roles (frontend: no — Swagger/curl)

| # | Step | Implementation |
|---|---|---|
| 1 | Event | Admin uses Swagger `POST /api/users` |
| 2 | JavaScript | — |
| 3 | HTTP | `POST /api/users` JSON `{"email","full_name","password","department_id"?, "roles"?}` |
| 4 | Endpoint | `create_user` (`routers/users.py`), `status_code=201` |
| 5 | Authentication | `get_current_user` |
| 6 | Permission | `require_any_permission("users:create")` |
| 7 | Scope | Not applicable (creating) |
| 8 | Field validation | `UserCreate` (inherits `RegisterRequest`: `extra="forbid"`, email, password rules) + `department_id ge=1`, `roles` 1–10 items |
| 9 | Service | `user_service.create_user`: escalation check → email check (409) → `role_service.resolve_roles` (400) → department check (400) |
| 10 | SQLAlchemy | `db.add(User(...)); db.flush()`; `delete(UserRole).where(UserRole.user_id == id)`; `db.add_all([UserRole(...)])` |
| 11 | PostgreSQL | `INSERT INTO users (…) VALUES (…) RETURNING users.id, …`; `DELETE FROM user_roles WHERE user_id = …` (no rows for a new user); `INSERT INTO user_roles …` |
| 12 | Transaction | `db.commit()`; `IntegrityError` → `db.rollback()` + 409; then `db.refresh(user)` |
| 13 | Response | 201 `UserOut` |
| 14 | Frontend update | — (an admin's People table shows the user on next reload) |

**Registration** (`POST /api/auth/register`) is the public variant: always `employee`, no department — see Flow 1.

### PATCH — update another user with field rules (frontend: yes)

| # | Step | Implementation |
|---|---|---|
| 1 | Event | Click **Edit** on a row → change inputs → **Save** |
| 2 | JavaScript | `openEditor(user, fields, me)` shows allowed inputs → submit handler → `collectChanges(form, user, fields)` (only allowed + changed fields) → `api(\`/api/users/${user.id}\`, {method: "PATCH", headers: {"Content-Type": "application/json"}, body})` |
| 3 | HTTP | `PATCH /api/users/7` `{"job_title": "Senior Engineer"}` |
| 4 | Endpoint | `update_user` (`routers/users.py`) |
| 5 | Authentication | `get_current_user` |
| 6 | Permission | `require_any_permission("users:update:all", "users:update:dept")` |
| 7 | Scope | `get_visible_user` → `can_see` → 404; then self guard → 403 |
| 8 | Field validation | `UserUpdate` (`extra="forbid"`, lengths, `ge=1`, non-null `is_active`/`full_name`) → `editable_fields` → 403 listing forbidden fields; department exists → 400 |
| 9 | Service | `user_service.update_user` |
| 10 | SQLAlchemy | `setattr(target, field, value)` on the tracked object → unit of work detects the change |
| 11 | PostgreSQL | `UPDATE users SET job_title=%(job_title)s, updated_at=now() WHERE users.id = %(id)s` |
| 12 | Transaction | `db.commit()`; any exception before → nothing saved |
| 13 | Response | 200 `UserOut` |
| 14 | Frontend update | Close dialog → `loadUsers(me)` re-fetches the table. On error `showEditError` shows the message |

**PATCH /api/me** (frontend: no form) — `update_me` route → `require_any_permission("profile:update")` →
`MeUpdate` → `user_service.update_me` (explicit assignment of `full_name`/`phone`) → `UPDATE users …` →
`commit` → `build_me` → 200 `MeOut`.

**PUT /api/users/{user_id}/roles** (frontend: no) — `set_user_roles` route → `manage_roles` →
`UserRolesUpdate` → `role_service.set_user_roles`: 404 missing user, 403 self, `resolve_roles` 400 →
`DELETE FROM user_roles WHERE user_id = …` + `INSERT …` → `commit` → 200 `{"user_id", "roles"}`.

### DELETE — not implemented

There is **no DELETE endpoint** and the application **never deletes users**. To remove someone's access, an
admin **deactivates** them (`PATCH /api/users/{id}` with `{"is_active": false}`, Flow 10). The row, its
history, roles and sessions remain; it can be reactivated.

The only `DELETE` statements the app issues are in `user_repo.set_user_roles` (replacing role links). The
`ON DELETE CASCADE` rules would clean up `user_roles`, `refresh_tokens` and `user_identities` if a user row
were ever deleted manually in psql (as the tests do with `TRUNCATE … CASCADE`).

---

## 3.6 Database execution and relationships

### Tables

**`departments`** — the organisation's departments (seeded: Engineering, Sales, Human Resources).
| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER, identity | **PK** `pk_departments` |
| `name` | VARCHAR(100) NOT NULL | **UNIQUE** `uq_departments_name` |

**`users`** — one row per person; the centre of the schema.
| Column | Type | Notes |
|---|---|---|
| `id` | BIGINT, identity | **PK** |
| `email` | VARCHAR(255) NOT NULL | **UNIQUE**; CHECK `email = lower(email)` (`ck_users_email_lowercase`) |
| `password_hash` | VARCHAR(255) NULL | Argon2id string; **NULL for Google-only users** |
| `full_name` | VARCHAR(120) NOT NULL | |
| `phone` | VARCHAR(20) NULL | |
| `job_title` | VARCHAR(100) NULL | |
| `department_id` | INTEGER NULL | **FK** → `departments.id` ON DELETE SET NULL; indexed |
| `is_active` | BOOLEAN NOT NULL DEFAULT true | Deactivation flag |
| `last_login_at` | TIMESTAMPTZ NULL | Set at password or Google login |
| `created_at` | TIMESTAMPTZ NOT NULL DEFAULT now() | |
| `updated_at` | TIMESTAMPTZ NOT NULL DEFAULT now() | SQLAlchemy sets `now()` on every UPDATE |

**`roles`** — named bundles of permissions: `id` PK, `name` VARCHAR(50) UNIQUE, `description` VARCHAR(255) NULL.

**`permissions`** — individual abilities: `id` PK, `code` VARCHAR(100) UNIQUE, `description` VARCHAR(255) NULL.

**`user_roles`** — link "user U has role R" (many-to-many).
| Column | Notes |
|---|---|
| `user_id` BIGINT | **PK part**; FK → `users.id` ON DELETE CASCADE |
| `role_id` INTEGER | **PK part**; FK → `roles.id` ON DELETE **RESTRICT**; indexed |

**`role_permissions`** — link "role R grants permission P": `role_id` (PK part, FK → roles CASCADE),
`permission_id` (PK part, FK → permissions CASCADE, indexed).

**`refresh_tokens`** — one row per login session.
| Column | Notes |
|---|---|
| `id` BIGINT identity | PK |
| `user_id` BIGINT | FK → users ON DELETE CASCADE; indexed |
| `token_hash` CHAR(64) | **UNIQUE**; SHA-256 hex of the raw token |
| `expires_at` TIMESTAMPTZ NOT NULL | now + 7 days at issue |
| `revoked_at` TIMESTAMPTZ NULL | NULL = active; set by rotation, logout, reuse detection, inactive-user refresh |
| `created_at` TIMESTAMPTZ NOT NULL DEFAULT now() | |

**`user_identities`** — external logins linked to a user.
| Column | Notes |
|---|---|
| `id` BIGINT identity | PK |
| `user_id` BIGINT | FK → users ON DELETE CASCADE; indexed |
| `provider` VARCHAR(30) | `"google"` |
| `provider_subject` VARCHAR(255) | Google's `sub` |
| `email` VARCHAR(255) NULL | Email at link time |
| `created_at` TIMESTAMPTZ | |
| | **UNIQUE (`provider`, `provider_subject`)** — one Google account ↔ one user |

**`alembic_version`** — one row: the current migration revision (`5b09919592b5`).

### ER diagram

```mermaid
erDiagram
    departments ||--o{ users : "department_id (SET NULL)"
    users ||--o{ user_roles : "user_id (CASCADE)"
    roles ||--o{ user_roles : "role_id (RESTRICT)"
    roles ||--o{ role_permissions : "role_id (CASCADE)"
    permissions ||--o{ role_permissions : "permission_id (CASCADE)"
    users ||--o{ refresh_tokens : "user_id (CASCADE)"
    users ||--o{ user_identities : "user_id (CASCADE)"

    departments {
        int id PK
        varchar name UK
    }
    users {
        bigint id PK
        varchar email UK
        varchar password_hash "nullable"
        varchar full_name
        varchar phone "nullable"
        varchar job_title "nullable"
        int department_id FK "nullable"
        boolean is_active
        timestamptz last_login_at "nullable"
        timestamptz created_at
        timestamptz updated_at
    }
    roles {
        int id PK
        varchar name UK
        varchar description
    }
    permissions {
        int id PK
        varchar code UK
        varchar description
    }
    user_roles {
        bigint user_id PK,FK
        int role_id PK,FK
    }
    role_permissions {
        int role_id PK,FK
        int permission_id PK,FK
    }
    refresh_tokens {
        bigint id PK
        bigint user_id FK
        char token_hash UK
        timestamptz expires_at
        timestamptz revoked_at "nullable"
        timestamptz created_at
    }
    user_identities {
        bigint id PK
        bigint user_id FK
        varchar provider
        varchar provider_subject
        varchar email "nullable"
        timestamptz created_at
    }
```

Plain-text version:
```
departments 1 ──< users >── user_roles >── 1 roles 1 ──< role_permissions >── 1 permissions
                  │ 1
                  ├──< refresh_tokens
                  └──< user_identities        (──< = "one to many")
```

### When each SQL operation happens

**SELECT**
| Where | SQLAlchemy | SQL (simplified) |
|---|---|---|
| `user_repo.get_by_email` | `select(User).where(User.email == email)` `.first()` | `SELECT … FROM users WHERE users.email = %(email)s` |
| `user_repo.get_by_id`, `get_current_user` | `db.get(User, id)` | `SELECT … FROM users WHERE users.id = %(pk)s` (skipped if the object is already in the session) |
| `user_repo.get_permission_codes` | joins + `.distinct()` | `SELECT DISTINCT permissions.code FROM permissions JOIN role_permissions ON role_permissions.permission_id = permissions.id JOIN user_roles ON user_roles.role_id = role_permissions.role_id WHERE user_roles.user_id = %(id)s ORDER BY permissions.code` |
| `user_repo.get_role_names` | join | `SELECT roles.name FROM roles JOIN user_roles ON user_roles.role_id = roles.id WHERE user_roles.user_id = %(id)s ORDER BY roles.name` |
| `user_repo.list_users` / `list_users_in_department` | `select(User)…order_by(User.id)` | `SELECT … FROM users [WHERE department_id = %(d)s] ORDER BY users.id` |
| `role_repo.get_by_name` / `get_by_names` | `where(Role.name == …)` / `.in_(names)` | `SELECT … FROM roles WHERE roles.name IN (…)` |
| `role_repo.list_role_permissions` | `outerjoin` ×2 | `SELECT roles.name, roles.description, permissions.code FROM roles LEFT OUTER JOIN role_permissions … LEFT OUTER JOIN permissions … ORDER BY roles.name, permissions.code` |
| `token_repo.get_by_hash_for_update` | `.with_for_update()` | `SELECT … FROM refresh_tokens WHERE token_hash = %(h)s FOR UPDATE` |
| `identity_repo.get` | two `where` conditions | `SELECT … FROM user_identities WHERE provider = %(p)s AND provider_subject = %(s)s` |
| `department_repo.get_by_id` | `db.get(Department, id)` | `SELECT … FROM departments WHERE id = %(pk)s` |
| `health` | `db.execute(text("SELECT 1"))` | `SELECT 1` |
| `db.refresh(user)` (register/create) | reload row | `SELECT … FROM users WHERE id = …` |

**INSERT**
| Where | Rows |
|---|---|
| `user_repo.add_user` (`db.add` + `db.flush`) | `users` — flushed immediately so `user.id` exists (`INSERT … RETURNING id`) |
| `user_repo.add_user_role`, `user_repo.set_user_roles` | `user_roles` |
| `token_repo.add` (via `issue_refresh_token`) | `refresh_tokens` |
| `identity_repo.add` | `user_identities` |
| Seed migration | `departments`, `roles`, `permissions`, `role_permissions` |

**UPDATE**
| Where | SQL |
|---|---|
| `auth_service.login` | `UPDATE users SET last_login_at=…, [password_hash=…,] updated_at=now() WHERE id=…` |
| `user_service.update_me` / `update_user` | `UPDATE users SET <changed columns>, updated_at=now() WHERE id=…` |
| `oauth_service.sign_in_with_google` | `UPDATE users SET last_login_at=…, updated_at=now() …` |
| `auth_service.refresh` / `logout` (`row.revoked_at = now`) | `UPDATE refresh_tokens SET revoked_at=… WHERE id=…` |
| `token_repo.revoke_all_for_user` | `UPDATE refresh_tokens SET revoked_at=%(when)s WHERE user_id=%(uid)s AND revoked_at IS NULL` |

**DELETE** — only `user_repo.set_user_roles`: `DELETE FROM user_roles WHERE user_id = %(id)s`
(plus test clean-up `TRUNCATE users RESTART IDENTITY CASCADE` and the seed migration's `downgrade`).

**COMMIT** — `register_user`, `login`, `refresh` (3 paths: reuse, inactive, success), `logout` (only if a row
changed), `update_me`, `update_user`, `create_user`, `role_service.set_user_roles`, `sign_in_with_google`,
`scripts/create_admin.py`, test fixtures.

**FLUSH** — explicit only in `user_repo.add_user` (to obtain the new id before inserting links). Every
`commit()` also flushes pending changes first. (`autoflush=False`, so queries never flush implicitly.)

**ROLLBACK** — explicit in `register_user` and `create_user` on `IntegrityError`. Implicit whenever an
exception is raised before a commit: `get_db`'s `db.close()` returns the connection with the transaction
rolled back, which also releases any `FOR UPDATE` lock.

### How SQLAlchemy turns Python into SQL

| Python | What SQLAlchemy does |
|---|---|
| `select(User).where(User.email == email)` | Builds a SELECT; `User.email == email` becomes `users.email = %(email_1)s` with a **bound parameter** (never string concatenation → no SQL injection) |
| `db.scalars(stmt).first()` / `list(db.scalars(stmt))` | Executes, turns each row into a `User` object (or a scalar like a string) |
| `db.get(User, 5)` | Looks in the session's **identity map** first; only queries if not loaded |
| `db.add(obj)` | Marks the object *pending* — no SQL yet |
| `db.flush()` | Sends pending INSERT/UPDATE/DELETE inside the open transaction |
| `obj.field = value` / `setattr` | Marks the object *dirty*; becomes an UPDATE of only the changed columns at flush |
| `db.execute(update(...))` / `db.execute(delete(...))` | Sends that statement immediately |
| `db.commit()` | Flush + `COMMIT` — changes become permanent and visible to others |
| `db.rollback()` / closing without commit | `ROLLBACK` — pending changes discarded |

The connection pool (`engine`) and the psycopg 3 driver send the SQL to PostgreSQL. Constraints in the
database (UNIQUE, FK, CHECK) are the final guard: e.g. a duplicate email that slips past the Python check
raises `IntegrityError` at flush/commit.

### What is stored how

| Category | Data | Where |
|---|---|---|
| **Plaintext** (readable) | email, full name, phone, job title, department, `is_active`, timestamps, role/permission names, Google `sub` and email (`user_identities`) | PostgreSQL |
| **Hashed** (one-way) | Passwords → Argon2id (salted, slow) in `users.password_hash`; refresh tokens → SHA-256 in `refresh_tokens.token_hash` | PostgreSQL |
| **Signed** (readable, tamper-proof, **not encrypted**) | Access token (JWT, HMAC-SHA256); `oauth_session` cookie (itsdangerous signature); Google's ID token (RS256 by Google, verified then discarded) | Browser memory / cookie; never in the DB |
| **Never persisted by the app** | Plaintext passwords; raw refresh tokens (only in the cookie); access tokens; Google tokens; PKCE verifier/state/nonce (only in the 10-minute cookie) | — |
| **Secrets** | `JWT_SECRET_KEY`, `SESSION_SECRET_KEY`, `GOOGLE_CLIENT_SECRET`, DB password | `.env` only (git-ignored) |

---

## 3.7 Real-world execution scenarios

**1. A user logs in successfully.**
`auth.js` submit → `POST /api/auth/login` → `login` route → `auth_service.login`: SELECT user → Argon2 verify
OK → active → maybe rehash → `last_login_at` → `issue_refresh_token` (INSERT pending) → COMMIT → JWT → cookie
set → 200. `auth.js` → `/app.html` → `main()` → `refreshAccessToken()` (rotation: the login's refresh row is
revoked, a new one inserted) → `api("/api/me")` → `get_current_user` (SELECT) → `build_me` (2 joins) →
profile rendered → if permitted `loadUsers`.

**2. A user enters an incorrect password.**
`auth_service.login`: SELECT user found → `verify_password` → `False` → 401 "Invalid email or password"
(+ `WWW-Authenticate`). No commit, no row changes. `auth.js` shows "Invalid email or password." and clears the
password box.

**3. An unknown email attempts to log in.**
SELECT returns nothing → `verify_password(password, _DUMMY_HASH)` (same Argon2 cost) → the **same** 401 body.
Proven by `test_wrong_password_and_unknown_email_look_the_same`. A Google-only user (NULL hash) takes the
same path.

**4. An access token expires.**
Next `api()` call → `get_current_user` → `jwt.ExpiredSignatureError` → 401 "Token expired" → `api.js`
`refreshAccessToken()` (Flow 7: lock → `/refresh` → rotate → new JWT) → retries the original request once →
200. The user notices nothing.

```mermaid
sequenceDiagram
    participant J as app.js
    participant A as api.js
    participant S as FastAPI
    J->>A: api("/api/users")
    A->>S: GET /api/users (expired JWT)
    S-->>A: 401 Token expired
    A->>S: POST /api/auth/refresh (cookie)
    S-->>A: 200 new JWT + new cookie
    A->>S: GET /api/users (new JWT)
    S-->>A: 200 [...]
    A-->>J: Response 200
```

**5. A refresh token expires.**
After 7 days without use, the browser has already deleted the cookie (`max_age`), so `/refresh` gets
"No refresh token" → 401. If an expired cookie were still sent, `auth_service.refresh` finds the row,
`expires_at <= now` → 401 "Refresh token expired" (row left unchanged, nothing committed). `api.js` returns
false → `app.js` `toLogin()`.

**6. A refresh token is reused.**
Flow 8: the row is found with `revoked_at` set → `revoke_all_for_user` UPDATE → COMMIT → 401 "reuse
detected". Every session of that user dies; they must log in again. Proven by
`test_refresh_rotates_and_reuse_revokes_everything`.

**7. A user logs out.**
Flow 9: `logout()` clears memory → `POST /api/auth/logout` → row `revoked_at` UPDATE → COMMIT → cookie cleared
→ 204 → login page (its refresh check gets 401 "No refresh token" — expected).

**8. An administrator deactivates a user.**
Flow 10: `UPDATE users SET is_active=false`. The target's next request → 401 → refresh → their row revoked →
401 → login page. Password login → 403; Google → `?error=deactivated`.

**9. An administrator changes an employee's role.**
Swagger `PUT /api/users/{id}/roles {"roles": ["manager"]}` → `manage_roles` → `role_service.set_user_roles`
→ `DELETE FROM user_roles WHERE user_id=…` + `INSERT (id, manager_role_id)` → COMMIT → 200. The employee's
**existing** JWT now carries manager rights, because `get_principal` reloads permissions on every request
(`test_role_change_applies_to_an_existing_token`). Their page shows the People table after a reload.

**10. An employee attempts to access manager functionality.**
`GET /api/users` → `get_current_user` OK → `get_principal` → codes `{profile:update}` → `checker` → 403
"You do not have permission to do this". In the UI the table is simply never shown (`canListUsers` false);
calling the API from the Console still gets 403.

**11. A manager attempts to access another department.**
List: `list_visible_users` → `list_users_in_department(db, manager_dept)` — other departments never appear.
Single: `GET /api/users/{sara_id}` → `get_visible_user` → `can_see` false → 404 "User not found", identical
to a non-existent id. Edit: `PATCH` → same 404 before any field logic.

**12. A user tries to edit an unauthorized field.**
- Own profile: `PATCH /api/me {"is_active": false}` → `MeUpdate` `extra="forbid"` → **422**.
- Manager on a teammate: `PATCH /api/users/{id} {"is_active": false}` → schema OK (field exists in `UserUpdate`)
  → `editable_fields` = `{phone, job_title}` → `forbidden = ["is_active"]` → **403** "You may not change: is_active".
- Anyone: `{"email": …}` or `{"roles": …}` on either endpoint → **422** (not in the schema).
No UPDATE runs in any case.

**13. A user attempts to assign themselves an administrator role.**
| Attempt | Stopped by | Result |
|---|---|---|
| Employee `PUT /api/users/{own}/roles` | `manage_roles` permission check | 403 |
| `PATCH /api/me {"roles": ["admin"]}` | `MeUpdate` allowlist | 422 |
| `POST /api/auth/register` with `"role"` | `RegisterRequest` `extra="forbid"` | 422 |
| An admin changing their **own** roles | `set_user_roles` self guard | 403 |
| A `users:create`-only role creating an admin | `create_user` escalation check | 403 |

**14. Two browser tabs attempt token refresh simultaneously.**
```
Tab A: navigator.locks.request("auth-poc-refresh") → acquires → POST /refresh (cookie T1)
Tab B: navigator.locks.request(...)                → waits
Server: A's request: SELECT … FOR UPDATE T1 → revoke T1, insert T2 → COMMIT → Set-Cookie T2
Tab A: response received → cookie jar now holds T2 → lock released
Tab B: acquires → POST /refresh (cookie T2, the NEW one) → revoke T2, insert T3 → OK
```
Inside one tab, simultaneous 401s share the single `refreshing` Promise (one request). Without these
protections, B would send T1 after A had revoked it → reuse detection → both tabs logged out. On the server,
the `FOR UPDATE` lock makes even a true race safe: the second request waits, then sees "revoked".

**15. Google authentication fails.**
| Cause | What happens |
|---|---|
| User clicks **Cancel** at Google | Google redirects with `?error=access_denied`; `authorize_access_token` raises → `logger.exception` → 303 `/?error=google_failed` |
| `state` missing/mismatched (expired `oauth_session`, different host `localhost` vs `127.0.0.1`, forged link) | Authlib raises a state-mismatch error → `google_failed` |
| ID token invalid / network error to Google | Raises → `google_failed` |
| `GOOGLE_CLIENT_ID/SECRET` missing | `/login` → 503; `/callback` → `google_unavailable` |
| `email_verified` not true | `GoogleSignInError("unverified_email")` → `/?error=unverified_email` |
| Account deactivated | `GoogleSignInError("deactivated")` → `/?error=deactivated` |
| `redirect_uri_mismatch` / `invalid_client` | Shown **on Google's page**; our callback is never reached |
In every case no session is created and nothing is committed. `auth.js` shows a fixed message and cleans the URL.
