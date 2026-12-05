# Auth POC — Complete Guide

> **Who this is for:** someone who knows basic programming and wants to understand, run, debug, change and
> explain this project — line by line, without guessing.
>
> **Source of truth:** every file name, function name, endpoint and table in this guide was read from the
> actual repository in `C:\dev\auth-poc`. Where something is *not* implemented, the guide says so.

---

## How to use the six documents

| Document | Read it when you want to… |
|---|---|
| **AUTH_POC_COMPLETE_GUIDE.md** (this file) | Understand *how and why* the app was built, chapter by chapter, and what every file does |
| **ARCHITECTURE_AND_EXECUTION_FLOW.md** | See how the parts connect, follow one request from the browser to PostgreSQL, the nine main flows with diagrams, and which SQL runs |
| **ARCHITECTURE_DEEP_DIVE.md** | Follow the data and its format between every pair of files, the full life of the access and refresh tokens, Google sign-in and authorization in detail, with a function card for each important function |
| **COMMANDS.md** | Find the exact command for any task (venv, PostgreSQL, Alembic, server, tests, Git, debugging) |
| **TESTING_GUIDE.md** | Install from scratch, run the app, and test every feature by hand and with pytest |
| **SECURITY_DESIGN.md** | Understand each security decision, what attack it stops, and what production would still need |

**Labels used everywhere:**

- ✅ **Implemented** — it exists in the code today.
- 💡 **Recommended** — a good idea that is *not* in the code yet.
- ⚠️ **Note** — a limitation or a detail that is easy to get wrong.

---

## Table of contents

1. [The big picture in plain English](#1-the-big-picture-in-plain-english)
2. [Key terms you need first](#2-key-terms-you-need-first)
3. [Stage 1 — Prerequisites and environment](#3-stage-1--prerequisites-and-environment)
4. [Stage 2 — Backend foundation](#4-stage-2--backend-foundation)
5. [Stage 3 — Database: models, migrations, seed data](#5-stage-3--database-models-migrations-seed-data)
6. [Stage 4 — Authentication](#6-stage-4--authentication)
7. [Stage 5 — Authorization](#7-stage-5--authorization)
8. [Stage 6 — Sessions: refresh tokens, rotation, logout](#8-stage-6--sessions-refresh-tokens-rotation-logout)
9. [Stage 7 — Frontend](#9-stage-7--frontend)
10. [Stage 8 — Sign in with Google](#10-stage-8--sign-in-with-google)
11. [Stage 9 — Automated tests and documentation](#11-stage-9--automated-tests-and-documentation)
12. [File-by-file reference (Part 4)](#12-file-by-file-reference)
13. [Project dependency map](#13-project-dependency-map)
14. [Implemented vs. not implemented — honest status](#14-implemented-vs-not-implemented--honest-status)
15. [Interview preparation](#15-interview-preparation)

---

## 1. The big picture in plain English

Imagine an office building:

- The **reception desk** checks your ID card before you go in → **authentication** ("who are you?").
- Your **badge colour** decides which floors you may visit → **authorization** ("what may you do?").
- Some badges only open **your own department's floor** → **department scope**.
- Even on the right floor, some cabinets are locked to you → **field-level permissions**.
- A **day pass** expires quickly; a **parking permit** lasts a week and can be swapped for a new day pass →
  **access token** (15 min) and **refresh token** (7 days).
- You can also enter by showing a **passport from a trusted country** → **Sign in with Google**.

The Auth POC does exactly this for a small web app with **users, departments and roles**:

| Who | Can do |
|---|---|
| **employee** | See and edit their own profile (name, phone) |
| **manager** | Also see people **in their own department**, and edit their phone and job title |
| **admin** | See and edit everyone, create users, assign roles, deactivate accounts |

**What the user sees:** a login page (`/`) with email/password and "Sign in with Google", and an app page
(`/app.html`) with their profile, a *People* table (managers/admins) and an *Edit* dialog.

**What runs behind it:** a FastAPI server talking to PostgreSQL, enforcing every rule on the server.

```mermaid
flowchart LR
    B["Browser<br/>HTML · CSS · JavaScript"] -- "HTTP requests" --> F["FastAPI<br/>(Python)"]
    F -- "SQL" --> P[("PostgreSQL")]
    F -- "JSON + cookies" --> B
    F -. "only during Sign in with Google" .-> G["Google"]
```

---

## 2. Key terms you need first

| Term | Simple meaning | Where in this project |
|---|---|---|
| **HTTP request / response** | A message from the browser ("GET /api/me") and the server's answer (status code + body) | Every API call |
| **Status code** | A number summarising the answer: 200 OK, 201 Created, 204 No Content, 401 "who are you?", 403 "not allowed", 404 "not found", 422 "bad input" | `HTTPException(...)` in services |
| **API endpoint** | One URL + method the server answers, e.g. `POST /api/auth/login` | `app/routers/*.py` |
| **JSON** | Text format for data: `{"email": "a@b.com"}` | Request and response bodies |
| **Hash** | A one-way fingerprint of data. You can't turn it back into the original. | Passwords, refresh tokens |
| **Token** | A string that proves something (identity, a session) | Access token (JWT), refresh token |
| **JWT** | "JSON Web Token": a small JSON message plus a signature that proves the server created it | `create_access_token` |
| **Cookie** | A small value the browser stores and automatically sends back to the same site | `refresh_token`, `oauth_session` |
| **ORM** | "Object-Relational Mapper": you work with Python objects; it writes SQL for you | SQLAlchemy, `app/models/` |
| **Migration** | A versioned script that changes the database structure (or inserts starting data) | `alembic/versions/` |
| **Schema (Pydantic)** | A class that describes the exact shape of request/response data and validates it | `app/schemas/` |
| **Dependency injection** | FastAPI runs helper functions *before* your endpoint and passes in their results | `Depends(get_db)`, `Depends(get_current_user)` |
| **Middleware** | Code that wraps **every** request/response | `SessionMiddleware` in `main.py` |
| **Transaction** | A group of database changes saved together (**commit**) or thrown away together (**rollback**) | `db.commit()` in services |
| **RBAC** | Role-Based Access Control: users get roles, roles grant permissions | `roles`, `permissions` tables |

---

## 3. Stage 1 — Prerequisites and environment

### Why we needed it
Before writing any code, the computer needs the right tools and an isolated place for this project's
packages, plus a safe place for secrets.

### Tools

| Tool | Version used | Purpose |
|---|---|---|
| Python | 3.12.10 | Runs the backend |
| PostgreSQL | 18.7 (`psql` on PATH) | Stores users, roles, sessions |
| VS Code | — | Editor + integrated terminal (PowerShell on Windows) |
| A browser with DevTools | Chrome/Edge/Brave | Run the frontend; inspect Network, Cookies, Console |
| Google Cloud account (optional) | 2-Step Verification ON | Only for "Sign in with Google" |

⚠️ **Note — PATH problem we hit:** after installing PostgreSQL, `psql` was "not recognized". The fix was
adding `C:\Program Files\PostgreSQL\18\bin` to the user PATH and restarting VS Code.

### Virtual environment (venv)
A **venv** is a private folder (`.venv/`) holding this project's Python packages, so they don't clash with
other projects. Commands are in **COMMANDS.md §1–3**.

### Packages — `requirements.txt` (✅ exists, generated by `pip freeze`)
The important ones (exact pinned versions are in the file):

| Package | Version | Why |
|---|---|---|
| `fastapi` | 0.165.0 | Web framework: routing, validation, dependency injection, Swagger UI |
| `uvicorn` | 0.55.0 | The server process that runs FastAPI |
| `starlette` | 1.10.0 | FastAPI's foundation (requests, responses, `SessionMiddleware`, `StaticFiles`) |
| `pydantic`, `pydantic-settings` | 2.14.4 / 2.16.3 | Data validation; reading `.env` |
| `email-validator` | 2.4.0 | Makes `EmailStr` work |
| `python-multipart` | 0.0.34 | Lets FastAPI read **form data** (needed by `/login`) |
| `SQLAlchemy` | 2.1.9 | ORM |
| `psycopg` (+ `psycopg-binary`) | 3.3.9 | PostgreSQL driver |
| `alembic` | 1.20.1 | Migrations |
| `argon2-cffi` | 25.1.0 | Argon2id password hashing |
| `PyJWT` | 2.15.1 | Create/verify JWTs |
| `Authlib` | 1.9.10 | Google OAuth 2.0 / OpenID Connect client |
| `httpx` | 0.29.0 | HTTP client used by Authlib (and by `TestClient`) |
| `itsdangerous` | 2.2.0 | Signs the `oauth_session` cookie |
| `pytest` | 9.2.0 | Test runner |
| `python-dotenv` | 1.2.4 | Read `.env` in `tests/conftest.py` |

### Environment variables — `.env` and `app/core/config.py`

**Problem it solves:** passwords and secret keys must never be written in code or committed to Git.

- `.env` (✅ exists, **ignored by Git** via `.gitignore`) holds the real values.
- `.env.example` (✅ exists) documents every variable **without** real secrets.
- `app/core/config.py` reads them into one typed `settings` object.

```python
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    jwt_secret_key: str = Field(min_length=32)
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    refresh_cookie_secure: bool = True
    allowed_origins: list[str] = ["http://127.0.0.1:8000", "http://localhost:8000"]

    session_secret_key: str = Field(min_length=32)
    google_client_id: str | None = None
    google_client_secret: str | None = None
    google_redirect_uri: str = "http://127.0.0.1:8000/api/auth/oauth/google/callback"


settings = Settings()
```

How it works:

- `BaseSettings` looks for each field in **environment variables first**, then in `.env`
  (`DATABASE_URL` → `database_url`; names are case-insensitive).
- `extra="ignore"`: unrelated lines in `.env` (like `TEST_DATABASE_URL`) don't cause errors.
- A field **without a default** (`database_url`) is **required** — the app won't start without it.
- `Field(min_length=32)`: the app **refuses to start** with a short, guessable secret such as `change-me`.
- `refresh_cookie_secure: bool = True`: safe default for production. For local `http://` you set
  `REFRESH_COOKIE_SECURE=false` in `.env`, otherwise some browsers refuse the cookie.
- `settings = Settings()` runs **once**, the first time any file imports `app.core.config`. Every other
  file then does `from app.core.config import settings`.

| Variable | Required? | Used by |
|---|---|---|
| `DATABASE_URL` | Yes | `app/db/session.py`, `alembic/env.py` |
| `JWT_SECRET_KEY` | Yes (≥32 chars) | `create_access_token`, `decode_access_token` |
| `SESSION_SECRET_KEY` | Yes (≥32 chars) | `SessionMiddleware` (Google sign-in state) |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | No (15) | JWT `exp` |
| `REFRESH_TOKEN_EXPIRE_DAYS` | No (7) | Refresh row `expires_at`, cookie `max_age` |
| `REFRESH_COOKIE_SECURE` | No (`true`) | Refresh cookie and `oauth_session` cookie `Secure` flag |
| `ALLOWED_ORIGINS` | No (local addresses) | `check_origin` |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | No | Google sign-in (disabled when empty) |
| `TEST_DATABASE_URL` | For tests | `tests/conftest.py` only |

**Verify:** start the server; if a required value is missing you see a Pydantic error like
`database_url  Field required` or `String should have at least 32 characters`.

### Database and database user
We used an existing PostgreSQL role **`aiden_user`** and a database **`db_auth`** owned by it. The
connection string format is `postgresql+psycopg://USER:PASSWORD@localhost:5432/db_auth`
(`+psycopg` tells SQLAlchemy to use the psycopg 3 driver).

---

## 4. Stage 2 — Backend foundation

### 4.1 `app/main.py` — the application entry point

**Why:** one place creates the FastAPI app and plugs every piece in. Uvicorn is started with
`uvicorn app.main:app` = "in module `app/main.py`, use the variable `app`".

```python
app = FastAPI(title="Auth POC")
```
Creates the application. The title appears in Swagger UI at `/docs`.

```python
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret_key,
    session_cookie="oauth_session",
    max_age=600,                               # 10 minutes is plenty for a sign-in
    path="/api/auth/oauth",                    # only sent to the Google login/callback endpoints
    same_site="lax",                           # must be sent when Google redirects back
    https_only=settings.refresh_cookie_secure,
)
```
Adds Starlette's `SessionMiddleware`, which gives each request a `request.session` dictionary stored in a
**signed** cookie named `oauth_session`. Only the Google sign-in uses it (to remember `state`, `nonce` and
the PKCE verifier between "go to Google" and "come back"). Details in [Chapter 10](#10-stage-8--sign-in-with-google).

```python
@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    errors = [{k: v for k, v in e.items() if k not in ("input", "ctx")} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})
```
When Pydantic rejects a request (wrong type, missing field, extra field), FastAPI normally returns the
error **including the submitted value** (`input`). This handler removes `input` and `ctx`, so a rejected
**password** is never echoed back in the response or copied into logs by a proxy.

```python
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(me.router)
app.include_router(users.router)
app.include_router(roles.router)
app.include_router(google.router)
```
Each router file contributes a group of endpoints.

```python
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
```
Serves the `frontend/` folder. It is mounted **last**, so `/api/...` routes are matched first; anything
else (e.g. `/app.html`, `/js/api.js`) is a file. `html=True` serves `index.html` for `/`.
Because pages and API share **one origin** (`http://127.0.0.1:8000`), there is **no CORS setup** and
`SameSite=Strict` cookies work.

⚠️ **No CORS middleware exists** — that's intentional. If you ever host the frontend on another domain,
you would need it (and would have to revisit the cookie design).

### 4.2 `app/db/session.py` — database connection

```python
engine = create_engine(settings.database_url, pool_pre_ping=True)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
```

| Line | What | Why |
|---|---|---|
| `create_engine(...)` | A **connection pool** to PostgreSQL, created once | Opening a connection per request would be slow |
| `pool_pre_ping=True` | Tests a pooled connection before using it | Survives PostgreSQL restarts without errors |
| `sessionmaker(...)` | A factory that makes **Session** objects | A Session = one unit of work / transaction |
| `autoflush=False` | SQL is only sent when we `flush()`/`commit()` | Predictable: no surprise SQL in the middle of logic |
| `expire_on_commit=False` | Objects keep their values after `commit()` | We can still read `user.id` etc. to build the response |
| `get_db()` with `yield` | FastAPI dependency: opens a session, gives it to the endpoint, **always** closes it | Closing returns the connection to the pool and **rolls back anything not committed** |

**Important rule used everywhere:** services call `db.commit()` explicitly. If an exception happens
before the commit, nothing is saved — `db.close()` in `finally` discards it.

### 4.3 `app/routers/health.py` — the first endpoint

```python
@router.get("/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.exception("Health check: database unreachable")
        return JSONResponse(status_code=503, content={"status": "error", "database": "unreachable"})
    return {"status": "ok", "database": "ok"}
```
`GET /api/health` proves three things at once: the server runs, the app can reach PostgreSQL, and the
`.env` settings are correct. On failure it returns **503** with a generic message, and the real error goes
to the Uvicorn terminal via `logger.exception` (never to the client).

**Verify:** open `http://127.0.0.1:8000/api/health` → `{"status":"ok","database":"ok"}`.

### 4.4 Routing and dependency injection — the pattern used everywhere

Every endpoint follows the same shape:

```python
@router.get("/me", response_model=MeOut)
def read_me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return user_service.build_me(db, user)
```

- `@router.get("/me", ...)`: the method and path (the router adds its prefix `/api`).
- `response_model=MeOut`: FastAPI converts the return value through `MeOut` — **only fields listed in the
  schema leave the server**. That's why `password_hash` can never leak, even though the `User` object has it.
- Parameters with `Depends(...)` are **dependencies**: FastAPI calls them first. If one raises an
  `HTTPException`, the endpoint body never runs.
- FastAPI **caches** a dependency per request: `get_db` appears in several dependencies of one request,
  but it runs once, so everything shares **one session** (and one transaction).

**Layering (separation of concerns):**

```mermaid
flowchart TD
    R["routers/<br/>HTTP only: path, method, status code, dependencies, which service to call"]
    S["services/<br/>business + security rules · decides what's allowed · commits"]
    RP["repositories/<br/>database queries only (select / insert / update / delete) · never commit"]
    M["models/<br/>table definitions"]
    C["core/<br/>used by all: settings, hashing and tokens, cookies, OAuth client, Principal"]
    R --> S --> RP --> M
    R -.-> C
    S -.-> C
```
Every `db.commit()` lives in `services/` (plus `scripts/create_admin.py` and the test fixtures).

### 4.5 Error handling — how errors reach the browser

| Error source | Mechanism | What the client gets |
|---|---|---|
| Bad input shape | Pydantic → `RequestValidationError` → custom handler in `main.py` | **422** `{"detail": [ {type, loc, msg}, ... ]}` (no `input`) |
| A rule is broken | Service raises `HTTPException(status, "message")` | That status + `{"detail": "message"}` |
| Missing/invalid token | `OAuth2PasswordBearer` or `get_current_user` | **401** + `WWW-Authenticate: Bearer` header |
| Google sign-in problem | `GoogleSignInError` or any exception in the callback | **303 redirect** to `/?error=<code>` |
| Unexpected bug | Unhandled exception | **500** "Internal Server Error"; traceback only in the terminal |

---

## 5. Stage 3 — Database: models, migrations, seed data

### 5.1 `app/db/base.py` — the base class and naming rules

```python
NAMING_CONVENTION = {
    "pk": "pk_%(table_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "ix": "ix_%(column_0_label)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
```
- `DeclarativeBase`: every model class inherits from `Base`, which registers its table in
  `Base.metadata` (a catalogue of all tables).
- The naming convention gives every constraint a **predictable name** (`uq_users_email`,
  `fk_users_department_id_departments`). Alembic needs stable names to change or drop constraints later.

### 5.2 Models — `app/models/` (8 tables)

All models use SQLAlchemy 2's typed style: `Mapped[type]` + `mapped_column(...)`.
`Mapped[str | None]` means the column is nullable; `Mapped[str]` means NOT NULL.

⚠️ **No `relationship()` objects are defined.** Tables are connected by **foreign keys** in the database,
and the code writes **explicit joins** in repository queries. (You can't write `user.roles` in Python.)

| Model (file) | Table | Columns (key ones) | Notes |
|---|---|---|---|
| `Department` (`department.py`) | `departments` | `id` (Identity PK), `name` (unique) | Seeded: Engineering, Sales, Human Resources |
| `User` (`user.py`) | `users` | `id` BigInteger PK, `email` unique, `password_hash` nullable, `full_name`, `phone`, `job_title`, `department_id` FK, `is_active` (default true), `last_login_at`, `created_at`, `updated_at` | Check constraint `email = lower(email)`; `department_id` → `departments.id` **ON DELETE SET NULL** |
| `Role` (`role.py`) | `roles` | `id`, `name` unique, `description` | admin, manager, employee |
| `Permission` (`permission.py`) | `permissions` | `id`, `code` unique, `description` | 7 codes like `users:read:dept` |
| `UserRole` (`user_role.py`) | `user_roles` | PK (`user_id`, `role_id`) | user → **CASCADE**; role → **RESTRICT** |
| `RolePermission` (`role_permission.py`) | `role_permissions` | PK (`role_id`, `permission_id`) | both → **CASCADE** |
| `RefreshToken` (`refresh_token.py`) | `refresh_tokens` | `id`, `user_id` FK, `token_hash` CHAR(64) unique, `expires_at`, `revoked_at`, `created_at` | One row per session; stores only a hash |
| `UserIdentity` (`user_identity.py`) | `user_identities` | `id`, `user_id` FK, `provider`, `provider_subject`, `email`, `created_at` | Unique (`provider`, `provider_subject`) |

A closer look at `User`:

```python
class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("email = lower(email)", name="email_lowercase"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    ...
    is_active: Mapped[bool] = mapped_column(server_default=true())
    ...
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
```
- `Identity()`: PostgreSQL generates the id (`GENERATED BY DEFAULT AS IDENTITY`).
- `password_hash` is **nullable** on purpose: users created by Google sign-in have **no password**.
- `CheckConstraint`: the **database itself** refuses an uppercase email — a safety net under the
  Pydantic lowercasing.
- `server_default=true()`: the database fills `is_active = true` when the app doesn't send it.
- `onupdate=func.now()`: SQLAlchemy adds `updated_at = now()` to every UPDATE of a user row.

**What the ON DELETE rules mean in practice:**

| Foreign key | Rule | If the parent row is deleted… |
|---|---|---|
| `users.department_id` → `departments` | SET NULL | users stay, their `department_id` becomes NULL |
| `user_roles.user_id` → `users` | CASCADE | the user's role links are deleted too |
| `user_roles.role_id` → `roles` | RESTRICT | PostgreSQL **refuses** to delete a role still assigned to someone |
| `role_permissions.*` | CASCADE | links disappear with the role/permission |
| `refresh_tokens.user_id`, `user_identities.user_id` → `users` | CASCADE | sessions and Google links disappear with the user |

`app/models/__init__.py` imports all 8 models so that `import app.models` registers every table in
`Base.metadata` — Alembic relies on that.

### 5.3 Alembic — versioned database changes

**Why:** `Base.metadata.create_all()` can only create missing tables; it can't *change* existing ones, has
no history and can't undo. Alembic keeps numbered **revisions**; the database remembers which one it is on
in the table `alembic_version`.

`alembic.ini` (✅) — important settings: `script_location = %(here)s/alembic`,
`prepend_sys_path = .` (so `import app...` works), a date-prefixed `file_template`, and an **empty**
`sqlalchemy.url` (the URL comes from `.env`).

`alembic/env.py` (✅) — the three lines we added:

```python
import app.models  # noqa: F401  (loads every model so Base.metadata knows all tables)
from app.core.config import settings
from app.db.base import Base
...
config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))
...
target_metadata = Base.metadata
```
- The URL comes from `settings` (`.env`), so the password is never in `alembic.ini`.
- `.replace("%", "%%")`: Alembic's config treats `%` as special; doubling it keeps URL-encoded passwords safe.
- `target_metadata = Base.metadata` lets `alembic revision --autogenerate` compare models to the database.

**The 4 migrations (in order):**

| Revision | File | What it does |
|---|---|---|
| `2c26d4ee163e` | `…_create_departments_and_users.py` | Creates `departments`, `users` (+ index on `department_id`) — autogenerated |
| `b64af6a1b71d` | `…_create_roles_permissions_and_link_tables.py` | Creates `permissions`, `roles`, `role_permissions`, `user_roles` — autogenerated |
| `877318c56a87` | `…_create_refresh_tokens_and_user_.py` | Creates `refresh_tokens`, `user_identities` — autogenerated |
| `5b09919592b5` | `…_seed_departments_roles_and_permissions.py` | **Data migration** (hand-written): inserts departments, roles, permissions and role→permission links |

⚠️ Autogenerate only **creates the script**; nothing changes in the database until `alembic upgrade head`.

### 5.4 Seed data (migration `5b09919592b5`)

```python
ROLE_PERMISSIONS = {
    "employee": ["profile:update"],
    "manager": ["profile:update", "users:read:dept", "users:update:dept"],
    "admin": ["profile:update", "users:read:all", "users:update:all", "users:create", "roles:manage"],
}
```
- Data is written **inside** the migration (not imported from `app/`), because a migration is a snapshot:
  it must produce the same rows forever, even if app code changes.
- `op.bulk_insert(...)` inserts departments, roles and permissions.
- Links are inserted **by name**, never by guessed ids:
  ```sql
  INSERT INTO role_permissions (role_id, permission_id)
  SELECT r.id, p.id FROM roles r, permissions p
  WHERE r.name = :role AND p.code = :code
  ```
- `downgrade()` deletes exactly those rows (`= ANY(:names)`).

⚠️ **Note — seed descriptions vs. behaviour:** a few description texts are older than the final rules.
`roles:manage` says "…change role permissions…" but **no endpoint changes a role's permissions** (only
assigning roles to users exists). `profile:update` says "Edit own phone number" but `PATCH /api/me` also
allows `full_name`. `users:update:dept` says "Edit job title" but managers may edit `phone` **and**
`job_title`. The **code** is the truth; the descriptions are labels only (shown by `GET /api/roles`).

**Verify Stage 3:** `alembic current` shows `5b09919592b5 (head)`; in psql `\dt` lists 9 tables
(8 + `alembic_version`).

---

## 6. Stage 4 — Authentication

### 6.1 Pydantic schemas — the shape of data in and out

**Why:** the server must never trust what the browser sends. A schema lists the **only** fields accepted
(input) or returned (output) and checks their types and limits **before** your code runs.

| Schema | File | Used for | Key rules |
|---|---|---|---|
| `RegisterRequest` | `schemas/auth.py` | `POST /api/auth/register` body; also reused by `create_admin.py` | `extra="forbid"`, `EmailStr`, name 1–120, password 12–128, email lower-cased, name trimmed, password must not contain the email's name part |
| `TokenOut` | `schemas/auth.py` | Response of `/login` and `/refresh` | `access_token`, `token_type="bearer"`, `expires_in` (seconds) |
| `UserOut` | `schemas/user.py` | Response for one user | `from_attributes=True` (reads a SQLAlchemy object); **no `password_hash`** |
| `MeOut(UserOut)` | `schemas/user.py` | `GET/PATCH /api/me` response | adds `roles`, `permissions` |
| `MeUpdate` | `schemas/user.py` | `PATCH /api/me` body | **only** `full_name`, `phone`; `extra="forbid"` |
| `UserUpdate(MeUpdate)` | `schemas/user.py` | `PATCH /api/users/{id}` body | adds `job_title`, `department_id`, `is_active` |
| `UserCreate(RegisterRequest)` | `schemas/user.py` | `POST /api/users` body | adds `department_id`, `roles` (default `["employee"]`) |
| `RoleOut`, `UserRolesUpdate`, `UserRolesOut` | `schemas/role.py` | Role endpoints | `UserRolesUpdate.roles`: 1–10 items, `extra="forbid"` |

### 6.2 User registration — `POST /api/auth/register`

**Problem it solves:** let a new person create an account safely, always as the lowest role.

**The schema (`schemas/auth.py`):**
```python
class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=12, max_length=128)
```
- `extra="forbid"`: sending `"role": "admin"` → **422**. Nobody can pick their own role here.
- `max_length=128` on the password: stops someone sending a 10 MB "password" to make hashing slow.

```python
    @model_validator(mode="after")
    def password_not_email_name(self) -> "RegisterRequest":
        local_part = self.email.split("@")[0]
        if len(local_part) >= 3 and local_part in self.password.lower():
            raise ValueError("Password must not contain the name part of your email")
        return self
```
Runs after the field checks. `neha@example.com` cannot use a password containing `neha`.

**The route (`routers/auth.py`):**
```python
@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(data: RegisterRequest, db: Session = Depends(get_db)):
    return auth_service.register_user(db, data)
```

**Function name:** `register_user`
**File location:** `app/services/auth_service.py`
**Purpose:** create a user with a hashed password and the default `employee` role.
**Who calls this function?** `register()` in `app/routers/auth.py`.
**What happens inside it?**
1. `user_repo.get_by_email(db, data.email)` → if found, **409** "Email already registered".
2. `role_repo.get_by_name(db, DEFAULT_ROLE)` (`"employee"`) → if missing, `RuntimeError` (the seed migration wasn't run → 500).
3. Builds `User(email, full_name, password_hash=hash_password(password))`.
4. `user_repo.add_user(db, user)` → `db.add` + `db.flush()` (sends the INSERT so PostgreSQL assigns `user.id`).
5. `user_repo.add_user_role(db, user.id, role.id)` → adds a `UserRole` row.
6. `db.commit()` saves both rows together.
7. On `IntegrityError` (two sign-ups with the same email at the same instant hit the UNIQUE constraint) → `db.rollback()` + **409**.
8. `db.refresh(user)` re-reads the row to get database-filled values (`is_active`, `created_at`).
**Which other functions does it call?** `get_by_email`, `get_by_name`, `hash_password`, `add_user`, `add_user_role`.
**Does it communicate with the database?** Yes: SELECT users, SELECT roles, INSERT users, INSERT user_roles, COMMIT, SELECT (refresh).
**What information does it receive?** `db` session and a validated `RegisterRequest`.
**What does it return?** The `User` object → converted by `response_model=UserOut` to JSON (201).
**What happens if it fails?** 409 duplicate email; 422 (schema) for invalid input; 500 if seed data is missing.
**Simple real-world example:** a new joiner fills a form at reception; reception checks the name isn't already on the list, gives a visitor badge (employee), and files the record.

⚠️ **Not implemented:** email verification for password sign-ups (anyone can register any email address),
and there is **no registration page** in the frontend — use Swagger (`/docs`) or curl.

**Verify:** Swagger → `POST /api/auth/register` → **201** with user JSON (no `password_hash`); same email
again → **409**.

### 6.3 Password hashing with Argon2id — `app/core/security.py`

**Why:** if the database leaks, attackers must not get passwords. A **hash** is one-way; Argon2id is
deliberately **slow and memory-hungry**, so guessing billions of passwords is expensive. Each hash includes
a random **salt**, so two users with the same password get different hashes.

```python
_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)
```
- `PasswordHasher()` uses argon2-cffi's default **Argon2id** parameters.
- A stored hash looks like `$argon2id$v=19$m=65536,t=3,p=4$<salt>$<hash>` — the parameters and salt are
  inside the string, so `verify` knows how to recompute it.
- `verify_password` turns "wrong password" **and** "corrupted hash" into a plain `False` (never crashes).
- `needs_rehash` is true if the library's recommended parameters changed since the hash was made; login
  then upgrades the hash silently.

### 6.4 Email/password login — `POST /api/auth/login`

```python
@router.post("/login", response_model=TokenOut)
def login(response: Response, form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    access_token, refresh_token = auth_service.login(db, form.username, form.password)
    set_refresh_cookie(response, refresh_token)
    return TokenOut(access_token=access_token, expires_in=settings.access_token_expire_minutes * 60)
```
- `OAuth2PasswordRequestForm` reads **form data** (`username`, `password`) as the OAuth2 standard requires.
  We put the **email** in `username`. This is also what Swagger's **Authorize** button sends.
- `response: Response` lets us attach the refresh cookie to the outgoing response.

**Function name:** `login`
**File location:** `app/services/auth_service.py`
**Purpose:** check credentials and start a session.
**Who calls this function?** `login()` in `app/routers/auth.py`.
**What happens inside it?**
```python
    user = user_repo.get_by_email(db, email.strip().lower())

    if user is None or user.password_hash is None:
        verify_password(password, _DUMMY_HASH)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password",
                            headers={"WWW-Authenticate": "Bearer"})

    if not verify_password(password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password",
                            headers={"WWW-Authenticate": "Bearer"})

    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Account is deactivated")

    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.last_login_at = datetime.now(timezone.utc)
    refresh_token = issue_refresh_token(db, user.id)
    db.commit()
    return create_access_token(user.id), refresh_token
```
1. Normalise the email and look the user up.
2. **Unknown email or Google-only user (no password):** still run one Argon2 verification against
   `_DUMMY_HASH` (created once when the module loads) so the response takes **as long as** a real wrong
   password. Then **401** with the **same message**.
3. **Wrong password:** the same 401 message.
4. **Correct password but deactivated:** **403** "Account is deactivated" (only revealed to someone who knows the password).
5. Upgrade the hash if needed, record `last_login_at`, create a refresh-token row, **commit once**.
6. Return a new access token and the raw refresh token.
**Which other functions does it call?** `get_by_email`, `verify_password`, `needs_rehash`, `hash_password`, `issue_refresh_token`, `create_access_token`.
**Does it communicate with the database?** Yes: SELECT users; UPDATE users (`last_login_at`, maybe `password_hash`, `updated_at`); INSERT refresh_tokens; COMMIT.
**What information does it receive?** `db`, the email (as `username`) and the password.
**What does it return?** `(access_token, raw_refresh_token)`.
**What happens if it fails?** 401 for bad credentials, 403 for deactivated; nothing is saved.
**Simple real-world example:** reception checks your name and PIN. Whether the name is unknown or the PIN is wrong, the guard says the same sentence and takes the same time — so an outsider can't learn who works there.

**Generic errors — why the same message?** If the API said "email not found", anyone could test which
emails are registered (**user enumeration**). Same text + same timing hides that.

### 6.5 Access-token (JWT) generation — `create_access_token`

```python
def create_access_token(user_id: int) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "type": "access",
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_expire_minutes),
        "jti": uuid4().hex,
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
```
| Claim | Meaning |
|---|---|
| `sub` | "subject" = the user id, as a string (the JWT standard expects a string) |
| `type` | `"access"` — so no other kind of token can be used as an access token |
| `iat` | issued-at time |
| `exp` | expiry (now + 15 min); PyJWT rejects the token after this |
| `jti` | a unique id per token (not checked today; useful for a future blocklist 💡) |

A JWT is three base64url parts: `header.payload.signature`. The signature is **HMAC-SHA256** of
header+payload with `JWT_SECRET_KEY`. Anyone can **read** the payload (it isn't encrypted), but nobody
without the secret can **change** it without breaking the signature. That's why it contains **no roles or
permissions** — those are read fresh from the database on every request.

### 6.6 Access-token validation — `decode_access_token`, `oauth2_scheme`, `get_current_user`

```python
def decode_access_token(token: str) -> dict:
    payload = jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
        options={"require": ["exp", "iat", "sub", "type"]},
    )
    if payload.get("type") != "access":
        raise jwt.InvalidTokenError("Not an access token")
    return payload
```
- `algorithms=[...]` is an **allowlist**: a token claiming another algorithm (e.g. `none`) is rejected.
- `require`: a token missing any of these claims is rejected.
- PyJWT checks the signature and `exp` automatically.

In `app/dependencies/auth.py`:
```python
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")
```
Reads `Authorization: Bearer <token>`. If the header is missing, FastAPI itself returns **401**
`{"detail": "Not authenticated"}` — your code never runs. `tokenUrl` tells Swagger where its Authorize
button should log in.

**Function name:** `get_current_user`
**File location:** `app/dependencies/auth.py`
**Purpose:** turn a Bearer token into a **current, active** `User` — or stop the request with 401.
**Who calls this function?** FastAPI, as a dependency of `read_me` (`GET /api/me`) and of `get_principal` (so of every permission-protected endpoint).
**What happens inside it?**
```python
def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    try:
        payload = decode_access_token(token)
    except jwt.ExpiredSignatureError:
        raise _unauthorized("Token expired")
    except jwt.InvalidTokenError:
        raise _unauthorized("Invalid token")

    user = db.get(User, int(payload["sub"]))
    if user is None or not user.is_active:
        raise _unauthorized("Credentials no longer valid")
    return user
```
1. Verify the token (signature, expiry, claims, type).
2. Expired → 401 "Token expired"; anything else wrong (tampered, garbage) → 401 "Invalid token". (`ExpiredSignatureError` is a subclass of `InvalidTokenError`, so it must be caught **first**.)
3. Load the user **from the database** by primary key.
4. Deleted or deactivated → 401 "Credentials no longer valid".
**Which other functions does it call?** `decode_access_token`, `db.get`, `_unauthorized` (builds a 401 with `WWW-Authenticate: Bearer`).
**Does it communicate with the database?** Yes — `SELECT … FROM users WHERE id = :id` on every protected request.
**What information does it receive?** The token string (from the header) and the session.
**What does it return?** The `User` ORM object.
**What happens if it fails?** 401 — the endpoint body never runs.
**Simple real-world example:** the guard reads your badge, checks the hologram (signature) and the date (expiry), then phones HR to confirm you still work there (database check).

**Why check the database if the JWT is valid?** So that **deactivation takes effect immediately**, not after 15 minutes.

### 6.7 `GET /api/me` — who am I?

```python
@router.get("/me", response_model=MeOut)
def read_me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return user_service.build_me(db, user)
```
```python
def build_me(db: Session, user: User) -> MeOut:
    return MeOut(
        **UserOut.model_validate(user).model_dump(),
        roles=user_repo.get_role_names(db, user.id),
        permissions=user_repo.get_permission_codes(db, user.id),
    )
```
- `UserOut.model_validate(user)` reads the safe fields from the ORM object (`from_attributes=True`).
- `.model_dump()` → a dict; `**` spreads it into `MeOut(...)`, adding `roles` and `permissions` from two
  join queries.
- `GET /api/me` needs **only** a valid login (no permission code).

### 6.8 The first admin — `scripts/create_admin.py`

**Problem:** registration always gives `employee`, and only admins can assign roles — so who creates the
first admin? Answer: someone with **shell access** to the server runs:

```
python -m scripts.create_admin
```
- Asks for email and name with `input()`, the password twice with `getpass()` (not shown on screen).
- Validates with the **same** `RegisterRequest` rules.
- Refuses if the email exists or the `admin` role is missing.
- Inserts the user + `admin` role link and commits; prints `Admin created: <email> (id N)`.
- `-m` runs it as a module from the project folder, so `import app...` works and `.env` is found.
- ⚠️ The admin gets **no department** (`department_id` NULL); that's fine — admins see everyone.

---

## 7. Stage 5 — Authorization

Authentication answered "who are you?". Authorization answers "what may you do?" — in **four checks**,
always in this order:

```mermaid
flowchart TD
    A["1 · Logged in?<br/>get_current_user"] -- "yes" --> B["2 · Permission?<br/>require_any_permission"]
    B -- "yes" --> C["3 · Scope?<br/>can_see / list_visible_users"]
    C -- "yes" --> D["4 · Fields?<br/>extra=forbid + editable_fields"]
    D -- "yes" --> OK["service runs and commits"]
    A -- "no" --> X1["401"]
    B -- "no" --> X2["403"]
    C -- "no" --> X3["404, or fewer rows in a list"]
    D -- "no" --> X4["422 or 403"]
```

### 7.1 Roles and permissions (RBAC)

- A **permission** is a small, specific ability with a code, e.g. `users:read:dept`.
- A **role** is a named bundle of permissions (`manager` = `profile:update` + `users:read:dept` + `users:update:dept`).
- A **user** has one or more roles (`user_roles`).
- **The code checks permission codes, never role names.** `has_any("users:read:all")`, not `role == "admin"`.
  So you can change what a role may do by changing database rows (via a migration), without touching code.

| Permission | employee | manager | admin |
|---|:-:|:-:|:-:|
| `profile:update` | ✓ | ✓ | ✓ |
| `users:read:dept` | | ✓ | |
| `users:update:dept` | | ✓ | |
| `users:read:all` | | | ✓ |
| `users:update:all` | | | ✓ |
| `users:create` | | | ✓ |
| `roles:manage` | | | ✓ |

**The effective permissions query** (`user_repo.get_permission_codes`):
```python
    stmt = (
        select(Permission.code)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .join(UserRole, UserRole.role_id == RolePermission.role_id)
        .where(UserRole.user_id == user_id)
        .distinct()
        .order_by(Permission.code)
    )
```
Follows `permissions → role_permissions → user_roles` for one user; `.distinct()` removes duplicates when
two roles grant the same permission.

### 7.2 `Principal`, `get_principal` and `require_any_permission`

`app/core/principal.py`:
```python
@dataclass(frozen=True)
class Principal:
    """The caller: who they are (user) and what they may do (permission codes)."""

    user: User
    permissions: frozenset[str]

    def has_any(self, *codes: str) -> bool:
        return not self.permissions.isdisjoint(codes)
```
- `frozen=True`: can't be changed after creation — no code can sneak in an extra permission mid-request.
- `frozenset`: fast "is this code in the set?" checks.
- `isdisjoint(codes)` is `True` when there's **no overlap**, so `not isdisjoint` = "has at least one".
- It lives in `core/` (not `dependencies/`) because **services** use it too, and services shouldn't import FastAPI-specific code.

`app/dependencies/auth.py`:
```python
def get_principal(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Principal:
    codes = user_repo.get_permission_codes(db, user.id)
    return Principal(user=user, permissions=frozenset(codes))
```

**Function name:** `require_any_permission`
**File location:** `app/dependencies/auth.py`
**Purpose:** build a reusable **permission check** for an endpoint.
**Who calls this function?** Router modules, when declaring endpoints, e.g. `Depends(require_any_permission("users:read:all", "users:read:dept"))`; `routers/roles.py` stores one as `manage_roles`.
**What happens inside it?**
```python
def require_any_permission(*codes: str):
    """Permission check: let the request in only if the caller has at least one of these codes."""

    def checker(principal: Principal = Depends(get_principal)) -> Principal:
        if not principal.has_any(*codes):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to do this")
        return principal

    return checker
```
It's a **function that returns a function** (a *factory*). `Depends()` needs a function it can call without
extra arguments, so we "bake in" the codes and return `checker` (an inner function that remembers `codes` —
called a **closure**).
**Which other functions does it call?** `checker` depends on `get_principal` → `get_current_user` → `oauth2_scheme` + `get_db`.
**Does it communicate with the database?** Indirectly: `get_current_user` (SELECT user) and `get_principal` (permission join).
**What information does it receive?** Permission codes (when the route is defined); the `Principal` (per request).
**What does it return?** `checker`; per request, `checker` returns the `Principal` to the endpoint.
**What happens if it fails?** 401 from `get_current_user`, or 403 "You do not have permission to do this".
**Simple real-world example:** a door with a card reader programmed for "Engineering OR Admin" badges.

```mermaid
flowchart TD
    E["GET /api/users"] --> CK["checker (from require_any_permission)<br/>403 if no matching permission code"]
    CK --> GP["get_principal<br/>loads the permission codes"]
    GP --> GU["get_current_user<br/>valid token + active user, else 401"]
    GU --> OS["oauth2_scheme<br/>reads the Bearer header, else 401 Not authenticated"]
    GU --> DB["get_db<br/>one Session for the whole request"]
    GP --> DB
    CK -. "all checks passed" .-> BODY["list_users() endpoint body runs"]
```

### 7.3 Department scope — `app/services/user_service.py`

**Problem:** a manager has `users:read:dept`, so they pass the permission check — but they must only see
**their own department**. Skipping this per-record check is the most common API bug
(*Broken Object Level Authorization* / *IDOR*: changing `/api/users/2` to `/api/users/4` in the URL).

```python
def list_visible_users(db: Session, principal: Principal) -> list[User]:
    """Only the users this caller may see. Anything unexpected → nobody (fail closed)."""
    if principal.has_any("users:read:all"):
        return user_repo.list_users(db)

    dept_id = principal.user.department_id
    if principal.has_any("users:read:dept") and dept_id is not None:
        return user_repo.list_users_in_department(db, dept_id)

    return []
```
- **Fail closed:** anything unexpected returns **nobody**, never everybody.
- The department comes from the **caller's own database row**, never from the request.
- Two separate repo functions (`list_users`, `list_users_in_department(db, department_id: int)`) — there's
  no "`None` means no filter" trap that could leak everyone.

```python
def can_see(principal: Principal, target: User) -> bool:
    """The single rule for 'may this caller see this user?'"""
    if principal.has_any("users:read:all"):
        return True
    dept_id = principal.user.department_id
    return (
        principal.has_any("users:read:dept")
        and dept_id is not None
        and target.department_id == dept_id
    )


def get_visible_user(db: Session, principal: Principal, user_id: int) -> User:
    target = user_repo.get_by_id(db, user_id)
    if target is None or not can_see(principal, target):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    return target
```
- `dept_id is not None`: a manager **without** a department must not match users who also have none
  (in Python `None == None` is `True`).
- **404, not 403**, for out-of-scope users: a 403 would confirm "this id exists". The response is
  **identical** to a truly missing id, so nothing leaks.
- `get_visible_user` is reused by `update_user`, so read and edit share one rule.

### 7.4 Mass-assignment protection — `MeUpdate` and `update_me`

**Mass assignment** = the server copies every field it receives into the database row. A user could then
send `{"is_active": true, "department_id": 1}` and change things they shouldn't.

```python
class MeUpdate(BaseModel):
    """The ONLY fields a user may change on their own profile."""

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=20, pattern=r"^\+?[0-9 ()-]{7,20}$")
```
- **Allowlist:** only `full_name` and `phone` exist. Any other key → **422** "Extra inputs are not permitted".
- `= None` defaults make both optional (PATCH = partial update).
- The `name_not_blank` validator rejects `null` and all-space names; `phone: null` is allowed (clears it).

```python
def update_me(db: Session, user: User, data: MeUpdate) -> MeOut:
    changes = data.model_dump(exclude_unset=True)  # only the fields the client actually sent
    if "full_name" in changes:
        user.full_name = changes["full_name"]
    if "phone" in changes:
        user.phone = changes["phone"]
    db.commit()
    return build_me(db, user)
```
- `exclude_unset=True` distinguishes "not sent" (leave alone) from "sent as null" (clear).
- Each field is assigned **explicitly** — a second layer of protection.
- Route: `PATCH /api/me` requires `profile:update`; the user edited is always `principal.user` (from the
  token) — there's no id in the URL, so editing someone else is impossible.

⚠️ The frontend has **no form** for editing your own profile — use Swagger/curl for `PATCH /api/me`.

### 7.5 Field-level permissions — `editable_fields` and `update_user`

```python
ADMIN_FIELDS = frozenset({"full_name", "phone", "job_title", "department_id", "is_active"})
MANAGER_FIELDS = frozenset({"phone", "job_title"})


def editable_fields(principal: Principal, target: User) -> frozenset[str]:
    if principal.has_any("users:update:all"):
        return ADMIN_FIELDS
    dept_id = principal.user.department_id
    if principal.has_any("users:update:dept") and dept_id is not None and target.department_id == dept_id:
        return MANAGER_FIELDS
    return frozenset()
```
The rules are **data** (two sets). Changing what managers may edit = changing one line.

The schema for this endpoint, `UserUpdate(MeUpdate)`, inherits `full_name`, `phone`, `extra="forbid"` and
adds `job_title`, `department_id` (`ge=1`) and `is_active` (must not be `null`). Fields like `email`,
`password` or `roles` are not in the schema at all → **422**.

**Function name:** `update_user`
**File location:** `app/services/user_service.py`
**Purpose:** let managers/admins edit *other* users, enforcing scope, self-edit and field rules.
**Who calls this function?** `update_user()` route in `app/routers/users.py` (`PATCH /api/users/{user_id}`), after `require_any_permission("users:update:all", "users:update:dept")`.
**What happens inside it?**
```python
    target = get_visible_user(db, principal, user_id)  # 404 if they can't see this user
    if target.id == principal.user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Use PATCH /api/me to edit your own profile")

    changes = data.model_dump(exclude_unset=True)
    allowed = editable_fields(principal, target)
    if not allowed:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot edit this user")
    forbidden = sorted(changes.keys() - allowed)
    if forbidden:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"You may not change: {', '.join(forbidden)}")

    new_dept = changes.get("department_id")
    if new_dept is not None and department_repo.get_by_id(db, new_dept) is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Department does not exist")

    for field, value in changes.items():  # safe: every key passed both allowlists above
        setattr(target, field, value)
    db.commit()
    return target
```
1. **Scope** — reuse `get_visible_user` (404).
2. **Self-edit guard** — 403 (also stops an admin deactivating themselves).
3. **Field check** — `changes.keys() - allowed` is set subtraction = "fields sent that you may not touch" → 403 naming them.
4. **Data check** — the department must exist (otherwise the foreign key would cause a 500) → 400.
5. Apply with `setattr` (safe only because of the two allowlists), commit.
**Which other functions does it call?** `get_visible_user` → `user_repo.get_by_id`, `can_see`; `editable_fields`; `department_repo.get_by_id`.
**Does it communicate with the database?** Yes: SELECT target, maybe SELECT department, UPDATE users, COMMIT.
**What information does it receive?** `db`, `principal`, `user_id` (from the URL), validated `UserUpdate`.
**What does it return?** The updated `User` → `UserOut` JSON (200).
**What happens if it fails?** 404/403/400/422 as above; nothing is saved.
**Simple real-world example:** a team lead may update a teammate's desk phone and title, but only HR may move them to another department or close their account.

### 7.6 Role management — `app/services/role_service.py`, `app/routers/roles.py`

| Endpoint | Permission | Service function |
|---|---|---|
| `GET /api/roles` | `roles:manage` | `list_roles(db)` — groups the flat rows from `role_repo.list_role_permissions` (one outer-join query) into `RoleOut` objects |
| `PUT /api/users/{user_id}/roles` | `roles:manage` | `set_user_roles(db, principal, user_id, data)` |

```python
def set_user_roles(db: Session, principal: Principal, user_id: int, data: UserRolesUpdate) -> UserRolesOut:
    target = user_repo.get_by_id(db, user_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if target.id == principal.user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot change your own roles")

    names = sorted(set(data.roles))  # remove duplicates like ["employee", "employee"]
    roles = resolve_roles(db, names)

    user_repo.set_user_roles(db, target.id, [role.id for role in roles])
    db.commit()
    return UserRolesOut(user_id=target.id, roles=names)
```
- **PUT** = replace the whole set of roles (sending the same body twice gives the same result).
- `resolve_roles` turns names into `Role` rows, or **400** `Unknown role(s): …`.
- `user_repo.set_user_roles` runs `DELETE FROM user_roles WHERE user_id = …` and then inserts the new links —
  in **one transaction**, so the user never ends up with no roles if something fails.
- In `routers/roles.py`, `GET /api/roles` uses `dependencies=[Depends(manage_roles)]` because it needs the
  check but not the `Principal`.
- ⚠️ **Not implemented:** changing which permissions a role has (that's done in migrations, by design),
  and a "last admin" guard (see §7.8).

### 7.7 Privilege-escalation prevention — `create_user`

**Function name:** `create_user`
**File location:** `app/services/user_service.py`
**Purpose:** let a `users:create` holder create accounts — without becoming a way to create admins.
**Who calls this function?** `create_user()` route in `routers/users.py` (`POST /api/users`, needs `users:create`).
**What happens inside it?**
```python
    names = sorted(set(data.roles))
    if names != [DEFAULT_ROLE] and not principal.has_any("roles:manage"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Assigning roles requires roles:manage")
    if user_repo.get_by_email(db, data.email):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
    roles = role_service.resolve_roles(db, names)
    if data.department_id is not None and department_repo.get_by_id(db, data.department_id) is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Department does not exist")
```
1. **Escalation check first** (before any database write): any role other than `employee` requires `roles:manage`.
2. Duplicate email → 409; unknown role → 400; unknown department → 400.
3. Build the `User` with a hashed password; `add_user` (INSERT + flush for the id) + `set_user_roles`; one `commit`.
4. `IntegrityError` (race on the same email) → rollback + 409; `db.refresh(user)` for database defaults.
**Does it communicate with the database?** Yes: SELECT users/roles/departments, INSERT users, DELETE+INSERT user_roles, COMMIT.
**What does it return?** The new `User` → `UserOut` (201).
**What happens if it fails?** 403/409/400/422; nothing saved.
**Simple real-world example:** an HR clerk may issue visitor badges, but issuing a master key needs a security manager's signature.

⚠️ With today's seed data only `admin` has `users:create`, and admins also have `roles:manage` — so this
guard matters when a future role (e.g. "HR") gets `users:create` alone. The test
`test_users_create_cannot_be_used_to_make_an_admin` proves it with a temporary role.

### 7.8 Self-edit restrictions and account deactivation

| Guard | Where | Result |
|---|---|---|
| Can't edit yourself through `PATCH /api/users/{id}` | `update_user` | 403 "Use PATCH /api/me to edit your own profile" |
| Can't change your own roles | `set_user_roles` | 403 "You cannot change your own roles" |
| No Edit button on your own row | `app.js` `loadUsers` (`u.id !== me.id`) | UI convenience only |

**Deactivation** (✅): an admin sends `PATCH /api/users/{id}` with `{"is_active": false}` (the Edit dialog's
*Active* checkbox). Effects:
- Next API call with their access token → `get_current_user` → **401** "Credentials no longer valid".
- Next `/refresh` → `auth_service.refresh` revokes that refresh row → **401**.
- Password login → **403** "Account is deactivated"; Google sign-in → `/?error=deactivated`.

⚠️ **There is no DELETE endpoint.** Users are never deleted by the app; "removing" someone = deactivating.
⚠️ **No "last admin" guard:** an admin can deactivate or demote **another** admin. Because nobody can
change themselves, at least the acting admin remains — but two admins acting on each other at the same
moment could leave none. Recovery: run `python -m scripts.create_admin`. 💡 A last-admin check is a
recommended improvement.

---

## 8. Stage 6 — Sessions: refresh tokens, rotation, logout

### 8.1 Why two tokens?

| | Access token | Refresh token |
|---|---|---|
| What it is | JWT (readable, signed) | 256 random bits (meaningless by itself) |
| Lifetime | 15 minutes | 7 days, renewed on every use ("sliding") |
| Kept in the browser | A JavaScript variable (memory) | An **HttpOnly cookie** (JavaScript can't read it) |
| Kept on the server | Nowhere | Only its **SHA-256 hash**, in `refresh_tokens` |
| Sent with | Every API call (`Authorization: Bearer …`) | Only `/api/auth/refresh` and `/api/auth/logout` (cookie `Path=/api/auth`) |

A short access token limits damage if it's stolen; the refresh token avoids typing the password every 15
minutes, and because it's stored server-side it can be **revoked**.

### 8.2 Creating a refresh token

`app/core/security.py`:
```python
def hash_refresh_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def new_refresh_token() -> tuple[str, str]:
    """Returns (raw token for the cookie, SHA-256 hash for the database)."""
    raw = secrets.token_urlsafe(32)
    return raw, hash_refresh_token(raw)
```
- `secrets.token_urlsafe(32)`: 32 bytes from the operating system's **cryptographically secure** random
  generator (never `random`), encoded as ~43 URL-safe characters.
- SHA-256 → 64 hex characters, matching `token_hash CHAR(64)`.
- **Why a fast hash here but slow Argon2 for passwords?** Passwords are guessable; a 256-bit random token is
  not, so a fast hash is enough — and we must **look the token up by its hash**, which Argon2's random salt
  would make impossible.

`app/services/auth_service.py`:
```python
def issue_refresh_token(db: Session, user_id: int) -> str:
    raw, token_hash = new_refresh_token()
    expires_at = datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_expire_days)
    token_repo.add(db, user_id, token_hash, expires_at)
    return raw
```
Adds a `RefreshToken` row to the session (it's saved by the caller's `commit`). Used by `login`, `refresh`
and `oauth_service.sign_in_with_google`.

`app/core/cookies.py`:
```python
REFRESH_COOKIE = "refresh_token"
REFRESH_COOKIE_PATH = "/api/auth"


def set_refresh_cookie(response: Response, raw: str) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE, value=raw,
        max_age=settings.refresh_token_expire_days * 24 * 60 * 60,
        httponly=True, secure=settings.refresh_cookie_secure,
        samesite="strict", path=REFRESH_COOKIE_PATH,
    )
```
| Flag | Blocks |
|---|---|
| `httponly=True` | JavaScript (and therefore XSS) can't read the cookie |
| `secure=…` | Only sent over HTTPS (set `false` only for local http) |
| `samesite="strict"` | Not sent on requests started by other sites (CSRF) |
| `path="/api/auth"` | Not attached to ordinary API calls |
| `max_age` | The browser deletes it after 7 days |

The helper lives in `core/` because both `routers/auth.py` (password login, refresh) and `routers/google.py`
(Google callback) set the same cookie.

### 8.3 Rotation and reuse detection — `POST /api/auth/refresh`

```python
@router.post("/refresh", response_model=TokenOut, dependencies=[Depends(check_origin)])
def refresh(
    response: Response,
    raw: str | None = Cookie(default=None, alias=REFRESH_COOKIE),
    db: Session = Depends(get_db),
):
    access_token, new_refresh = auth_service.refresh(db, raw)
    set_refresh_cookie(response, new_refresh)
    return TokenOut(access_token=access_token, expires_in=settings.access_token_expire_minutes * 60)
```
- `Cookie(alias=REFRESH_COOKIE)` reads the `refresh_token` cookie (or `None`).
- No `Authorization` header is needed — it must work **after** the access token expired.

**Function name:** `refresh`
**File location:** `app/services/auth_service.py`
**Purpose:** swap a valid refresh token for a new access token **and** a new refresh token; detect stolen tokens.
**Who calls this function?** `refresh()` route in `app/routers/auth.py`.
**What happens inside it?**
```python
    if not raw:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "No refresh token")
    now = datetime.now(timezone.utc)
    row = token_repo.get_by_hash_for_update(db, hash_refresh_token(raw))
    if row is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")

    if row.revoked_at is not None:  # an already-used token came back: assume it was stolen
        token_repo.revoke_all_for_user(db, row.user_id, now)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Refresh token reuse detected; please log in again")
    if row.expires_at <= now:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Refresh token expired")

    user = user_repo.get_by_id(db, row.user_id)
    if user is None or not user.is_active:
        row.revoked_at = now
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Credentials no longer valid")

    row.revoked_at = now  # single use: this token is now spent
    new_raw = issue_refresh_token(db, user.id)
    db.commit()
    return create_access_token(user.id), new_raw
```
1. No cookie → 401 "No refresh token".
2. Hash the incoming token and look up **the hash** with `SELECT … FOR UPDATE` (locks the row until commit/rollback).
3. Unknown hash → 401 "Invalid refresh token".
4. **Already revoked** → this token was used before (or logged out) and has come back: assume theft →
   `revoke_all_for_user` (one UPDATE for every active session of that user) → **commit first**, then 401.
   If it raised first, the session would roll back and the revocations would be lost.
5. Expired → 401 (the row is left as is).
6. User deleted/deactivated → revoke this row, commit, 401.
7. **Rotation:** mark this row revoked, insert a new row, commit both together, return a new access token
   and the new raw refresh token.
**Which other functions does it call?** `hash_refresh_token`, `token_repo.get_by_hash_for_update`, `token_repo.revoke_all_for_user`, `user_repo.get_by_id`, `issue_refresh_token`, `create_access_token`.
**Does it communicate with the database?** Yes: SELECT … FOR UPDATE refresh_tokens, SELECT users, UPDATE refresh_tokens, INSERT refresh_tokens, COMMIT.
**What information does it receive?** `db` and the raw cookie value.
**What does it return?** `(access_token, new_raw_refresh_token)`.
**What happens if it fails?** 401 with a specific message; the frontend treats any failure as "logged out".
**Simple real-world example:** a cloakroom ticket that's swapped for a new one every time you use it. If an old, already-used ticket shows up, the cloakroom assumes it was copied and cancels **all** your tickets.

**Why the row lock (`with_for_update`)?** Two requests with the same token at the same instant could both
see "not revoked" and both get new tokens. With the lock, the second waits, then sees "revoked" → reuse
detection. (The frontend also prevents this from happening by accident — §9.2.)

### 8.4 Logout and the Origin check

```python
@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(check_origin)])
def logout(
    response: Response,
    raw: str | None = Cookie(default=None, alias=REFRESH_COOKIE),
    db: Session = Depends(get_db),
):
    auth_service.logout(db, raw)
    clear_refresh_cookie(response)
```
```python
def logout(db: Session, raw: str | None) -> None:
    if not raw:
        return
    row = token_repo.get_by_hash_for_update(db, hash_refresh_token(raw))
    if row is not None and row.revoked_at is None:
        row.revoked_at = datetime.now(timezone.utc)
        db.commit()
```
- **Always 204**, even with no cookie or an already-revoked token (logging out twice is harmless).
- The row is **marked revoked, not deleted** — so if that token is ever replayed, `refresh` recognises it
  and triggers reuse detection.
- `clear_refresh_cookie` sends the same cookie with an expiry in the past; the **path must match** for the
  browser to delete it.
- ⚠️ Logout does **not** invalidate the current **access token**; it stays valid until its `exp`
  (≤15 min). The frontend discards it from memory. 💡 A `jti` blocklist would be needed for instant cut-off.

`app/dependencies/origin.py`:
```python
def check_origin(origin: str | None = Header(default=None)) -> None:
    """Second CSRF lock for cookie endpoints: reject browser requests from other sites."""
    if origin is not None and origin not in settings.allowed_origins:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Origin not allowed")
```
Browsers add an `Origin` header to POST requests. If it isn't one of `settings.allowed_origins` → 403.
No `Origin` (curl, scripts) is allowed — CSRF only happens inside a victim's browser.

⚠️ **Not implemented:** revoking the *previous* refresh token when the same browser logs in again (the old
row stays active until it expires), and cleaning up old `refresh_tokens` rows. Both are 💡 recommended.

**Verify:** `tests/test_sessions.py` (rotation, reuse, logout, Origin, deactivation) and the manual checks in
TESTING_GUIDE.md.

---

## 9. Stage 7 — Frontend

### 9.1 Structure

| File | Role |
|---|---|
| `frontend/index.html` | Login page: email/password form, "Sign in with Google" link, error box. Loads `/js/auth.js` |
| `frontend/app.html` | App page: top bar (name, roles, Log out), profile card, People table (hidden by default), Edit `<dialog>`. Loads `/js/app.js` |
| `frontend/css/style.css` | Shared styles (cards, top bar, table, dialog, divider, Google button) |
| `frontend/js/api.js` | **The only place that talks to the API with tokens**: memory token, Bearer header, silent refresh, Web Locks, logout |
| `frontend/js/auth.js` | Logic for `index.html` |
| `frontend/js/app.js` | Logic for `app.html` |

- Scripts are loaded with `<script type="module">` — they can `import`/`export`, run after the HTML is parsed,
  and there are **no inline scripts** (ready for a strict Content-Security-Policy 💡).
- `style.css` contains `[hidden] { display: none !important; }`. Without it, rules like
  `.page { display: grid }` override the `hidden` attribute and the page would flash before loading.

⚠️ **What the frontend does NOT have:** a registration page, a form to edit your own profile, a form to
create users, or a role-assignment screen. Those features exist in the **API** and are used through
Swagger (`/docs`) or curl.

### 9.2 `frontend/js/api.js` — token management

```js
let accessToken = null; // memory only: gone on reload, never in localStorage
let refreshing = null;  // the one refresh in progress, shared by all callers
```
The access token lives only in a module variable — any page reload wipes it. That's deliberate: it can't be
stolen from `localStorage`, and a reload simply refreshes.

**Function name:** `refreshAccessToken`
**File location:** `frontend/js/api.js`
**Purpose:** get a new access token using the HttpOnly refresh cookie — once at a time, across tabs.
**Who calls this function?** `app.js` `main()` on every page load; `auth.js` on load (to skip the login page); `api()` after a 401.
**What happens inside it?**
```js
export function refreshAccessToken() {
  if (!refreshing) {
    // Tabs of this site take turns, so two tabs never send the same cookie.
    refreshing = navigator.locks.request("auth-poc-refresh", () => fetch("/api/auth/refresh", { method: "POST" }))
      .then(async (res) => {
        accessToken = res.ok ? (await res.json()).access_token : null;
        return res.ok;
      })
      .catch(() => false) // server unreachable: treat as "not refreshed"
      .finally(() => { refreshing = null; });
  }
  return refreshing;
}
```
1. If a refresh is already running **in this tab**, return the same Promise (callers share it).
2. `navigator.locks.request("auth-poc-refresh", …)` — the **Web Locks API** — makes all tabs of this site
   **take turns**. When tab B gets its turn, tab A's response has already stored the **new** cookie, so B
   sends a valid one instead of a just-revoked one.
3. `fetch` POSTs to `/api/auth/refresh`; the browser attaches the cookie automatically.
4. Success → store the new access token; failure → clear it. Network error → `false`.
5. `.finally` clears `refreshing` so the next refresh can start.
**Does it communicate with the database?** Indirectly, through the server (`refresh_tokens`, `users`).
**What does it return?** A Promise of `true` (refreshed) or `false`.
**What happens if it fails?** Returns `false`; callers send the user to the login page.
**Simple real-world example:** several people in one family share one car-park permit; they agree to renew it one at a time so the office doesn't think it's been forged.

⚠️ `navigator.locks` works only in a **secure context** — `https://…`, or `http://localhost` / `http://127.0.0.1`.

**Function name:** `api`
**File location:** `frontend/js/api.js`
**Purpose:** send an API request with the Bearer token, and recover once from an expired token.
**Who calls this function?** `app.js` (`/api/me`, `/api/users`, `PATCH /api/users/{id}`).
**What happens inside it?**
```js
export async function api(path, options = {}) {
  const send = () => fetch(path, {
    ...options,
    headers: { ...options.headers, ...(accessToken && { Authorization: `Bearer ${accessToken}` }) },
  });
  let res = await send();
  if (res.status === 401 && (await refreshAccessToken())) {
    res = await send(); // retry ONCE with the new token
  }
  return res;
}
```
`...options` (spread) copies the caller's method/body; the header is added only when a token exists. On a 401
it refreshes and retries **once** (no infinite loops).
**What does it return?** The `Response` object.

```js
export async function logout() {
  accessToken = null; // forget it first, even if the request below fails
  await fetch("/api/auth/logout", { method: "POST" }).catch(() => {});
}
```
`setAccessToken(token)` is also exported; the pages don't use it — it's handy for experiments in the DevTools console.

### 9.3 `frontend/js/auth.js` — the login page

1. **Show a Google error, safely:**
   ```js
   const ERRORS = {
     google_failed: "Google sign-in didn't complete. Please try again.",
     google_unavailable: "Google sign-in isn't set up on this server.",
     unverified_email: "Your Google email address isn't verified, so we can't sign you in with it.",
     deactivated: "This account is deactivated.",
   };

   const code = new URLSearchParams(location.search).get("error");
   if (code) {
     errorBox.textContent = Object.hasOwn(ERRORS, code) ? ERRORS[code] : "Sign-in failed. Please try again.";
     errorBox.hidden = false;
     history.replaceState(null, "", "/"); // clean the URL so a reload doesn't repeat the error
   }
   ```
   Only **our own** fixed messages are shown — never text from the URL (that would allow fake messages /
   content injection). `Object.hasOwn` ignores built-in names like `constructor`.
2. **Skip the page if already logged in:** `if (await refreshAccessToken()) location.replace("/app.html");`
   (JS can't read the HttpOnly cookie, so the only way to ask "is there a session?" is to try a refresh. A
   401 in the Network tab here is normal.)
3. **Submit the form:**
   ```js
   const res = await fetch("/api/auth/login", {
     method: "POST",
     body: new URLSearchParams({ username: form.email.value, password: form.password.value }),
   });
   if (res.ok) return location.replace("/app.html"); // cookie is set; app.html gets its own token
   errorBox.textContent = res.status === 403 ? "This account is deactivated." : "Invalid email or password.";
   ```
   - `URLSearchParams` produces **form data** (`application/x-www-form-urlencoded`) in the **body** — what
     OAuth2's password form expects. Passwords never go in a URL.
   - `event.preventDefault()` stops the browser's normal page-reloading submit.
   - ⚠️ The access token in the login response is **not used** by `auth.js`: the page navigates to
     `app.html`, which starts with its own refresh. So each password login causes one immediate rotation.

### 9.4 `frontend/js/app.js` — the app page

| Function | What it does |
|---|---|
| `main()` | `refreshAccessToken()` → if false `toLogin()`; `api("/api/me")`; shows name + roles; `renderProfile(me)`; if the user has `users:read:all`/`users:read:dept`, `loadUsers(me)`; finally un-hides the page |
| `renderProfile(me)` | Builds `<dt>/<dd>` pairs (email, phone, job title, department id, permissions) |
| `el(tag, text)` | Creates an element and sets **`textContent`** — the only way data reaches the screen |
| `loadUsers(me)` | `api("/api/users")`; 401 → login; other errors → leave hidden; fills the table; adds an **Edit** button on every row except your own (only if you have edit permissions) |
| `row(...cells)` | Builds a `<tr>` from text cells via `el` |
| `editableFields(me)` | Copy of the server's field rules (`ADMIN_FIELDS`/`MANAGER_FIELDS`) — used **only to decide which inputs to show** |
| `openEditor(user, fields, me)` | Shows only allowed inputs (`data-field` labels), pre-fills values, opens the `<dialog>` with `showModal()` |
| `button(text, onClick)` | Creates a small button |
| submit handler on `#edit-form` | `collectChanges` → if nothing changed, close; else `api(PATCH /api/users/{id}, JSON)`; 401 → login; error → `showEditError`; success → close and **reload the table from the server** |
| `collectChanges(form, user, fields)` | Builds `{field: newValue}` only for allowed fields whose value **changed** (empty box → `null`) |
| `showEditError(data)` | 422 → joins each error's `msg`; other errors → `detail` string |
| logout click handler | `logout()` then `toLogin()` |

**Hiding is not security:** the table, Edit button and dialog fields are hidden for convenience. The server
enforces every rule; you can prove it from the Console (TESTING_GUIDE.md, checks 9–11).

### 9.5 XSS-safe rendering

**XSS (Cross-Site Scripting)** = attacker-controlled text gets run as code in your page. Here, a script running
in the page could read the access token from memory and call the API as you.

What the code does:
- Every value from the server is written with `textContent` (via `el()`), **never** `innerHTML`.
- Error messages come from a fixed list (`ERRORS`) or from the server's `detail`, always via `textContent`.
- No inline scripts or `onclick="…"` attributes.
- The refresh token is HttpOnly, so even a successful XSS couldn't steal the long-lived session.

---

## 10. Stage 8 — Sign in with Google

### 10.1 Concepts

| Term | Meaning here |
|---|---|
| **OAuth 2.0** | A standard for getting **permission** from a provider (Google) |
| **OpenID Connect (OIDC)** | A layer on OAuth 2.0 that adds an **ID token**: a JWT **signed by Google** saying "this is user `sub`, email X, verified" — used for **login** |
| **Client ID / Client Secret** | Our app's public name and private password at Google (`.env`) |
| **Scope** | What we ask for: `openid email profile` |
| **Redirect URI** | Where Google sends the browser back: `http://127.0.0.1:8000/api/auth/oauth/google/callback` (must match the Google console exactly) |
| **state** | Random value we check comes back unchanged (stops CSRF on the callback) |
| **nonce** | Random value Google puts **inside** the ID token; we check it (stops replayed tokens) |
| **PKCE** (S256) | We keep a secret *verifier* and send Google only its SHA-256 *challenge*; the code can only be redeemed with the verifier (a stolen code is useless) |
| **`sub`** | Google's permanent, unique id for the person — we match on it, not on email |

Google Cloud setup (done once, details in TESTING_GUIDE.md): project → Google Auth Platform → *Get started*
(External) → *Clients* → Web application → redirect URI → copy ID and secret into `.env`. The Google account
needs **2-Step Verification**.

### 10.2 `app/core/oauth.py`

```python
GOOGLE_DISCOVERY_URL = "https://accounts.google.com/.well-known/openid-configuration"

oauth = OAuth()
oauth.register(
    name="google",
    server_metadata_url=GOOGLE_DISCOVERY_URL,
    client_id=settings.google_client_id,
    client_secret=settings.google_client_secret,
    client_kwargs={"scope": "openid email profile", "code_challenge_method": "S256"},
)


def google_enabled() -> bool:
    return bool(settings.google_client_id and settings.google_client_secret)
```
- The **discovery document** lists Google's authorize URL, token URL and signing keys (JWKS); Authlib downloads
  it on first use, so no Google URLs are hard-coded.
- `code_challenge_method: "S256"` turns on PKCE automatically.
- `google_enabled()` lets the app run without Google credentials.

### 10.3 The `oauth_session` cookie (`SessionMiddleware` in `main.py`)
Holds `state`, `nonce`, the PKCE verifier and the redirect URI between the two Google endpoints. It's
**signed** (tamper-proof, via `SESSION_SECRET_KEY` + itsdangerous) but **not encrypted**; HttpOnly; expires
after 10 minutes; `Path=/api/auth/oauth`; **`SameSite=Lax`** — because the callback is a page load coming
**from Google** (another site), and a `Strict` cookie wouldn't be sent, so the state check would always fail.
After a successful callback Authlib removes the state, and the middleware deletes the cookie.

### 10.4 `GET /api/auth/oauth/google/login` — `google_login` (`routers/google.py`)

```python
@router.get("/login")
async def google_login(request: Request):
    if not google_enabled():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Google sign-in is not configured")
    return await oauth.google.authorize_redirect(
        request, settings.google_redirect_uri, prompt="select_account"
    )
```
- `async def` because Authlib's Starlette client is async (it may download the discovery document).
- The redirect URI comes from **settings**, never from the request's `Host` header (which a client can fake).
- Returns **302** to `https://accounts.google.com/o/oauth2/v2/auth?response_type=code&client_id=…&redirect_uri=…&scope=openid+email+profile&state=…&nonce=…&code_challenge=…&code_challenge_method=S256&prompt=select_account`.

### 10.5 `GET /api/auth/oauth/google/callback` — `google_callback`

**Function name:** `google_callback`
**File location:** `app/routers/google.py`
**Purpose:** finish Google sign-in and start **our** session.
**Who calls this function?** The browser, redirected by Google to `/callback?code=…&state=…`.
**What happens inside it?**
```python
    if not google_enabled():
        return _back_to_login("google_unavailable")
    try:
        token = await oauth.google.authorize_access_token(request)
        claims = dict(token["userinfo"])
    except Exception:  # cancelled at Google, bad state, bad token, network...: all mean "no login"
        logger.exception("Google sign-in failed")
        return _back_to_login("google_failed")

    try:
        refresh_token = await run_in_threadpool(oauth_service.sign_in_with_google, db, claims)
    except oauth_service.GoogleSignInError as exc:
        return _back_to_login(exc.code)

    response = RedirectResponse("/app.html", status_code=status.HTTP_303_SEE_OTHER)
    set_refresh_cookie(response, refresh_token)
    return response
```
1. `authorize_access_token` (Authlib): reads the saved state from `oauth_session`, compares it with `state`
   in the URL, POSTs `code` + PKCE verifier + client secret to Google's token endpoint (server to server),
   then **validates the ID token**: Google's signature (JWKS), issuer, audience = our client ID, expiry, and
   the `nonce`. The verified claims are in `token["userinfo"]`.
2. Any failure (user pressed Cancel, state mismatch, invalid token, network error) → log it, **303** to
   `/?error=google_failed`.
3. `run_in_threadpool`: this endpoint is async, but our database code is blocking; running it in a worker
   thread keeps the server responsive.
4. A refused sign-in (`GoogleSignInError`) → `/?error=<code>` (`unverified_email` or `deactivated`).
5. Success → **303** to `/app.html` with **our** refresh cookie. From here on, the session is identical to a
   password login.
**Does it communicate with the database?** Through `sign_in_with_google`.
**What does it return?** A `RedirectResponse`.
**What happens if it fails?** A redirect to the login page with a fixed error code; details only in the server log.
**Simple real-world example:** you show a passport; the guard checks the hologram with the issuing country, then gives you **our own** building badge.

`_back_to_login(error)` returns `RedirectResponse(f"/?error={error}", status_code=303)`.

### 10.6 `app/services/oauth_service.py` — find, link or create

**Function name:** `sign_in_with_google` (with helper `_find_link_or_create`)
**File location:** `app/services/oauth_service.py`
**Purpose:** map verified Google claims to one of **our** users and issue a refresh token.
**Who calls this function?** `google_callback` (via `run_in_threadpool`).
**What happens inside it?**
```python
def _find_link_or_create(db: Session, claims: dict) -> User:
    subject = claims["sub"]
    identity = identity_repo.get(db, PROVIDER, subject)
    if identity is not None:                          # 1. seen this Google account before
        return user_repo.get_by_id(db, identity.user_id)

    if claims.get("email_verified") is not True:      # never link or create on an unverified email
        raise GoogleSignInError("unverified_email")
    email = claims["email"].lower()

    user = user_repo.get_by_email(db, email)          # 2. existing account → link it
    if user is None:                                  # 3. brand-new person → create an employee
        name = (claims.get("name") or email.split("@")[0])[:120]
        user = user_repo.add_user(db, User(email=email, full_name=name, password_hash=None))
        role = role_repo.get_by_name(db, DEFAULT_ROLE)
        user_repo.add_user_role(db, user.id, role.id)
    identity_repo.add(db, user.id, PROVIDER, subject, email)
    return user
```
| Situation | Action |
|---|---|
| `(google, sub)` already in `user_identities` | Use that user |
| New Google account, **verified** email matches an existing user | **Link**: add a `user_identities` row to the existing user (roles/department unchanged) |
| New Google account, verified email, no user | **Create** an `employee` with `password_hash = NULL`, plus the identity row |
| Email not verified | Refuse (`unverified_email`) — linking would allow account takeover |

Then `sign_in_with_google` checks `is_active` (else `GoogleSignInError("deactivated")`, raised **before**
commit so a new link isn't saved), sets `last_login_at`, calls `issue_refresh_token`, commits once and returns
the raw refresh token.
**Does it communicate with the database?** Yes: SELECT user_identities, SELECT users, maybe INSERT users (+flush), INSERT user_roles, INSERT user_identities, UPDATE users.last_login_at, INSERT refresh_tokens, COMMIT.
**Simple real-world example:** the first time you show your passport, reception either finds your existing staff file (same verified email) and staples the passport number to it, or opens a new visitor file.

⚠️ **Limitations:** the stored identity email isn't updated if your Google email changes (matching uses `sub`,
so sign-in still works); Google's `hd` (hosted domain) claim isn't checked 💡; an `IntegrityError` from two
simultaneous first-time sign-ins isn't specially handled (would be a 500).

### 10.7 Frontend part
`index.html` has `<a class="google-btn" href="/api/auth/oauth/google/login">Sign in with Google</a>` — a
**normal link**, not `fetch`: Google's page must load as the whole window (and browsers' CORS rules would
block `fetch` from following a cross-site redirect). Errors come back as `/?error=<code>` and `auth.js` maps
them to fixed messages.

---

## 11. Stage 9 — Automated tests and documentation

### 11.1 Configuration — `pytest.ini`
```ini
[pytest]
testpaths = tests
pythonpath = .
addopts = -q
```
`testpaths`: look in `tests/`; `pythonpath = .`: lets tests `import app…`; `-q`: quiet output.

### 11.2 Test database setup — `tests/conftest.py`
```python
test_url = os.environ.get("TEST_DATABASE_URL") or dotenv_values(".env").get("TEST_DATABASE_URL")
if not test_url or "db_auth_test" not in test_url:
    raise RuntimeError("Set TEST_DATABASE_URL in .env to a separate database named db_auth_test")
os.environ["DATABASE_URL"] = test_url          # environment variables beat .env in pydantic-settings
os.environ["REFRESH_COOKIE_SECURE"] = "false"  # the test client talks plain http
```
- Tests use a **separate database** `db_auth_test`, because they empty the `users` table before every test.
- **Safety check:** if the name doesn't contain `db_auth_test`, the tests refuse to run.
- **Order matters:** the environment variable is set **before** any `from app…` import, so `settings` (created
  on first import) points at the test database.

| Fixture | Scope | What it does |
|---|---|---|
| `migrated_db` | whole run, automatic | `command.upgrade(Config("alembic.ini"), "head")` — builds tables + seed data in the test DB |
| `clean_users` | every test, automatic | `TRUNCATE users RESTART IDENTITY CASCADE` — also empties `user_roles`, `refresh_tokens`, `user_identities`; departments/roles/permissions stay |
| `client` | per test | `TestClient(app, base_url="http://127.0.0.1:8000")` — calls the app in memory, with a cookie jar like a browser |
| `db` | per test | A `SessionLocal()` session for arranging data |
| `make_user` | per test | Factory: `make_user(email, role="employee", dept=None, active=True)` → inserts a user (password `Correct-Horse-42!`) with a role and department, returns the id |
| `login` | per test | Factory: `login(email)` → real `POST /api/auth/login`; returns `{"Authorization": "Bearer …"}`; the refresh cookie lands in `client.cookies` |

### 11.3 The 18 tests

| File | Test | Proves |
|---|---|---|
| `test_smoke.py` | `test_health` | App + DB reachable |
| | `test_register_then_login_sets_refresh_cookie` | Register → 201 without `password_hash`; login → bearer token + refresh cookie |
| `test_sessions.py` | `test_wrong_password_and_unknown_email_look_the_same` | Identical 401 body (no user enumeration) |
| | `test_me_requires_a_valid_token` | No token / garbage token → 401; valid → 200 with `["employee"]` |
| | `test_refresh_rotates_and_reuse_revokes_everything` | Rotation changes the cookie; replaying the old token → 401 "reuse"; the real session is then revoked too |
| | `test_logout_revokes_token_and_clears_cookie` | 204, cookie gone, old token can't refresh |
| | `test_refresh_rejects_foreign_origin` | `Origin: https://evil.example` → 403 |
| | `test_deactivated_user_cannot_refresh` | Deactivated user's refresh → 401 |
| `test_authorization.py` | `test_employee_cannot_list_users_or_roles` | Permission check → 403 |
| | `test_manager_sees_only_own_department` | Scope on the list |
| | `test_out_of_scope_user_looks_exactly_like_a_missing_user` | Same 404 body for other-department and non-existent ids |
| | `test_admin_sees_everyone` | `users:read:all` → 4 users |
| | `test_manager_field_rules` | `job_title` 200; `is_active` 403 naming the field |
| | `test_nobody_edits_themselves_through_the_users_endpoint` | Self-edit → 403 |
| | `test_profile_update_blocks_mass_assignment` | `/api/me` rejects `is_active`, `department_id` (422); allows `phone` |
| | `test_role_change_applies_to_an_existing_token` | New role's permissions apply to an **old** token immediately |
| | `test_admin_cannot_change_own_roles_or_assign_unknown_ones` | 403 own roles; 400 unknown role |
| | `test_users_create_cannot_be_used_to_make_an_admin` | Temporary `hr_test` role with only `users:create` → creating an admin 403, an employee 201 |

`test_sessions.py` also defines a helper `refresh_with(raw)` that uses a **second** `TestClient` (empty
cookie jar, like another computer) to replay a stolen token.

⚠️ **Status:** pytest's cache in the project shows that only the 2 smoke tests have been run so far. Run
`pytest` to confirm all 18 pass on your machine (expected: `18 passed`).

### 11.4 Documentation
`README.md` (✅) covers stack, quick start, Google setup, tests, structure, endpoints, roles, security design,
production checklist, troubleshooting and a 5-minute demo. These six `docs/*.md` files go deeper.

---

## 12. File-by-file reference

Legend — **DB?** = does this file talk to PostgreSQL? **Position** = where it sits in a request.

### Root

| File | Purpose / contribution | DB? |
|---|---|---|
| `.env` | Real settings and secrets (DB URL with password, JWT/session secrets, Google ID/secret, test DB URL). **Never committed, never shared.** | — |
| `.env.example` | Every variable documented with placeholders; copy to `.env` | — |
| `.gitignore` | Ignores `.venv/`, `.env`, `__pycache__/` | — |
| `requirements.txt` | Exact package versions (`pip install -r requirements.txt`) | — |
| `alembic.ini` | Alembic settings: script location, file name template, `prepend_sys_path = .`, empty URL, logging | — |
| `pytest.ini` | pytest settings | — |
| `README.md` | Project front page | — |

### `alembic/`

| File | Purpose | Depends on | DB? |
|---|---|---|---|
| `env.py` | Runs migrations: imports `app.models`, `settings`, `Base`; sets the URL from `.env`; `target_metadata = Base.metadata`; supports online and offline (`--sql`) mode | `app.models`, `app.core.config`, `app.db.base` | Yes (DDL) |
| `script.py.mako` | Template for new migration files | — | — |
| `versions/…2c26d4ee163e…` | Create `departments`, `users` | — | Yes |
| `versions/…b64af6a1b71d…` | Create `permissions`, `roles`, `role_permissions`, `user_roles` | — | Yes |
| `versions/…877318c56a87…` | Create `refresh_tokens`, `user_identities` | — | Yes |
| `versions/…5b09919592b5…` | Seed departments, roles, permissions, links | — | Yes |

### `app/main.py`
- **Purpose:** creates `app`; adds `SessionMiddleware`; custom 422 handler; includes 6 routers; mounts `frontend/`.
- **Receives / returns:** nothing directly — it *assembles* the application that Uvicorn runs.
- **Depends on:** `app.core.config`, `app.routers.{auth, google, health, me, roles, users}`.
- **Used by:** Uvicorn (`app.main:app`), `tests/conftest.py`, `tests/test_sessions.py`.
- **DB?** No. **Position:** outermost layer — every request enters here.

### `app/core/`

| File | Key items | Receives → returns | Depends on | Used by | DB? |
|---|---|---|---|---|---|
| `config.py` | `Settings`, `settings` | env vars/.env → typed settings | pydantic-settings | almost every module | No |
| `security.py` | `hash_password`, `verify_password`, `needs_rehash`, `create_access_token`, `decode_access_token`, `hash_refresh_token`, `new_refresh_token` | strings/ids → hashes, tokens, payload dicts, bools | `config`, argon2, jwt, hashlib, secrets | `auth_service`, `user_service`, `dependencies/auth.py`, `create_admin.py`, tests | No |
| `cookies.py` | `REFRESH_COOKIE`, `REFRESH_COOKIE_PATH`, `set_refresh_cookie`, `clear_refresh_cookie` | a `Response` + raw token → (mutates response) | `config` | `routers/auth.py`, `routers/google.py` | No |
| `oauth.py` | `oauth` (Authlib client with `google` registered), `google_enabled()` | settings → client; → bool | `config`, Authlib | `routers/google.py` | No (calls Google over HTTPS) |
| `principal.py` | `Principal(user, permissions)`, `has_any(*codes)` | → bool | `app.models` | `dependencies/auth.py`, routers, services | No |

### `app/db/`

| File | Key items | Purpose | Used by | DB? |
|---|---|---|---|---|
| `base.py` | `NAMING_CONVENTION`, `Base` | Base class + constraint names | every model, `alembic/env.py` | No (metadata only) |
| `session.py` | `engine`, `SessionLocal`, `get_db()` | Connection pool, session factory, per-request session | routers (via `Depends`), `dependencies/auth.py`, `create_admin.py`, tests | **Yes** (owns the connections) |

### `app/dependencies/`

| File | Key items | Receives → returns | Raises | DB? | Position |
|---|---|---|---|---|---|
| `auth.py` | `oauth2_scheme`, `_unauthorized`, `get_current_user`, `get_principal`, `require_any_permission` | Bearer token → `User` → `Principal` | 401, 403 | Yes (SELECT user; permission join) | Between router and service, before the endpoint body |
| `origin.py` | `check_origin` | `Origin` header → None | 403 | No | Before `/refresh` and `/logout` bodies |

### `app/models/` (DB tables; no functions)
`__init__.py` imports all 8 models (`Department`, `Permission`, `RefreshToken`, `Role`, `RolePermission`,
`User`, `UserIdentity`, `UserRole`) so `Base.metadata` knows every table. Each model file defines one table
(see §5.2). Used by repositories, services, `Principal`, `alembic/env.py`, `create_admin.py` and tests.

### `app/schemas/` (validation; no DB)

| File | Classes | Used by |
|---|---|---|
| `auth.py` | `RegisterRequest`, `TokenOut` | `routers/auth.py`, `auth_service`, `schemas/user.py` (inheritance), `create_admin.py` |
| `user.py` | `UserOut`, `MeOut`, `MeUpdate`, `UserUpdate`, `UserCreate` | `routers/auth.py`, `routers/me.py`, `routers/users.py`, `user_service` |
| `role.py` | `RoleOut`, `UserRolesUpdate`, `UserRolesOut` | `routers/roles.py`, `role_service` |

### `app/repositories/` (SQL only; never commit)

| File | Functions | SQL they produce |
|---|---|---|
| `user_repo.py` | `get_by_email`, `get_by_id`, `add_user` (add + **flush**), `add_user_role`, `get_role_names`, `get_permission_codes`, `list_users`, `list_users_in_department`, `set_user_roles` | SELECT users; INSERT users; INSERT user_roles; JOIN queries; DELETE user_roles |
| `role_repo.py` | `get_by_name`, `get_by_names`, `list_role_permissions` | SELECT roles (`IN`); LEFT OUTER JOIN roles/role_permissions/permissions |
| `token_repo.py` | `add`, `get_by_hash_for_update`, `revoke_all_for_user` | INSERT; SELECT … FOR UPDATE; UPDATE … WHERE revoked_at IS NULL |
| `identity_repo.py` | `get`, `add` | SELECT/INSERT user_identities |
| `department_repo.py` | `get_by_id` | SELECT departments by id |

Used by: services, `dependencies/auth.py` (`user_repo.get_permission_codes`), `create_admin.py`, tests.

### `app/services/` (rules + commits)

| File | Functions | Called by | DB? |
|---|---|---|---|
| `auth_service.py` | `DEFAULT_ROLE`, `register_user`, `issue_refresh_token`, `_DUMMY_HASH`, `login`, `refresh`, `logout` | `routers/auth.py`; `oauth_service` (`issue_refresh_token`, `DEFAULT_ROLE`); `user_service` (`DEFAULT_ROLE`) | Yes |
| `user_service.py` | `build_me`, `list_visible_users`, `can_see`, `get_visible_user`, `update_me`, `ADMIN_FIELDS`, `MANAGER_FIELDS`, `editable_fields`, `update_user`, `create_user` | `routers/me.py`, `routers/users.py` | Yes |
| `role_service.py` | `resolve_roles`, `list_roles`, `set_user_roles` | `routers/roles.py`, `user_service.create_user` | Yes |
| `oauth_service.py` | `PROVIDER`, `GoogleSignInError`, `sign_in_with_google`, `_find_link_or_create` | `routers/google.py` | Yes |

### `app/routers/` (HTTP layer)

| File | Prefix | Endpoints → function |
|---|---|---|
| `health.py` | `/api` | `GET /health` → `health` |
| `auth.py` | `/api/auth` | `POST /register` → `register`; `POST /login` → `login`; `POST /refresh` → `refresh`; `POST /logout` → `logout` |
| `me.py` | `/api` | `GET /me` → `read_me`; `PATCH /me` → `update_me` |
| `users.py` | `/api/users` | `GET ""` → `list_users`; `GET /{user_id}` → `get_user`; `PATCH /{user_id}` → `update_user`; `POST ""` → `create_user` |
| `roles.py` | `/api` | `GET /roles` → `list_roles`; `PUT /users/{user_id}/roles` → `set_user_roles` |
| `google.py` | `/api/auth/oauth/google` | `GET /login` → `google_login`; `GET /callback` → `google_callback` |

Routers receive HTTP requests (path params, JSON/form bodies, cookies, headers) and return Pydantic models,
`RedirectResponse`s or 204s. They never contain SQL.

### `frontend/`
See §9.1. Communicates with the backend only over HTTP (`fetch` and normal navigation). No DB access.

### `scripts/create_admin.py`
CLI: `main()` → input/getpass → `RegisterRequest` → `SessionLocal` → `user_repo`, `role_repo` → INSERT
user + `admin` role → commit. **DB: yes.** Runs outside the web server.

### `tests/`
`conftest.py` (fixtures), `test_smoke.py`, `test_sessions.py`, `test_authorization.py` — see §11.

---

## 13. Project dependency map

Arrows mean "imports / calls".

```mermaid
flowchart LR
    UV["Uvicorn"] --> MAIN["app/main.py"]
    MAIN --> ROUTERS

    subgraph ROUTERS["routers/"]
        RH["health"]
        RA["auth"]
        RM["me"]
        RU["users"]
        RR["roles"]
        RG["google"]
    end

    subgraph DEPS["dependencies/"]
        DA["auth.py<br/>get_current_user · get_principal<br/>require_any_permission"]
        DO["origin.py<br/>check_origin"]
    end

    subgraph SERVICES["services/"]
        AS["auth_service"]
        US["user_service"]
        RS["role_service"]
        OSV["oauth_service"]
    end

    subgraph REPOS["repositories/"]
        UR["user_repo"]
        RLR["role_repo"]
        TR["token_repo"]
        IR["identity_repo"]
        DR["department_repo"]
    end

    subgraph CORE["core/ — used by every layer"]
        CFG["config"]
        SEC["security"]
        CK["cookies"]
        PR["principal"]
        OA["oauth"]
    end

    RA --> DO
    RM & RU & RR --> DA
    RA --> AS
    RM & RU --> US
    RR --> RS
    RG --> OSV
    US --> RS
    US & OSV --> AS
    SERVICES --> REPOS
    DA --> UR
    REPOS --> MOD["models/*<br/>Base from db/base"]
    ROUTERS --> SES["db/session<br/>get_db · engine"]
    SES --> PG[("PostgreSQL db_auth")]
    OA --> GOOGLE["Google"]
    ALE["alembic/env.py"] --> MOD
    SERVICES -.-> CORE
```

Exactly which repositories each caller uses:

| Caller | Repositories (and other services) it calls |
|---|---|
| `services/auth_service.py` | `user_repo`, `role_repo`, `token_repo` |
| `services/user_service.py` | `user_repo`, `department_repo`; `role_service.resolve_roles`; `auth_service.DEFAULT_ROLE` |
| `services/role_service.py` | `role_repo`, `user_repo` |
| `services/oauth_service.py` | `identity_repo`, `role_repo`, `user_repo`; `auth_service.issue_refresh_token`, `DEFAULT_ROLE` |
| `dependencies/auth.py` | `user_repo.get_permission_codes` |
| `routers/google.py` | `core/oauth` (Authlib → Google), `core/cookies` |
| `routers/auth.py` | `core/cookies`, `dependencies/origin.py` |

Frontend files:

```mermaid
flowchart LR
    IDX["index.html"] --> AUTHJS["js/auth.js"]
    APPH["app.html"] --> APPJS["js/app.js"]
    AUTHJS --> APIJS["js/api.js"]
    APPJS --> APIJS
    APIJS -- "HTTP" --> EP["/api/auth/refresh · /api/auth/logout<br/>/api/me · /api/users"]
    AUTHJS -- "fetch" --> LOGIN["/api/auth/login"]
    IDX -- "link" --> GL["/api/auth/oauth/google/login"]
```

**Rules that keep it maintainable:**
1. Routers never import repositories (except via services/dependencies).
2. Repositories never commit; services decide when a transaction ends.
3. `core/` never imports routers or services (no cycles).
4. Only `api.js` attaches Bearer tokens in the browser.

---

## 14. Implemented vs. not implemented — honest status

### ✅ Implemented
Password registration (employee by default), Argon2id hashing with re-hash, generic login errors with equal
timing, JWT access tokens (15 min), DB-checked current user, opaque refresh tokens (hashed, HttpOnly cookie,
7-day sliding), rotation, reuse detection with row locking, logout (revoke + clear cookie), Origin check,
RBAC with 3 roles / 7 permissions, department scope with 404, field-level rules, mass-assignment protection,
self-edit and self-role guards, privilege-escalation guard on user creation, role listing and assignment,
admin user creation, deactivation via `is_active`, Google OIDC (PKCE, state, nonce, ID-token validation,
`sub` matching, verified-email linking, auto-create), login/app pages, silent refresh with Web Locks, People
table, Edit dialog, XSS-safe rendering, admin CLI, 18 automated tests, README.

### ⚠️ Not implemented (by design or not yet)
| Missing | Effect / workaround |
|---|---|
| DELETE user endpoint | Deactivate instead (`is_active=false`) |
| Registration page, own-profile edit form, create-user form, role-assignment UI | Use Swagger `/docs` |
| Email verification for password sign-ups | Anyone can register any address |
| Editing a role's permissions via API | Done in migrations (deliberate) |
| Last-admin guard | Recovery via `python -m scripts.create_admin` |
| Rate limiting / lockout on login | Unlimited password guessing |
| Revoking the old refresh token at re-login; cleanup of old rows | Orphan active rows until expiry; table grows |
| Access-token revocation (`jti` blocklist) | Logged-out/stolen access token valid ≤15 min |
| Security headers (CSP, etc.) | — |
| Google `hd` claim check | Trusts Google's `email_verified` for all domains |
| Department names in the API/UI | UI shows department **ids** |
| SQLAlchemy `relationship()` | Explicit joins in repositories |

All 💡 recommendations are collected in **SECURITY_DESIGN.md §8**.

---

## 15. Interview preparation

**"Walk me through your auth design."**
Password or Google sign-in → we issue a 15-minute JWT (kept in JS memory, sent as a Bearer header) and a
7-day opaque refresh token in an HttpOnly, Secure, SameSite=Strict cookie scoped to `/api/auth`. Only the
SHA-256 hash of the refresh token is stored. Each refresh rotates it; replaying a used token revokes all of
the user's sessions. Every request re-loads the user and permissions from the database, so deactivation and
role changes apply immediately.

**"Why not store the JWT in localStorage?"** Any XSS could read it. Memory still exposes it to XSS while
the page is open, but it disappears on reload, and the long-lived refresh token is unreachable from JS.

**"Why put no roles in the JWT?"** Tokens can't be updated after issue; reading permissions from the DB on
each request makes changes immediate. Trade-off: one extra query per request.

**"401 vs 403 vs 404?"** 401 = we don't know who you are (missing/invalid/expired token, inactive user).
403 = we know you, but you lack the permission or field rights. 404 = the record doesn't exist **or** is
outside your scope — deliberately indistinguishable to prevent probing.

**"How do you stop IDOR?"** The scope check (`can_see`) runs on every single-record lookup, using the
caller's department from the database, never from the request.

**"How do you prevent mass assignment?"** Pydantic schemas with `extra="forbid"` (allowlist) plus per-role
field sets (`editable_fields`) checked with set subtraction.

**"What's PKCE and why use it with a client secret?"** The app keeps a random verifier and sends Google its
hash. Redeeming the code needs the verifier, so an intercepted code is useless — defence in depth on top of
the secret.

**"Why Argon2id and not SHA-256 for passwords?"** Passwords are low-entropy and guessable; Argon2id is slow
and memory-hard with a per-hash salt. SHA-256 is fine for refresh tokens because they're 256-bit random.

**"What would you add before production?"** HTTPS + Secure cookies, rate limiting, CSP, revoking old refresh
tokens at login and cleaning up rows, a last-admin guard, MFA, audit logging, `hd` claim check, secret
management outside `.env`.

**"What's a weakness you know about?"** Logout doesn't kill the current access token (≤15 min); no rate
limiting; Google first-sign-in race could raise a 500.
