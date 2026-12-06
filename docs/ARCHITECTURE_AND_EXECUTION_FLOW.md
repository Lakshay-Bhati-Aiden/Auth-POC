# Auth POC — Architecture and Execution Flow

> A beginner-friendly guide to **how the parts of Auth POC connect**. It starts with the big picture and
> adds detail one chapter at a time. Every file, function, endpoint and table name here is taken from the
> repository.
>
> - For what each function does line by line, see `AUTH_POC_COMPLETE_GUIDE.md` §12.
> - For why each security choice was made, see `SECURITY_DESIGN.md`.
> - For the detailed version (the data and its format at every hop, the full life of both tokens, and
>   a function card for each important function), see `ARCHITECTURE_DEEP_DIVE.md`.
>
> **Diagrams** are Mermaid. They render on GitHub. In VS Code, install the *Markdown Preview Mermaid
> Support* extension and press `Ctrl+Shift+V`.

## Contents

1. [The big picture](#1-the-big-picture)
2. [What each component does](#2-what-each-component-does)
3. [How the project files connect](#3-how-the-project-files-connect)
4. [The life of one API request](#4-the-life-of-one-api-request)
5. [The important flows](#5-the-important-flows)
6. [Authorization made simple](#6-authorization-made-simple)
7. [The database](#7-the-database)
8. [One real example from start to finish](#8-one-real-example-from-start-to-finish)
9. [Draw it and explain it](#9-draw-it-and-explain-it)

---

## 1. The big picture

### 1.1 The application in one paragraph

Auth POC is a small web application. People sign in with an email and password, or with Google. After
signing in, they see their own profile and, depending on their **role**, a table of other people that they
may be allowed to edit. There are three roles: **employee**, **manager** and **admin**. Everything runs on
one server at `http://127.0.0.1:8000`.

### 1.2 An analogy: an office building

Keep this picture in mind. Every later chapter fills in one part of it.

| In an office building | In Auth POC |
|---|---|
| A visitor | The user, in a browser |
| The forms a visitor fills in and hands over | The **frontend** (HTML pages + JavaScript) |
| The reception desk that receives every visitor and points them to the right desk | **FastAPI** and its **routes** |
| Rules about what a form must contain | **Schemas** |
| The guard who checks your ID card | **Authentication** |
| The badge that opens only some doors | **Authorization** (roles and permissions) |
| The staff who do the actual work | **Services** |
| The filing clerk who fetches and files papers | **Repositories** + **SQLAlchemy** |
| The locked filing cabinet | **PostgreSQL** |
| A passport office that confirms who someone is | **Google** |

### 1.3 Words you'll need

| Word | Meaning |
|---|---|
| **HTTP request** | A message from the browser to the server: a **method** (`GET` = read, `POST` = create or do, `PATCH` = change, `PUT` = replace), a **URL** (`/api/users`), **headers** (extra labelled lines) and sometimes a **body** (the data) |
| **HTTP response** | The server's answer: a **status code** (200 OK, 401, 403…) plus usually a body |
| **Endpoint** | One method + URL the server answers, e.g. `GET /api/users` |
| **JSON** | The text format for data: `{"email": "neha@example.com", "is_active": true}` |
| **Cookie** | A small value the browser stores and sends back **automatically** to the server that set it |
| **Token** | A string that proves who you are. This app has two kinds: an **access token** and a **refresh token** (Chapter 5B) |
| **JWT** | JSON Web Token: readable JSON plus a signature, so the server can detect any change to it. The access token is a JWT |
| **Hash** | A one-way fingerprint of a value. You can check a value against it, but you can't turn it back into the value |
| **Dependency** | A function FastAPI runs *before* a route, such as "find out who is calling" (§2.2) |
| **Database session** | SQLAlchemy's workspace for one request's database work. Not the same as a *login* session |
| **Login session** | One signed-in browser, stored as a row in `refresh_tokens` |
| **Commit** | Saving the database changes permanently (§7.5) |

### 1.4 The architecture in one diagram

```mermaid
flowchart TD
    USER(["User"])
    subgraph BROWSER["Browser"]
        FE["Frontend<br/>index.html, app.html<br/>auth.js, app.js, api.js"]
    end
    subgraph SERVER["FastAPI server, started by Uvicorn"]
        API["FastAPI app + routes<br/>app/main.py, app/routers/"]
        AUTHN["Authentication<br/>get_current_user"]
        AUTHZ["Authorization<br/>require_any_permission"]
        SVC["Services: business logic<br/>app/services/"]
        DATA["Repositories + SQLAlchemy<br/>app/repositories/, app/models/"]
    end
    DB[("PostgreSQL<br/>database db_auth")]
    GOOGLE["Google"]

    USER -->|"1 · clicks and types"| FE
    API -.->|"0 · sends the page files"| FE
    FE -->|"2 · HTTP request"| API
    API -->|"3 · access token"| AUTHN
    AUTHN -->|"4 · User"| AUTHZ
    AUTHZ -->|"5 · Principal"| SVC
    SVC -->|"6 · function call"| DATA
    DATA -->|"7 · SQL"| DB
    FE -.->|"G1 · sign-in page"| GOOGLE
    GOOGLE -.->|"G2 · proof of identity"| API
```

Solid arrows show a normal request. Dashed arrows happen only at special moments. **Every solid arrow
also carries an answer back** in the opposite direction.

| Arrow | From → To | What goes forward | What comes back |
|:-:|---|---|---|
| **0** | FastAPI → Browser | The page files (HTML, CSS, JavaScript) from the `frontend/` folder. `app.mount("/", StaticFiles(...))` in `main.py` serves them | — |
| **1** | User → Frontend | Clicks and typing: an email and password, an edited job title | What appears on the screen |
| **2** | Frontend → FastAPI | An HTTP request: method + URL (`GET /api/users`), sometimes a body (JSON or form data), and **proof of identity**: the access token in an `Authorization: Bearer …` header, or the refresh cookie | An HTTP response: a status code and usually JSON |
| **3** | FastAPI → Authentication | The access token taken from the header | The signed-in `User`, or a **401** rejection |
| **4** | Authentication → Authorization | The `User` | A `Principal` (the user plus their permission codes), or a **403** rejection |
| **5** | Authorization → Services | The `Principal` plus the request data, already checked by a schema | The result (a user, a list of users) or an error such as **404** |
| **6** | Services → Repositories + SQLAlchemy | Python calls such as `user_repo.list_users(db)` | Python objects such as `User` |
| **7** | SQLAlchemy → PostgreSQL | SQL: `SELECT`, `INSERT`, `UPDATE`, `DELETE`, `COMMIT` | Rows, or confirmation that a change was saved |
| **G1** | Browser → Google | The browser goes to Google's sign-in page | — |
| **G2** | Google → FastAPI | The browser comes back to `/api/auth/oauth/google/callback` with a one-time code. FastAPI exchanges that code with Google for a signed **ID token** that says who the person is | — |

**Not every request uses arrows 3–5.** Public endpoints, such as login, registration, refresh, logout,
health and Google sign-in, go straight from the route to the service. Endpoints under `/api/me`,
`/api/users` and `/api/roles` are protected and always pass through 3–5.

### 1.5 The big-picture questions, answered

| Question | Answer |
|---|---|
| What are the main components? | The **frontend** (in the browser), the **FastAPI server** (Python), the **PostgreSQL** database and, only for "Sign in with Google", **Google** |
| Why does each exist? | The frontend is what people see and click. The server holds every rule, because anything running in the browser can be changed by the user. The database remembers everything after a restart. Google lets people sign in without a password for this app |
| Who talks to whom? | The user only talks to the frontend. The frontend only talks to FastAPI, over HTTP. **Only FastAPI talks to PostgreSQL.** Google talks to the browser (redirects) and to FastAPI (code exchange) |
| Where does the frontend fit? | Its files live in `frontend/`. FastAPI sends them to the browser (arrow 0), and they run *inside the browser*. Because the pages and the API share one address, no separate frontend server or CORS setup is needed |
| Where does FastAPI fit? | In the middle. It receives every request, chooses the Python function for it, runs the checks and returns JSON |
| Where does PostgreSQL fit? | At the bottom. It stores users, departments, roles, permissions, login sessions and linked Google accounts |
| What is SQLAlchemy responsible for? | Translating Python into SQL and database rows into Python objects, managing connections, and saving or cancelling changes (transactions) |
| Where does authentication happen? | When you sign in (`auth_service.login`, or `oauth_service` for Google), and again on **every** protected request (`get_current_user` in `app/dependencies/auth.py`) |
| Where does authorization happen? | In two places. **(1)** `require_any_permission` in `app/dependencies/auth.py` checks the endpoint is allowed for you. **(2)** The services check *which record* and *which fields*: `can_see`, `editable_fields` and the role rules in `user_service.py` and `role_service.py` |
| Where does Google fit? | Only at the moment of signing in. After the callback, the user gets exactly the same refresh cookie as a password login, and Google is no longer involved |

---

## 2. What each component does

Each component is described with the same five points: **what it is**, **why we need it**, **what it
does**, **who uses it**, and **one example** from this application.

### 2.1 Frontend

1. **What it is:** two HTML pages and three JavaScript files in `frontend/`, running inside the browser.
   In the office analogy, they are the forms and the counter where visitors hand them in.
2. **Why we need it:** people need screens to click. The server only speaks JSON.
3. **What it does:** shows the login form (`index.html`) and the app page (`app.html`), sends HTTP
   requests with `fetch()`, keeps the access token in memory, and draws the answers on the page using
   `textContent`, which shows text and never runs it as code.
4. **Who uses it:** the user. It calls FastAPI. FastAPI sends its files to the browser.
5. **Example:** clicking **Save** in the Edit dialog runs `collectChanges` in `app.js`, then
   `api("/api/users/7", { method: "PATCH", … })` in `api.js`.

**How the browser talks to the backend.** Every call is an HTTP request made with `fetch()`, and every
answer is JSON. The browser can prove who it is in two ways:

| Proof | Added by | Sent to | Used for |
|---|---|---|---|
| `Authorization: Bearer <access token>` header | `api.js`, on every call it makes | Any protected endpoint | "This is user 7" on each request |
| `refresh_token` cookie | The browser itself, automatically | Only URLs under `/api/auth` (the cookie's path) | Getting a new access token, and logging out |

| File | Page | Job |
|---|---|---|
| `js/auth.js` | `index.html` | Checks for an existing session, submits the login form, shows Google error messages |
| `js/app.js` | `app.html` | Loads the profile and the People table, runs the Edit dialog and the Log out button |
| `js/api.js` | both (imported) | The single doorway for authenticated calls: holds the access token, adds the header, refreshes and retries once on a 401 |

### 2.2 FastAPI

1. **What it is:** the Python web framework. The application object is created in `app/main.py`
   (`app = FastAPI(title="Auth POC")`), and **Uvicorn**, the program that listens on port 8000, runs it
   (`uvicorn app.main:app --reload`). It is the reception desk.
2. **Why we need it:** to turn raw HTTP into calls to Python functions, and their results back into HTTP.
3. **What it does,** for every request:
   1. finds the route that matches the method + URL,
   2. runs that route's **dependencies** (explained below),
   3. checks the input against a **schema**,
   4. calls the route function,
   5. turns the return value into JSON, keeping only the fields in its `response_model`.

   It also serves the frontend files, keeps the short-lived `oauth_session` cookie for Google sign-in
   (`SessionMiddleware`), and uses a custom 422 handler so a rejected password is never echoed back.
4. **Who uses it:** Uvicorn starts it. Every request passes through it.
5. **Example:** `GET /api/users` arrives, and FastAPI finds `list_users` in `app/routers/users.py`.

**Dependency injection, explained simply.** Before a meeting starts, an assistant gets the room key and
checks everyone's badge, so the meeting itself can start with everything ready. In FastAPI, a route
lists what it needs with `Depends(...)`, and FastAPI runs those functions first, then passes in their
results:

```python
@router.get("/me", response_model=MeOut)
def read_me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return user_service.build_me(db, user)
```

Here FastAPI first runs `get_db` (opens a database session), then `get_current_user` (works out who is
calling), and only then `read_me(user, db)`. If any dependency raises an error, the route never runs.

Dependencies can need other dependencies. This is the chain behind `PATCH /api/users/{user_id}`:

```mermaid
flowchart LR
    R["update_user<br/>(the route)"] -->|needs| C["checker<br/>made by require_any_permission"]
    C -->|needs| P["get_principal"]
    P -->|needs| U["get_current_user"]
    U -->|needs| T["oauth2_scheme<br/>reads the Bearer header"]
    U -->|needs| D["get_db<br/>one database session"]
    P -->|needs| D
```

Each arrow means "can't run until this has given me its result". FastAPI therefore runs them from the
right: `oauth2_scheme` and `get_db` first, then `get_current_user`, `get_principal`, `checker`, and
finally the route. Within one request, `get_db` runs only **once**, and everyone shares that one
session.

### 2.3 API routes

1. **What it is:** functions in `app/routers/*.py` marked with decorators such as
   `@router.get("/me")`. Each file is an `APIRouter` with a URL prefix. They are the signs at reception:
   "Users → desk 4".
2. **Why we need it:** to connect each URL + method to one Python function, and to keep HTTP details
   out of the business rules.
3. **What it does:** declares the URL, the method, the input (a schema, a form or a cookie), the checks
   it needs (`Depends`), the output (`response_model`) and the success status code. Then it calls **one**
   service function. Routes contain almost no logic.
4. **Who uses it:** FastAPI, after `main.py` registers each router with `app.include_router(...)`. Routes
   call services.
5. **Example:** in `app/routers/users.py`,
   ```python
   @router.patch("/{user_id}", response_model=UserOut)
   def update_user(user_id: int, data: UserUpdate,
                   principal: Principal = Depends(require_any_permission("users:update:all", "users:update:dept")),
                   db: Session = Depends(get_db)):
       return user_service.update_user(db, principal, user_id, data)
   ```
   `PATCH /api/users/7` becomes `update_user(user_id=7, …)`.

| Router file | Prefix | Endpoints |
|---|---|---|
| `health.py` | `/api` | `GET /health` |
| `auth.py` | `/api/auth` | `POST /register`, `POST /login`, `POST /refresh`, `POST /logout` |
| `google.py` | `/api/auth/oauth/google` | `GET /login`, `GET /callback` |
| `me.py` | `/api` | `GET /me`, `PATCH /me` |
| `users.py` | `/api/users` | `GET ""` (list), `GET /{user_id}`, `PATCH /{user_id}`, `POST ""` (create) |
| `roles.py` | `/api` | `GET /roles`, `PUT /users/{user_id}/roles` |

### 2.4 Authentication

1. **What it is:** proving *who* is calling. It is the guard checking your ID card, at the door and
   again every time you enter a room.
2. **Why we need it:** without it, anyone could call any endpoint.
3. **What it does:** it happens at two moments.
   - **At sign-in:** `auth_service.login` checks the email and the password (Argon2id). If they match, it
     issues an access token and a refresh token. Google sign-in reaches the same result through
     `oauth_service`.
   - **On every protected request:** `get_current_user` reads the Bearer token (`oauth2_scheme`), checks
     its signature and expiry (`decode_access_token`), loads the user from the database and rejects a
     missing or deactivated user. Any failure gives **401**.
4. **Who uses it:** every protected route, through `Depends`.
5. **Example:** `GET /api/me` with an expired token gets **401 "Token expired"**. `api.js` then
   refreshes and retries, and the user never notices.

### 2.5 Authorization

1. **What it is:** deciding what an identified user **may do**. It is the badge that opens some doors,
   plus a rule like "managers may only open drawers in their own department".
2. **Why we need it:** an employee must not edit other people, and a manager must stay inside their
   department.
3. **What it does:** roles are bundles of **permission codes** stored in the database. The code decides
   what you may do from your permission codes, never from your role's name, in two layers:
   - **Layer 1, the endpoint:** `require_any_permission(...)` lets the request in only if you hold at
     least one of the listed codes. Otherwise **403**.
   - **Layer 2, the record and the fields:** service functions decide which users you may see (else
     **404**) and which fields you may change (else **403**).
4. **Who uses it:** routes (layer 1) and services (layer 2).
5. **Example:** a manager sends `{"is_active": false}`. Layer 1 passes because they hold
   `users:update:dept`. Layer 2 (`editable_fields`) answers **403 "You may not change: is_active"**.

| Role | Permission codes (from the seed migration) |
|---|---|
| employee | `profile:update` |
| manager | `profile:update`, `users:read:dept`, `users:update:dept` |
| admin | `profile:update`, `users:read:all`, `users:update:all`, `users:create`, `roles:manage` |

### 2.6 Services

1. **What it is:** plain Python functions in `app/services/`. They are the staff who know the rules and
   do the work.
2. **Why we need it:** to keep every business and security rule in one place that doesn't depend on
   HTTP, so it is easy to read and test.
3. **What it does:** checks the rules, calls repositories to read or write data, and **commits**
   (saves) the changes.
4. **Who uses it:** routes call services. Services call repositories and the helpers in `app/core/`.
5. **Example:** `user_service.create_user` runs these checks in order: the role-escalation rule, a unique
   email, the roles exist, the department exists. Then it hashes the password, inserts the user and their
   roles, and commits.

| Service | Responsible for |
|---|---|
| `auth_service.py` | Registration, password login, refresh-token rotation, logout |
| `oauth_service.py` | Turning Google's answer into one of our users and a session |
| `user_service.py` | Your profile, who may see which users, who may edit which fields, creating users |
| `role_service.py` | Listing roles and assigning them |

### 2.7 Repositories (an extra layer in this project)

1. **What it is:** small functions in `app/repositories/`, each running one database query. They are the
   filing clerk.
2. **Why we need it:** all SQL lives in one place, so services read like sentences, for example
   `user_repo.get_by_email(db, email)`.
3. **What it does:** builds SQLAlchemy statements and returns Python objects. **Repositories never
   commit.** The service decides when to save.
4. **Who uses it:** services, and `get_principal` in the dependencies.
5. **Example:** `user_repo.get_permission_codes(db, user_id)` joins four tables to collect the user's
   permission codes (§7.3).

### 2.8 Models

1. **What it is:** Python classes in `app/models/` that describe database tables. They are the labels on
   each drawer of the filing cabinet, saying what goes where.
2. **Why we need it:** so code can say `user.email` instead of handling raw rows, and so Alembic knows
   which tables exist.
3. **What it does:** each class matches one table, and each attribute matches one column, with its type,
   uniqueness, foreign key and default.
4. **Who uses it:** repositories (queries), services (for example `User(email=…, …)` to create a user) and
   Alembic (migrations).
5. **Example:** in `app/models/user.py`,
   ```python
   class User(Base):
       __tablename__ = "users"
       email: Mapped[str] = mapped_column(String(255), unique=True)
   ```

### 2.9 Schemas

1. **What it is:** Pydantic classes in `app/schemas/`. They are form templates with rules: "this box
   must hold an email", "no extra boxes allowed".
2. **Why we need it:** never trust input, and control exactly what goes out (for example, never send
   `password_hash`).
3. **What it does:**
   - **Incoming:** checks types, lengths and patterns, and rejects unknown fields (`extra="forbid"`).
     FastAPI does this automatically and answers **422** if anything is wrong.
   - **Outgoing:** a route's `response_model` keeps only the listed fields.
4. **Who uses it:** FastAPI (automatically, from the route's parameters and `response_model`) and the
   services.
5. **Example:** `RegisterRequest` needs a 12–128 character password that doesn't contain the name part
   of your email. `UserOut` lists 9 fields, and `password_hash` isn't one of them.

**Models vs schemas: don't mix them up.**

| | Model (`app/models/`) | Schema (`app/schemas/`) |
|---|---|---|
| Describes | A database table | The data in a request or response |
| Library | SQLAlchemy | Pydantic |
| Example | `User`, with all 11 columns including `password_hash` | `UserOut` (9 safe fields), `UserUpdate` (only the editable fields) |

### 2.10 SQLAlchemy

1. **What it is:** a Python library that acts as a translator between Python and SQL. It is an **ORM**,
   an *object-relational mapper*: rows become objects, and objects become rows.
2. **Why we need it:** you write Python and get safe SQL. Values are sent separately from the SQL text,
   so they can't change the query (no SQL injection). It also manages connections and transactions.
3. **What it does:**
   - `engine` in `app/db/session.py` keeps a pool of connections to PostgreSQL.
   - `get_db` gives each request one **Session**, a workspace that collects changes until they are
     committed.
   - It turns `select(...)` statements into SQL, turns rows into objects, and notices changed attributes so
     it can send an `UPDATE`.
4. **Who uses it:** repositories (to build queries), services (`db.commit()`, `db.rollback()`) and
   `get_db`.
5. **Example:** `select(User).where(User.email == email)` becomes
   `SELECT … FROM users WHERE users.email = %(email_1)s`, and the email travels as a separate parameter.

### 2.11 PostgreSQL

1. **What it is:** the database server, with the database `db_auth` (the tests use `db_auth_test`). It
   is the locked filing cabinet.
2. **Why we need it:** data must survive restarts, and the database enforces rules (UNIQUE, FOREIGN KEY,
   CHECK) even if the Python code has a bug.
3. **What it does:** stores 8 tables, runs the SQL it receives, keeps each transaction all-or-nothing,
   and can lock a row while one request works on it (`FOR UPDATE`).
4. **Who uses it:** only SQLAlchemy at runtime. Alembic uses it to create tables, and you can use `psql`
   to look inside.
5. **Example:** the UNIQUE rule on `users.email` stops duplicate accounts even when two registrations
   arrive at the same moment.

### 2.12 Google OAuth 2.0 / OpenID Connect

1. **What it is:** a way for Google to tell our server who someone is. **OAuth 2.0** is the protocol for
   getting a one-time code. **OpenID Connect** adds an **ID token**, Google's signed statement about the
   person. Google is the passport office.
2. **Why we need it:** people can sign in without creating a password for this app.
3. **What it does:** Google shows its sign-in page, then sends the browser back with a one-time code. Our
   server exchanges that code for an ID token containing `sub` (Google's permanent account ID), `email`,
   `email_verified` and `name`.
4. **Who uses it:** `app/routers/google.py`, through the **Authlib** library set up in
   `app/core/oauth.py`. `oauth_service.py` matches the person to one of our users.
5. **Example:** the first Google sign-in of a new person creates an employee with `password_hash = NULL`
   and a row in `user_identities`. The full flow is in Chapter 5C.

---

## 3. How the project files connect

This chapter is about which file talks to which, not about every line of code.

### 3.1 One request through the real files

This is the path of the People table loading for a manager: `GET /api/users`.

```mermaid
flowchart TD
    A["frontend/js/app.js<br/>loadUsers()"] -->|"1 · calls"| B["frontend/js/api.js<br/>api('/api/users')"]
    B -->|"2 · GET /api/users + Bearer token"| C["app/main.py<br/>app, with the routers included"]
    C -->|"3 · matches the URL"| D["app/routers/users.py<br/>list_users()"]
    D -->|"4 · Depends"| E["app/dependencies/auth.py<br/>checker → get_principal → get_current_user"]
    E -->|"5 · checks the JWT"| F["app/core/security.py<br/>decode_access_token()"]
    D -->|"6 · calls"| G["app/services/user_service.py<br/>list_visible_users()"]
    G -->|"7 · calls"| H["app/repositories/user_repo.py<br/>list_users_in_department()"]
    H -->|"8 · query on the User model,<br/>using the request's session"| I["app/models/user.py + app/db/session.py"]
    I -->|"9 · SQL"| J[("PostgreSQL")]
```

| Arrow | What it means |
|:-:|---|
| 1 | `loadUsers()` asks `api()` to fetch `/api/users` |
| 2 | `api()` sends the HTTP request with the access token it keeps in memory |
| 3 | FastAPI, created in `main.py`, finds the route registered for `GET /api/users` |
| 4 | Before running `list_users`, FastAPI runs its dependencies. These also read the user and their permission codes through `user_repo` |
| 5 | `get_current_user` asks `decode_access_token` to check the token's signature and expiry |
| 6 | All checks passed, so the route body runs and calls the service |
| 7 | The service applies the department rule and asks the repository for those users |
| 8 | The repository builds a query on the `User` model and runs it in the session that `get_db` opened |
| 9 | SQLAlchemy sends the SQL to PostgreSQL. The rows travel back up the same path as `User` objects, then as JSON |

### 3.2 "Which file…?"

| Question | File | Function(s) |
|---|---|---|
| Starts the application? | `app/main.py`. Uvicorn imports `app` from it: `uvicorn app.main:app --reload` | `app = FastAPI(title="Auth POC")` |
| Registers the API routes? | `app/main.py` | six `app.include_router(...)` lines |
| Handles login? | `app/routers/auth.py` (HTTP side) and `app/services/auth_service.py` (the rules) | `login()` → `auth_service.login()` |
| Validates passwords? | `app/core/security.py` checks a password against its Argon2id hash. `app/schemas/auth.py` checks the rules for a *new* password | `verify_password`, `hash_password`, `needs_rehash`, `RegisterRequest` |
| Creates JWTs? | `app/core/security.py` | `create_access_token` |
| Validates JWTs? | `app/core/security.py`, called by `app/dependencies/auth.py` | `decode_access_token`, `get_current_user` |
| Handles refresh tokens? | `core/security.py` (create, hash), `services/auth_service.py` (issue, rotate, revoke), `repositories/token_repo.py` (SQL), `core/cookies.py` (the cookie), `routers/auth.py` (the endpoints) | `new_refresh_token`, `hash_refresh_token`, `issue_refresh_token`, `refresh`, `logout`, `set_refresh_cookie` |
| Checks permissions? | `app/dependencies/auth.py` with `app/core/principal.py` (layer 1), then `services/user_service.py` and `services/role_service.py` (layer 2) | `require_any_permission`, `Principal.has_any`, `can_see`, `editable_fields` |
| Contains user-management logic? | `app/services/user_service.py`, plus `role_service.py` for roles | `list_visible_users`, `get_visible_user`, `update_user`, `create_user`, `update_me`, `build_me` |
| Communicates with PostgreSQL? | `app/db/session.py` (connections, sessions) and `app/repositories/*.py` (the queries). The services decide when to commit | `engine`, `SessionLocal`, `get_db` |
| Defines the tables? | `app/models/*.py` describes them in Python. `alembic/versions/*.py` actually creates them in PostgreSQL and adds the starting data | `User`, `Role`, … and the migrations |
| Which frontend file calls each API? | See §3.4 | |

### 3.3 Every file, its job and its connections

| File | Responsibility | Connected to |
|---|---|---|
| **Entry point** | | |
| `app/main.py` | Creates the app, adds `SessionMiddleware` and the 422 handler, includes the six routers, serves `frontend/` | Started by Uvicorn. Includes every router. Reads `core/config.py` |
| **`app/core/` — shared helpers** | | |
| `config.py` | Reads settings from `.env` into one `settings` object | Used by almost every file |
| `security.py` | Argon2id password hashing, JWT access tokens, refresh-token creation and hashing | Used by `auth_service`, `user_service`, `dependencies/auth.py`, `scripts/create_admin.py` |
| `cookies.py` | Sets and clears the refresh cookie | Used by `routers/auth.py`, `routers/google.py` |
| `principal.py` | `Principal`: the caller plus their permission codes | Made by `dependencies/auth.py`. Read by routers and services |
| `oauth.py` | Registers Google with Authlib | Used by `routers/google.py` |
| **`app/db/` — database plumbing** | | |
| `session.py` | `engine` (connection pool), `SessionLocal`, `get_db` (one session per request) | `get_db` is used by every router and by `dependencies/auth.py` |
| `base.py` | `Base`, the parent of every model, with naming rules for constraints | Every model. Alembic |
| **`app/dependencies/` — checks that run before a route** | | |
| `auth.py` | `oauth2_scheme`, `get_current_user`, `get_principal`, `require_any_permission` | Used by `routers/me.py`, `users.py`, `roles.py`. Uses `core/security.py`, `user_repo` |
| `origin.py` | `check_origin`: refuses cookie requests from other websites | Used by `/api/auth/refresh` and `/api/auth/logout` |
| **`app/routers/` — URLs** | | |
| `health.py` | `GET /api/health`: is the database reachable? | `get_db` |
| `auth.py` | Register, login, refresh, logout | `auth_service`, `core/cookies.py`, `check_origin` |
| `google.py` | Google sign-in start and callback | `core/oauth.py`, `oauth_service`, `core/cookies.py` |
| `me.py` | Your own profile | `get_current_user`, `require_any_permission`, `user_service` |
| `users.py` | List, view, edit and create other users | `require_any_permission`, `user_service` |
| `roles.py` | List roles, assign roles | `require_any_permission`, `role_service` |
| **`app/services/` — the rules** | | |
| `auth_service.py` | Registration, login, refresh rotation, logout | `core/security.py`, `user_repo`, `role_repo`, `token_repo` |
| `oauth_service.py` | Google claims → our user and a new session | `identity_repo`, `user_repo`, `role_repo`, `auth_service.issue_refresh_token` |
| `user_service.py` | Profile, visibility, editable fields, creating users | `user_repo`, `department_repo`, `role_service`, `core/security.py` |
| `role_service.py` | Resolving, listing and assigning roles | `role_repo`, `user_repo` |
| **`app/repositories/` — the queries** | | |
| `user_repo.py` | `users` and `user_roles`, plus the role and permission joins | Models. Used by all four services and `get_principal` |
| `role_repo.py` | `roles` (and the role → permission listing) | Used by `auth_service`, `oauth_service`, `role_service` |
| `token_repo.py` | `refresh_tokens` | Used by `auth_service` |
| `identity_repo.py` | `user_identities` | Used by `oauth_service` |
| `department_repo.py` | `departments` | Used by `user_service` |
| **`app/models/` — tables** | | |
| `user.py`, `department.py`, `role.py`, `permission.py`, `user_role.py`, `role_permission.py`, `refresh_token.py`, `user_identity.py` | One class per table | `__init__.py` imports all eight so Alembic sees every table |
| **`app/schemas/` — request and response shapes** | | |
| `auth.py` | `RegisterRequest`, `TokenOut` | `routers/auth.py`, `scripts/create_admin.py` |
| `user.py` | `UserOut`, `MeOut`, `MeUpdate`, `UserUpdate`, `UserCreate` | `routers/me.py`, `users.py`, `auth.py`; `user_service` |
| `role.py` | `RoleOut`, `UserRolesUpdate`, `UserRolesOut` | `routers/roles.py`, `role_service` |
| **`frontend/` — runs in the browser** | | |
| `index.html` + `js/auth.js` | Login page | `auth.js` imports `api.js` |
| `app.html` + `js/app.js` | Profile, People table, Edit dialog | `app.js` imports `api.js` |
| `js/api.js` | Access token in memory, Bearer header, refresh and retry | Calls `/api/auth/refresh`, `/api/auth/logout` and whatever `app.js` asks for |
| `css/style.css` | Styling | Both pages |
| **Outside `app/`** | | |
| `alembic/versions/` | Four migrations that create the 8 tables and add the starting data (3 departments, 3 roles, 7 permissions) | Run with `alembic upgrade head` |
| `scripts/create_admin.py` | Creates the first admin from the terminal | `SessionLocal`, `user_repo`, `role_repo`, `hash_password`, `RegisterRequest` |
| `tests/` | 18 automated tests | The whole app, against `db_auth_test` |

### 3.4 Which frontend file calls each endpoint

| Endpoint | Called from | Function | When |
|---|---|---|---|
| `POST /api/auth/login` | `auth.js` | the form's submit handler | You click **Sign in** |
| `POST /api/auth/refresh` | `api.js` | `refreshAccessToken()` | When `index.html` or `app.html` loads, and after any 401 |
| `GET /api/me` | `app.js` → `api.js` | `main()` | `app.html` opens |
| `GET /api/users` | `app.js` → `api.js` | `loadUsers()` | After `/api/me`, if you may list users, and again after **Save** |
| `PATCH /api/users/{user_id}` | `app.js` → `api.js` | the Edit form's submit handler | You click **Save** |
| `POST /api/auth/logout` | `api.js` | `logout()`, called by the **Log out** button in `app.js` | You click **Log out** |
| `GET /api/auth/oauth/google/login` | `index.html` | a normal link, not `fetch()` | You click **Sign in with Google** |
| `GET /api/auth/oauth/google/callback` | Google sends the browser here | — | After you sign in at Google |

**Not called by the frontend.** These are used from Swagger (`/docs`) or curl: `POST /api/auth/register`,
`PATCH /api/me`, `GET /api/users/{user_id}`, `POST /api/users`, `GET /api/roles`,
`PUT /api/users/{user_id}/roles` and `GET /api/health`.

To see which page and which click reads or changes the database, and which tables, see
`ARCHITECTURE_DEEP_DIVE.md` §9.4.

---

## 4. The life of one API request

This is the most important chapter. Every other flow is a variation of it.

**Example:** Ravi is a manager in the Engineering department (id 1 in a freshly seeded database). He opens
`app.html`, and the People table loads. That makes the request `GET /api/users`.

### 4.1 The lifecycle diagram

```mermaid
sequenceDiagram
    actor U as Ravi (manager)
    participant JS as Frontend<br/>app.js + api.js
    participant F as FastAPI<br/>main.py + routers/users.py
    participant D as Dependencies<br/>dependencies/auth.py
    participant S as Service<br/>user_service.py
    participant R as Repository + SQLAlchemy<br/>user_repo.py
    participant DB as PostgreSQL

    U->>JS: 1 · opens app.html
    JS->>F: 2 · GET /api/users<br/>Authorization: Bearer eyJ...
    Note over F: 3 · receives the request<br/>4 · picks list_users and runs its Depends first
    F->>D: 5 · authentication: who is this?
    D->>R: load the user named in the token
    R->>DB: SELECT user
    F->>D: 6 · authorization: may he list users?
    D->>R: load his permission codes
    R->>DB: SELECT permission codes
    D-->>F: Principal: allowed
    F->>S: 7 · list_visible_users(db, principal)
    S->>R: list_users_in_department(db, 1)
    R->>DB: 8 · SELECT users WHERE department_id = 1
    DB-->>R: 9 · rows
    R-->>S: User objects
    S-->>F: list of users
    F-->>JS: 10 · 200 OK + JSON list
    JS-->>U: 11 · draws the People table
```

Solid arrows are calls going down. Dashed arrows are answers coming back. The numbers match the steps
below.

### 4.2 Step by step

| Step | Runs in | What happens in the example |
|:-:|---|---|
| **1** User action | Browser | `app.html` loads `app.js`, and its `main()` runs. After `/api/me` shows Ravi holds `users:read:dept`, `main()` calls `loadUsers(me)` |
| **2** JavaScript sends a request | Browser | `api("/api/users")` in `api.js` calls `fetch`, adding `Authorization: Bearer <token>` from its memory variable |
| **3** FastAPI receives it | Server | Uvicorn receives the request and passes it to the FastAPI `app`. `SessionMiddleware` lets it through untouched (it only matters for Google paths) |
| **4** The route is chosen | Server | FastAPI matches `GET /api/users` to `list_users` in `routers/users.py`. **Before running the body, it runs the dependencies** (steps 5 and 6) |
| **5** Authentication | Server + Database | `oauth2_scheme` takes the token from the header. `get_current_user` calls `decode_access_token` (signature, expiry, `type == "access"`), then loads the user whose id is in the token's `sub` claim and checks `is_active` |
| **6** Authorization | Server + Database | `get_principal` loads Ravi's permission codes. The `checker` made by `require_any_permission("users:read:all", "users:read:dept")` finds `users:read:dept`, so the request may continue |
| **7** The service runs | Server | The route body calls `user_service.list_visible_users(db, principal)`. Ravi doesn't have `users:read:all`, but he has `users:read:dept` and a department, so the service asks for department 1 only |
| **8** SQLAlchemy talks to PostgreSQL | Server → Database | `user_repo.list_users_in_department` builds the query, and SQLAlchemy sends `SELECT … FROM users WHERE users.department_id = %(…)s ORDER BY users.id` |
| **9** PostgreSQL answers | Database | It returns the matching rows, and SQLAlchemy turns each one into a `User` object. This request only reads, so nothing is committed |
| **10** FastAPI responds | Server | `response_model=list[UserOut]` keeps the 9 safe fields of each user (never `password_hash`). FastAPI sends **200** with JSON, and `get_db` closes the session |
| **11** The page updates | Browser | `loadUsers` builds the table rows with `textContent`, labels the table "Your department", adds **Edit** buttons and shows the card |

A request that **changes** data follows the same steps. The difference is that in step 8 the service also
sends an `INSERT` or `UPDATE` and then calls `db.commit()` to save it.

### 4.3 When a request is rejected

The idea is simple: **the first check that fails stops everything below it.** The code does
`raise HTTPException(status, "message")`, and FastAPI turns that into a response like
`{"detail": "message"}` with that status code. Any change that wasn't committed yet is thrown away when
`get_db` closes the session.

| Stops at | Check | Status and `detail` |
|---|---|---|
| Step 5 | No `Authorization` header | **401** `Not authenticated` |
| Step 5 | Token tampered with, or expired | **401** `Invalid token` / `Token expired` |
| Step 5 | User deleted or deactivated | **401** `Credentials no longer valid` |
| Step 6 | None of the required permission codes | **403** `You do not have permission to do this` |
| After step 6 | The URL or body doesn't match the schema (wrong type, unknown field…) | **422** with a list of errors |
| Step 7 | The target user is outside your department | **404** `User not found` |
| Step 7 | Editing yourself, or a field you may not change | **403** (e.g. `You may not change: is_active`) |
| Step 7 | Unknown department or role | **400** `Department does not exist` / `Unknown role(s): …` |
| Step 7–8 | Email already used | **409** `Email already registered` |

**Why 401 comes before 422.** FastAPI runs the `Depends(...)` checks first and validates the URL and
body values after them. So a request with no token gets 401 even if its body is also wrong. There is
one exception: a body that isn't valid JSON at all is rejected with 422 before anything else runs.

**What the frontend does with a rejection:**

| Response | Reaction |
|---|---|
| **401** | `api()` in `api.js` refreshes the access token once and repeats the request once. If it still fails, `app.js` sends you to the login page (`toLogin()`) |
| **400 / 403 / 404 / 409 / 422** while saving | `showEditError` in `app.js` shows the server's `detail` message inside the Edit dialog |
| Anything other than 200 while loading the table | `loadUsers` leaves the table hidden |

---

## 5. The important flows

Each flow below is a variation of Chapter 4, so the diagrams only show what is **special** about it. The
people in the examples are the same as in the automated tests:

- **admin**
- **Ravi**, a manager in Engineering
- **Neha**, an employee in Engineering (id 7 in these examples)
- **Sara**, an employee in Sales

> **Interactive version:** open `docs/architecture-explorer.html` in a browser (double-click it in File
> Explorer). Pick a flow and a scenario, then press → to watch the request move from box to box, with the
> real code and SQL for each step. Its Architecture and Database tabs let you click any file or table.
> It works offline. On GitHub the file is shown as code, so open it from your own copy of the project.

| Flow | Endpoint | Started from |
|---|---|---|
| [A. Registration](#a-registration) | `POST /api/auth/register` | Swagger or curl |
| [B. Login](#b-login) | `POST /api/auth/login` | `index.html` (`auth.js`) |
| [C. Google login](#c-google-login) | `GET /api/auth/oauth/google/login` and `/callback` | `index.html` (a link) |
| [D. Refresh token](#d-refresh-token) | `POST /api/auth/refresh` | `api.js` |
| [E. Logout](#e-logout) | `POST /api/auth/logout` | `app.html` (`app.js`, `api.js`) |
| [F. GET users](#f-get-users) | `GET /api/users` | `app.html` (`app.js`) |
| [G. Create user](#g-create-user) | `POST /api/users` | Swagger or curl |
| [H. Update user](#h-update-user) | `PATCH /api/users/{user_id}` | `app.html` Edit dialog |
| [I. Account deactivation](#i-account-deactivation) | `PATCH /api/users/{user_id}` with `is_active` | `app.html` Edit dialog (admin) |

### A. Registration

**Who starts it:** anyone, from Swagger or curl. There is no registration page in the frontend.

```mermaid
sequenceDiagram
    participant C as Swagger or curl
    participant R as routers/auth.py<br/>register()
    participant S as auth_service<br/>register_user()
    participant SEC as core/security.py
    participant REPO as user_repo + role_repo
    participant DB as PostgreSQL

    C->>R: POST /api/auth/register<br/>JSON: email, full_name, password
    Note over R: FastAPI checks the body<br/>with RegisterRequest (else 422)
    R->>S: register_user(db, data)
    S->>REPO: get_by_email: is it taken?
    REPO->>DB: SELECT users WHERE email
    S->>REPO: get_by_name("employee")
    REPO->>DB: SELECT roles WHERE name
    S->>SEC: hash_password(password)
    SEC-->>S: Argon2id hash string
    S->>REPO: add_user: INSERT + flush
    REPO->>DB: INSERT INTO users ... RETURNING id
    S->>REPO: add_user_role(user.id, role.id)
    S->>DB: COMMIT: user_roles row inserted, both rows saved
    S-->>R: the new User
    R-->>C: 201 Created + UserOut
```

**What happens:**

1. **Validation.** `RegisterRequest` (`app/schemas/auth.py`) lower-cases the email and trims the name.
   It requires a password of 12–128 characters that doesn't contain the part of the email before `@`,
   and it rejects any extra field such as `"role"`.
2. **Email check.** `register_user` asks `user_repo.get_by_email` whether the email is taken (409 if
   so).
3. **Role lookup.** It looks up the `employee` role by **name** (`role_repo.get_by_name`), because ids
   can differ between databases.
4. **Hashing.** It hashes the password with `hash_password`. **This is where the password is hashed:**
   in `auth_service.register_user`, before anything goes near the database. The plain password is never
   stored or logged.
5. **Insert the user.** `user_repo.add_user` adds the user and **flushes**: the `INSERT` runs inside the
   open transaction, and PostgreSQL hands back the new `id`.
6. **Insert the role link.** With that id, `add_user_role` adds the `user_roles` row. `db.commit()` saves
   both rows together, or neither.
7. **Re-read and answer.** `db.refresh(user)` re-reads the values the database filled in (`is_active`,
   `created_at`), and the route answers **201** with `UserOut`.

**What is stored:**

| Table | Row |
|---|---|
| `users` | `id` (generated), `email` (lower-case), `full_name`, `password_hash` (e.g. `$argon2id$v=19$m=65536,t=3,p=4$<salt>$<hash>`), `is_active = true` and `created_at` / `updated_at` (filled in by the database). `phone`, `job_title`, `department_id` and `last_login_at` are empty |
| `user_roles` | `(user_id, role_id of "employee")` |

Registering does **not** log you in. No tokens are created.

| If… | Result |
|---|---|
| Invalid email, short password, password contains the email's name, extra field | **422** |
| Email already registered | **409** `Email already registered`. Two sign-ups at the same instant are caught too: the UNIQUE constraint raises `IntegrityError`, the service rolls back, and the answer is 409 |

### B. Login

**Who starts it:** the **Sign in** button on `index.html`.

```mermaid
sequenceDiagram
    participant JS as auth.js
    participant R as routers/auth.py<br/>login()
    participant S as auth_service.login()
    participant SEC as core/security.py
    participant DB as PostgreSQL

    JS->>R: POST /api/auth/login<br/>form data: username, password
    R->>S: login(db, email, password)
    S->>DB: SELECT users WHERE email (user_repo.get_by_email)
    S->>SEC: verify_password(password, user.password_hash)
    SEC-->>S: True
    Note over S: account active?<br/>rehash if needed, set last_login_at
    S->>SEC: new_refresh_token()
    SEC-->>S: raw token + its SHA-256 hash
    S->>DB: COMMIT: UPDATE users (last_login_at),<br/>INSERT refresh_tokens (hash, expires in 7 days)
    S->>SEC: create_access_token(user.id)
    SEC-->>S: JWT, valid for 15 minutes
    S-->>R: access token + raw refresh token
    Note over R: set_refresh_cookie(response, raw)
    R-->>JS: 200 TokenOut + Set-Cookie: refresh_token
    Note over JS: location.replace("/app.html")
```

**What happens:**

1. **Send.** `auth.js` sends the email and password as **form data** (`URLSearchParams`), which is the
   format `OAuth2PasswordRequestForm` expects. The email travels in a field called `username`.
2. **Find and check.** `auth_service.login` finds the user by email and checks the password with Argon2id.
3. **Prepare the session.** If the account is active, it records `last_login_at` and creates a refresh
   token with `issue_refresh_token`. Only the token's **hash** goes into `refresh_tokens`.
4. **Save.** One `COMMIT` saves both changes.
5. **Create the access token.** `create_access_token` makes the JWT.
6. **Answer.** The route puts the raw refresh token in a cookie and returns
   `{"access_token": "…", "token_type": "bearer", "expires_in": 900}`.
7. **Move on.** `auth.js` opens `/app.html`. It doesn't keep the access token from the login response,
   because `app.html` starts by getting its own through a refresh (flow D).

**The two tokens:**

| | Access token | Refresh token |
|---|---|---|
| What it is | A JWT. Readable JSON (`sub` = user id, `type`, `iat`, `exp`, `jti`) plus a signature made with `JWT_SECRET_KEY` | A random 43-character string from `secrets.token_urlsafe(32)` |
| Lifetime | 15 minutes | 7 days, renewed at every refresh |
| Kept by the browser in | A variable in `api.js` (memory only) | The `refresh_token` cookie: HttpOnly, SameSite=Strict, `Path=/api/auth` |
| Sent | By `api.js`, as `Authorization: Bearer …` | By the browser, automatically, only to `/api/auth/…` |
| Stored on the server | Nothing. The signature proves it is genuine | Its SHA-256 hash, in `refresh_tokens` |
| Used for | Proving who you are on each protected request | Getting a new access token, and logging out |
| Can it be cancelled? | No, it stays valid until it expires. But every request re-checks that the user exists and is active | Yes, by setting `revoked_at` |

| If… | Result |
|---|---|
| Unknown email, wrong password, or a Google-only account (no password) | **401** `Invalid email or password`. It's the same message every time, and a dummy Argon2 check (`_DUMMY_HASH`) makes all three take the same time, so nobody can find out which emails exist |
| Correct password, but the account is deactivated | **403** `Account is deactivated`. `auth.js` shows "This account is deactivated." |

### C. Google login

**Who starts it:** the **Sign in with Google** link on `index.html`. It's a normal link, not `fetch()`,
because Google's page must fill the whole window.

```mermaid
sequenceDiagram
    participant B as Browser
    participant R as routers/google.py
    participant A as Authlib<br/>core/oauth.py
    participant G as Google
    participant S as oauth_service
    participant DB as PostgreSQL

    B->>R: GET /api/auth/oauth/google/login
    R->>A: authorize_redirect()
    Note over A: creates state, nonce and a PKCE verifier,<br/>keeps them in the oauth_session cookie
    A-->>B: 302 to Google (state, nonce, code_challenge)
    B->>G: the user chooses an account and signs in
    G-->>B: 302 to /callback?code=...&state=...
    B->>R: GET /api/auth/oauth/google/callback + oauth_session cookie
    R->>A: authorize_access_token()
    Note over A: state in the URL must match the cookie
    A->>G: code + PKCE verifier + client secret (server to server)
    G-->>A: ID token, signed by Google
    Note over A: checks signature, issuer, audience,<br/>expiry and nonce
    A-->>R: claims: sub, email, email_verified, name
    R->>S: sign_in_with_google(db, claims)
    S->>DB: find by sub, or link by verified email, or create
    S->>DB: COMMIT: UPDATE last_login_at, INSERT refresh_tokens
    S-->>R: raw refresh token
    R-->>B: 303 to /app.html + Set-Cookie: refresh_token
```

**What happens:**

1. **Start.** `google_login` asks Authlib to build Google's sign-in URL and redirect the browser there.
   Authlib remembers three secret values in the signed, 10-minute `oauth_session` cookie (made by
   `SessionMiddleware` in `main.py`).
2. **Sign in at Google.** The person signs in on Google's own page. **Our app never sees their Google
   password.**
3. **Come back.** Google sends the browser back to `/callback` with a one-time `code`.
   `authorize_access_token` checks `state`, exchanges the code (plus the PKCE verifier and our client
   secret) for tokens, and verifies the ID token.
4. **Match the person.** `oauth_service.sign_in_with_google` turns the claims into one of our users:

   | Case | What happens | Tables |
   |---|---|---|
   | Google `sub` already in `user_identities` | Use that user | SELECT `user_identities` |
   | Not linked yet, the email is verified and belongs to an existing user | Link the Google account to that user | INSERT `user_identities` |
   | Not linked, nobody has this email | Create an employee with `password_hash = NULL` and link them | INSERT `users`, `user_roles`, `user_identities` |

5. **Start our session.** It checks the account is active, records `last_login_at` and issues a refresh
   token, **exactly like a password login**. The browser goes to `/app.html`, which refreshes as usual
   (flow D).

**The four Google words, in plain language:**

| Word | Simple meaning | Analogy | Stops this attack | In our app |
|---|---|---|---|---|
| **state** | A random value made at the start that must come back unchanged | A cloakroom ticket: you only get the coat that matches your ticket | Someone tricking your browser into finishing *their* sign-in, so you end up in their account | Saved in `oauth_session`, compared by `authorize_access_token` |
| **PKCE** | We keep a secret *verifier* and send Google only its SHA-256 fingerprint (the *challenge*). To exchange the code we must show the verifier itself | Posting a locked box and keeping the key | A stolen `code` being exchanged by someone else | `"code_challenge_method": "S256"` in `core/oauth.py` |
| **nonce** | A random value Google copies into the ID token | Writing a reference number on the letter you're expecting | An old ID token being replayed | Checked by Authlib when it reads the ID token |
| **sub** | Google's permanent ID for the account. It never changes, even if the email does | A passport number, not a home address | Matching the wrong person after an email change | Stored in `user_identities.provider_subject` |

| If… | Result |
|---|---|
| Cancelled at Google, a bad `state`, a bad token, a network error | 303 to `/?error=google_failed` (the details go to the server log) |
| Not linked yet and `email_verified` isn't `true` | `/?error=unverified_email`. Nothing is saved |
| The account is deactivated | `/?error=deactivated` |
| Google settings missing in `.env` | `/login` answers **503**, `/callback` redirects to `/?error=google_unavailable` |

`auth.js` turns these codes into fixed messages and never prints text taken from the URL.

### D. Refresh token

**Who starts it:** `refreshAccessToken()` in `api.js`. It runs at three moments:

- when `index.html` loads (to skip the login form if you're still signed in),
- when `app.html` loads (memory is empty after every page load),
- whenever a request gets **401** (inside `api()`).

```mermaid
sequenceDiagram
    participant JS as api.js<br/>refreshAccessToken()
    participant R as routers/auth.py<br/>check_origin + refresh()
    participant S as auth_service.refresh()
    participant DB as PostgreSQL

    JS->>R: POST /api/auth/refresh<br/>the browser adds the cookie and Origin
    Note over R: check_origin: is the Origin allowed? (else 403)
    R->>S: refresh(db, raw cookie value)
    S->>DB: SELECT refresh_tokens WHERE token_hash = sha256(raw) FOR UPDATE
    Note over S: found? not revoked? not expired?<br/>user still active?
    S->>DB: COMMIT: UPDATE old row (revoked_at = now),<br/>INSERT new row
    S-->>R: new access token + new raw refresh token
    R-->>JS: 200 TokenOut + Set-Cookie (new value)
    Note over JS: accessToken = the new token, in memory
```

**What happens:**

1. **Send.** The browser sends the `refresh_token` cookie by itself. JavaScript can't read it (HttpOnly).
2. **Origin check.** `check_origin` refuses requests coming from other websites. This is a second lock,
   on top of SameSite=Strict, against CSRF (another site making your browser send requests).
3. **Find and lock.** `auth_service.refresh` hashes the cookie value and finds its row **with a lock**
   (`SELECT … FOR UPDATE`), so two requests can't use the same token at once.
4. **Rotate.** If the token is fine, the old row is marked used (`revoked_at = now`) and a new row is
   inserted. This **rotation** makes every refresh token single-use.
5. **Answer.** The new cookie value replaces the old one, with a fresh 7-day expiry, and `api.js` stores
   the new access token in memory.

**When an already-used refresh token comes back:**

```mermaid
sequenceDiagram
    participant X as Someone with an old cookie value
    participant S as auth_service.refresh()
    participant DB as PostgreSQL

    X->>S: POST /api/auth/refresh with a token that was already rotated
    S->>DB: SELECT ... FOR UPDATE finds the row, revoked_at is set
    Note over S: a used token came back, so assume it was stolen
    S->>DB: revoke_all_for_user: UPDATE every active row of this user, COMMIT
    S-->>X: 401 Refresh token reuse detected
```

The server can't tell the thief from the real user, so it ends **every** session of that user. Both
must log in again, and the thief's copy is now useless.

The `COMMIT` happens **before** raising the error. Raising first would make `get_db` throw away the
revocations.

| If… | Result |
|---|---|
| No cookie (after logout, in a private window, or after 7 unused days) | **401** `No refresh token`. This is normal on the login page |
| Unknown value | **401** `Invalid refresh token` |
| Already used | **401** `Refresh token reuse detected; please log in again`, and all of the user's sessions are revoked |
| Expired | **401** `Refresh token expired` |
| User deleted or deactivated | **401** `Credentials no longer valid`, and this row is revoked |
| Request from another website | **403** `Origin not allowed` |

### E. Logout

**Who starts it:** the **Log out** button in `app.html`.

```mermaid
sequenceDiagram
    actor U as User
    participant JS as app.js + api.js
    participant R as routers/auth.py<br/>check_origin + logout()
    participant S as auth_service.logout()
    participant DB as PostgreSQL

    U->>JS: clicks Log out
    Note over JS: logout(): accessToken = null
    JS->>R: POST /api/auth/logout (cookie + Origin)
    R->>S: logout(db, raw)
    S->>DB: SELECT ... FOR UPDATE by token_hash
    S->>DB: UPDATE revoked_at = now, COMMIT
    Note over R: clear_refresh_cookie(response)
    R-->>JS: 204 No Content, cookie deleted
    Note over JS: toLogin() opens index.html
```

**What happens to each token:**

| | What happens | Why |
|---|---|---|
| **Access token** | `logout()` in `api.js` sets it to `null` first, so this tab forgets it at once. A copy elsewhere (in Swagger or another tab) keeps working until it expires, at most 15 minutes later | A JWT can't be cancelled on the server. That's why its life is short |
| **Refresh token row** | Marked with `revoked_at`. It is **kept, not deleted** | So that if the value is ever replayed, flow D recognises it as reuse |
| **Refresh cookie** | Deleted. `clear_refresh_cookie` sends the same name and path with an expiry in the past | So the browser stops sending it |

The answer is always **204**, even without a cookie, so logging out twice does no harm. Back on
`index.html`, `auth.js` tries a refresh, gets **401 No refresh token** and keeps the login form on
screen, which is expected. Sessions in **other browsers** are not affected. Only this one ends.

### F. GET users

**Who starts it:** `loadUsers()` in `app.js`, after `/api/me`, but only if your permissions include
`users:read:all` or `users:read:dept`. The request travels exactly as in Chapter 4. What differs by role
is the decision in `user_service.list_visible_users`:

```mermaid
sequenceDiagram
    participant JS as app.js loadUsers()
    participant D as dependencies/auth.py
    participant S as user_service<br/>list_visible_users()
    participant DB as PostgreSQL

    JS->>D: GET /api/users (Bearer token)
    Note over D: logged in? needs users:read:all<br/>OR users:read:dept
    alt admin: has users:read:all
        D->>S: Principal
        S->>DB: SELECT users ORDER BY id
        S-->>JS: 200, everyone
    else manager: users:read:dept, department 1
        D->>S: Principal
        S->>DB: SELECT users WHERE department_id = 1
        S-->>JS: 200, only Engineering
    else employee: neither code
        D-->>JS: 403 You do not have permission to do this
    end
```

**How the department restriction is applied:**

- The department comes from **the caller's own row in the database** (`principal.user.department_id`),
  never from the request, so it can't be faked.
- A manager with **no** department gets an empty list. When something is unclear, the code refuses
  rather than allows ("fail closed").
- Viewing **one** user (`GET /api/users/{user_id}`) uses the same rule through `can_see`. A user
  outside your scope gives **404**, exactly like an id that doesn't exist.

**What the frontend does with the answer:**

- It labels the table "Everyone" (`users:read:all`) or "Your department".
- It adds an **Edit** button on every row except your own, if `editableFields(me)` isn't empty.
- An employee never sees the table, because `canListUsers` is false. Hiding it is only a convenience.
  The **403** from the server is the real protection.

### G. Create user

**Who starts it:** an admin, from Swagger. The People page has no "create" form.

```mermaid
sequenceDiagram
    participant C as Swagger (admin)
    participant D as dependencies/auth.py
    participant S as user_service.create_user()
    participant RS as role_service.resolve_roles()
    participant DB as PostgreSQL

    C->>D: POST /api/users + JSON (UserCreate)
    Note over D: logged in? has users:create? (else 401 or 403)
    D->>S: create_user(db, principal, data)
    Note over S: roles other than employee<br/>need roles:manage (else 403)
    S->>DB: SELECT users WHERE email (409 if taken)
    S->>RS: resolve_roles(names)
    RS->>DB: SELECT roles WHERE name IN (...) (400 if unknown)
    S->>DB: SELECT departments WHERE id (400 if missing)
    Note over S: hash_password(password)
    S->>DB: INSERT users ... RETURNING id (add_user + flush)
    S->>DB: DELETE + INSERT user_roles (set_user_roles)
    S->>DB: COMMIT
    S-->>C: 201 Created + UserOut
```

Example body:

```json
{
  "email": "priya@example.com",
  "full_name": "Priya Sharma",
  "password": "<at least 12 characters, not containing 'priya'>",
  "department_id": 1,
  "roles": ["employee"]
}
```

**What happens:**

1. **Permission.** The dependency requires `users:create`, which only admins hold in the seed data.
2. **Validation.** `UserCreate` is `RegisterRequest` plus `department_id` and `roles` (default
   `["employee"]`, 1 to 10 names). Anything wrong gives **422**.
3. **Escalation guard.** `create_user` runs this check **first, before any database write**: asking for
   any role other than `employee` requires `roles:manage`. This stops someone who may create users from
   creating an admin.
4. **Data checks.** The email must be unused (409), every role name must exist (400 `Unknown role(s): …`)
   and the department must exist (400).
5. **Save.** The password is hashed, `add_user` inserts and flushes to get the id, and
   `user_repo.set_user_roles` writes the role links. Everything is saved in one `COMMIT`.

**Assigning a role** happens in the same request, through the `roles` list. To change roles later,
there is a separate endpoint, `PUT /api/users/{user_id}/roles` (Chapter 6, example 5).

### H. Update user

**Who starts it:** the **Save** button in the Edit dialog of `app.html`.

```mermaid
sequenceDiagram
    participant JS as app.js Edit dialog
    participant D as dependencies/auth.py
    participant S as user_service.update_user()
    participant DB as PostgreSQL

    JS->>D: PATCH /api/users/7 + JSON with the changed fields only
    Note over D: logged in?<br/>users:update:all OR users:update:dept?
    D->>S: update_user(db, principal, 7, data)
    S->>DB: SELECT users WHERE id = 7
    Note over S: may you see this user? (else 404)<br/>is it yourself? (403)<br/>are these fields allowed? (403)<br/>does the department exist? (400)
    S->>DB: UPDATE users SET changed columns, updated_at, COMMIT
    S-->>JS: 200 UserOut
    Note over JS: closes the dialog, runs loadUsers() again
```

**What happens, in the order the code checks:**

1. **Frontend.** `openEditor` shows only the inputs your role may change. `collectChanges` sends only the
   fields that are allowed **and** actually changed, for example `{"job_title": "Lead Engineer"}`.
2. **Permission.** The dependency requires `users:update:all` (admin) or `users:update:dept` (manager).
3. **Schema.** `UserUpdate` accepts only `full_name`, `phone`, `job_title`, `department_id` and
   `is_active`. Any other field, such as `email` or `roles`, gives **422**.
4. **Scope.** `get_visible_user` loads the target and applies `can_see`. Outside your scope gives
   **404**.
5. **Not yourself.** Editing yourself here gives **403** `Use PATCH /api/me to edit your own profile`.
   This also stops an admin from deactivating themselves.
6. **Fields.** `editable_fields` returns `ADMIN_FIELDS` (all five) or `MANAGER_FIELDS` (`phone`,
   `job_title`, and only for users in your own department). Any field you sent outside that set gives
   **403** `You may not change: …`.
7. **Department.** If `department_id` changes, the new department must exist (**400**).
8. **Save.** The values are copied onto the user, and one `COMMIT` saves them. `updated_at` is set
   automatically.

| Ravi (manager, Engineering) sends… | To | Result |
|---|---|---|
| `{"job_title": "Lead Engineer"}` | Neha (Engineering) | **200** |
| `{"is_active": false}` | Neha | **403** `You may not change: is_active` |
| `{"job_title": "…"}` | Sara (Sales) | **404** `User not found` |
| `{"job_title": "…"}` | himself | **403** `Use PATCH /api/me to edit your own profile` |

### I. Account deactivation

**Who starts it:** an admin unticks **Active** in the Edit dialog and clicks **Save**. Only admins see
that box, because `is_active` is only in `ADMIN_FIELDS`. The request is flow H with
`{"is_active": false}`. What matters is how the deactivated person is then **stopped**:

```mermaid
sequenceDiagram
    actor A as Admin
    actor N as Neha's browser
    participant API as FastAPI
    participant DB as PostgreSQL

    A->>API: PATCH /api/users/7 with is_active false
    API->>DB: UPDATE users SET is_active = false, COMMIT
    API-->>A: 200, the row now shows Deactivated
    N->>API: her next request, with a still-valid access token
    Note over API: get_current_user reloads Neha<br/>and sees is_active = false
    API-->>N: 401 Credentials no longer valid
    N->>API: api.js tries POST /api/auth/refresh
    Note over API: auth_service.refresh sees an inactive user,<br/>revokes this refresh row, COMMIT
    API-->>N: 401, and app.js sends her to the login page
    N->>API: she tries to log in again
    API-->>N: 403 Account is deactivated
```

**Why this works at once:** the access token contains no roles, permissions or active flag. It only
says *who* you are. `get_current_user` reloads the user from the database on **every** request, so the
change counts from the very next request, even though her JWT is still valid.

**Good to know:**

- The page Neha already has open stays on screen until her next request.
- Her refresh tokens in other browsers aren't revoked at the moment of deactivation. Each one is
  refused, and revoked, the first time it is used.
- Google sign-in for her ends at `/?error=deactivated`.
- There is **no DELETE endpoint**. Deactivating keeps her history, and an admin can reactivate her by
  sending `{"is_active": true}`.
- A manager who tries this gets **403** `You may not change: is_active`.

---

## 6. Authorization made simple

### 6.1 The six questions

Think of boarding a plane. The gate staff ask, in order: (1) do you have a boarding pass, (2) is it
still valid, (3) does your ticket allow this lounge, (4) is this your gate, (5) is your luggage allowed,
and (6) if so, board. The app asks the same kind of questions, always in this order:

| # | Question | Answered by | If the answer is "no" |
|:-:|---|---|---|
| 1 | Is the user logged in? | `oauth2_scheme` + `get_current_user`, using `decode_access_token` | **401** `Not authenticated` / `Invalid token` / `Token expired` |
| 2 | Is the account active? | `get_current_user` reloads the user and checks `is_active`, on every request | **401** `Credentials no longer valid` (at login: **403** `Account is deactivated`) |
| 3 | Does the user have the required permission? | `require_any_permission(...)` → `get_principal` → `Principal.has_any` | **403** `You do not have permission to do this` |
| 4 | Is the record within the user's scope (all users, or their department)? | `can_see` / `list_visible_users` in `user_service.py` | **404** `User not found` (a list just leaves those users out) |
| 5 | May the user change these fields or roles? | `editable_fields`, the self-edit rules, the escalation guard in `create_user`, and the schemas (`extra="forbid"`) | **403** `You may not change: …` (an unknown field gives **422**) |
| 6 | Can the operation proceed? | The service checks the data (department, role names, email), then saves and commits | **400** / **409** if the data is wrong, otherwise **200** or **201** |

Questions 1–3 are **dependencies**: they run before the route body. Questions 4–6 run **inside the
service**. Questions 4 and 5 only apply to endpoints that target a particular user or assign roles.

```mermaid
flowchart TD
    START(["Request arrives"]) --> Q1{"1 · Valid access token?"}
    Q1 -- no --> E1["401"]
    Q1 -- yes --> Q2{"2 · Account still active?"}
    Q2 -- no --> E2["401 Credentials no longer valid"]
    Q2 -- yes --> Q3{"3 · Holds a permission<br/>this endpoint needs?"}
    Q3 -- no --> E3["403 You do not have permission"]
    Q3 -- yes --> Q4{"4 · Target user inside your scope?<br/>everyone, or your department"}
    Q4 -- no --> E4["404 User not found"]
    Q4 -- yes --> Q5{"5 · Allowed to change<br/>these fields or roles?"}
    Q5 -- no --> E5["403 You may not change: ..."]
    Q5 -- yes --> OK(["6 · Proceed: save, COMMIT, 200 or 201"])
```

Each diamond is a question. "yes" moves down to the next question. "no" stops the request at once with
the status code shown, and nothing is saved.

### 6.2 What each role can do

| Action | Endpoint | employee | manager | admin |
|---|---|:-:|:-:|:-:|
| See own profile | `GET /api/me` | ✓ | ✓ | ✓ |
| Change own name or phone | `PATCH /api/me` | ✓ | ✓ | ✓ |
| List users | `GET /api/users` | 403 | own department | everyone |
| View one user | `GET /api/users/{user_id}` | 403 | own department, else 404 | anyone |
| Edit another user | `PATCH /api/users/{user_id}` | 403 | `phone`, `job_title`, own department only | all five fields |
| Create a user | `POST /api/users` | 403 | 403 | ✓ |
| List or assign roles | `GET /api/roles`, `PUT /api/users/{user_id}/roles` | 403 | 403 | ✓ (but not their own roles) |

### 6.3 Practical examples

**1. Neha (employee) tries to view all employees.** `GET /api/users`

Questions 1 and 2 pass. At question 3, the endpoint needs `users:read:all` or `users:read:dept`, and
Neha only has `profile:update`, so the answer is **403** `You do not have permission to do this`.
It's 403 because the server knows exactly who she is; she just isn't allowed. In the real UI she never
sees the People table, because `app.js` checks her permissions first.

**2. Ravi (manager, Engineering) tries to open Sara's record in Sales.** `GET /api/users/{Sara's id}`

Question 3 passes, because he has `users:read:dept`. At question 4, `get_visible_user` finds that
`can_see` is false, so the answer is **404** `User not found`. It's 404, not 403, because a 403 would
tell him that the id exists. The 404 looks exactly like an id that doesn't exist. In his People list,
Sara is simply not there.

**3. Ravi tries to give someone the admin role.**

- `PUT /api/users/{user_id}/roles` with `{"roles": ["admin"]}`: this endpoint requires `roles:manage`,
  so he gets **403** at question 3.
- `POST /api/users` with `"roles": ["admin"]`: this requires `users:create`, which managers don't have,
  so again **403** at question 3.
- Even a role that **had** `users:create` but not `roles:manage` would be stopped. `create_user` would
  answer **403** `Assigning roles requires roles:manage`. The test
  `test_users_create_cannot_be_used_to_make_an_admin` proves this with a temporary role.

**4. Neha tries to change her own role.**

- `PATCH /api/me` with `{"roles": ["admin"]}`: `MeUpdate` has no `roles` field and forbids extras, so
  she gets **422**.
- `PUT /api/users/{her id}/roles`: she lacks `roles:manage`, so **403**.
- Even an admin can't do this. `role_service.set_user_roles` refuses with **403**
  `You cannot change your own roles`.

**5. The admin makes Neha a manager.** `PUT /api/users/7/roles` with `{"roles": ["manager"]}`

1. Questions 1–3 pass (the admin has `roles:manage`).
2. `role_service.set_user_roles` checks that user 7 exists (else **404**) and isn't the admin
   themselves (else **403**).
3. It removes duplicate names and checks that every role exists (`resolve_roles`, **400** if not).
4. `user_repo.set_user_roles` **replaces** her roles: `DELETE` her `user_roles` rows, then `INSERT` the
   new ones. Then it commits.
5. The answer is **200** `{"user_id": 7, "roles": ["manager"]}`.

Her new permissions apply from her **very next request**, because `get_principal` reads permissions
from the database every time. They are never stored in the token. Her page shows the change the next
time `app.html` loads.

### 6.4 401, 403 or 404?

| Code | Meaning in this app | Examples |
|---|---|---|
| **401 Unauthorized** | "We don't know who you are, or not any more." | No token, a bad or expired token, a deactivated user, a wrong password, a missing or used refresh token |
| **403 Forbidden** | "We know who you are, but you may not do this." | Missing permission, a forbidden field, editing yourself through `/api/users`, changing your own roles, correct password on a deactivated account, a request from another website |
| **404 Not Found** | "It doesn't exist, **or** you aren't allowed to know it exists." | Another department's user, or an id that doesn't exist. Both give the same answer |

---

## 7. The database

### 7.1 The tables and how they connect

```mermaid
erDiagram
    departments |o--o{ users : "department_id"
    users ||--o{ user_roles : "user_id"
    roles ||--o{ user_roles : "role_id"
    roles ||--o{ role_permissions : "role_id"
    permissions ||--o{ role_permissions : "permission_id"
    users ||--o{ refresh_tokens : "user_id"
    users ||--o{ user_identities : "user_id"

    departments {
        int id PK
        varchar name UK
    }
    users {
        bigint id PK
        varchar email UK "always lower-case"
        varchar password_hash "NULL for Google-only users"
        varchar full_name
        varchar job_title
        int department_id FK
        bool is_active
    }
    roles {
        int id PK
        varchar name UK
    }
    permissions {
        int id PK
        varchar code UK
    }
    user_roles {
        bigint user_id PK, FK
        int role_id PK, FK
    }
    role_permissions {
        int role_id PK, FK
        int permission_id PK, FK
    }
    refresh_tokens {
        bigint id PK
        bigint user_id FK
        char token_hash UK "SHA-256, 64 characters"
        timestamptz expires_at
        timestamptz revoked_at "empty = still active"
    }
    user_identities {
        bigint id PK
        bigint user_id FK
        varchar provider "google"
        varchar provider_subject "Google sub"
    }
```

**How to read it:**

- Each box is a table. Only the important columns are shown; the full list is in `app/models/`.
- `PK` is the primary key (the row's unique id), `FK` a foreign key, `UK` a unique column.
- A line joins two tables. `||--o{` means "one to many": one user has many refresh tokens.
- `|o--o{` means "zero or one to many": a user belongs to **at most one** department, or none.

| Table | What it stores | Why it exists | Example row |
|---|---|---|---|
| `departments` | Department names | Users belong to one, and managers' scope depends on it | `(1, Engineering)` |
| `users` | One row per person | The accounts themselves | `(7, neha@example.com, $argon2id$…, Neha, …, department_id 1, is_active true)` |
| `roles` | `admin`, `manager`, `employee` | Named bundles of permissions | `(2, manager, …)` |
| `permissions` | 7 permission codes | The rights the code actually checks | `(2, users:read:dept, …)` |
| `user_roles` | Which user has which role | Links users and roles (a "link table") | `(7, 3)`: user 7 has role 3 |
| `role_permissions` | Which role grants which permission | Links roles and permissions | `(2, 2)`: role 2 grants permission 2 |
| `refresh_tokens` | One row per login session | Sessions that can be rotated and revoked | `(…, user 7, 3f9a…, expires_at, revoked_at NULL)` |
| `user_identities` | Google accounts linked to users | To recognise a Google account by its permanent `sub` | `(…, user 9, google, 1098…, email)` |

There is a ninth table, `alembic_version`. It belongs to Alembic and holds the id of the latest
migration that has been applied.

### 7.2 Foreign keys, simply

A **foreign key** is a column that holds the id of a row in **another** table, like a customer number
written on an order slip. PostgreSQL refuses a number that doesn't exist, so the database can never
point at a missing row.

Each foreign key also has an **ON DELETE** rule. It says what happens to these rows if the row they
point at is deleted:

| Foreign key | Points to | ON DELETE | Meaning |
|---|---|---|---|
| `users.department_id` | `departments.id` | SET NULL | Delete a department, and its users keep their accounts with no department |
| `user_roles.user_id` | `users.id` | CASCADE | Delete a user, and their role links go too |
| `user_roles.role_id` | `roles.id` | RESTRICT | A role that someone still has **can't** be deleted |
| `role_permissions.role_id`, `.permission_id` | `roles.id`, `permissions.id` | CASCADE | The links disappear with the role or permission |
| `refresh_tokens.user_id` | `users.id` | CASCADE | A user's sessions go with them |
| `user_identities.user_id` | `users.id` | CASCADE | A user's Google links go with them |

The app itself never deletes users (there is no DELETE endpoint), so these rules matter when rows are
deleted by hand. The `hr_role` fixture in `tests/test_authorization.py` shows two of them at work: it
must delete the `user_roles` rows first, because RESTRICT refuses to delete a role still in use, and the
role's `role_permissions` rows then disappear by CASCADE.

### 7.3 How the connections are used

- **Users ↔ roles: many-to-many, through `user_roles`.** One user could have several roles, and one
  role belongs to many users. The primary key is `(user_id, role_id)`, so the same pair can't appear
  twice.
- **Roles ↔ permissions: many-to-many, through `role_permissions`.** These rows come only from the seed
  migration. No endpoint changes them.
- **From a user to their permissions.** Walk the links: `users` → `user_roles` → `role_permissions` →
  `permissions`. That is exactly the query in `user_repo.get_permission_codes`, which runs on every
  permission-protected request:

  ```sql
  SELECT DISTINCT permissions.code
  FROM permissions
  JOIN role_permissions ON role_permissions.permission_id = permissions.id
  JOIN user_roles       ON user_roles.role_id = role_permissions.role_id
  WHERE user_roles.user_id = :user_id
  ORDER BY permissions.code;
  ```

- **Users → departments: `users.department_id`.** It's optional (it can be empty). The manager scope
  rule compares the caller's `department_id` with the target's.
- **Sessions → users: `refresh_tokens.user_id`.** One user can have many sessions, one per browser or
  device.
- **Google identities → users: `user_identities.user_id`.** The UNIQUE rule on
  `(provider, provider_subject)` means one Google account belongs to exactly one user.

The models don't use SQLAlchemy's `relationship()` feature. Every join is written out in the
repositories, so you can always see which tables a query touches.

### 7.4 Which database operations each action performs

| Application action | Database operations (real tables) | Different from the simple version? |
|---|---|---|
| Register | SELECT `users` (email taken?), SELECT `roles` (employee), **INSERT** `users`, **INSERT** `user_roles`, then SELECT `users` (re-read) | Two INSERTs in one transaction |
| Login | SELECT `users`, **UPDATE** `users` (`last_login_at`, and `password_hash` if it needs rehashing), **INSERT** `refresh_tokens` | Not just a SELECT: it also creates a session row |
| Fetch profile (`GET /api/me`) | SELECT `users`, SELECT role names (`roles` + `user_roles`), SELECT permission codes (the 4-table join) | |
| Fetch users (`GET /api/users`) | SELECT `users` (the caller), SELECT permission codes, SELECT `users` (everyone, or `WHERE department_id = …`) | |
| Create user | SELECT `users`, `roles`, `departments`, **INSERT** `users`, **DELETE** + **INSERT** `user_roles` | The DELETE removes nothing for a new user. It's there because `set_user_roles` always replaces |
| Update user | SELECT `users` (caller and target), maybe SELECT `departments`, **UPDATE** `users` (only the changed columns + `updated_at`) | |
| Change role | SELECT `users`, SELECT `roles`, **DELETE** `user_roles WHERE user_id = …`, **INSERT** `user_roles` | **Never an UPDATE.** The links are replaced |
| Refresh token | SELECT `refresh_tokens … FOR UPDATE`, SELECT `users`, **UPDATE** the old row (`revoked_at`), **INSERT** a new row | On reuse: one UPDATE that revokes **all** of the user's active rows |
| Logout | SELECT `refresh_tokens … FOR UPDATE`, **UPDATE** `revoked_at` | **Not a DELETE.** The row is kept |
| Deactivate user | **UPDATE** `users SET is_active = false` | Sessions aren't touched. They are refused when next used |
| Google sign-in | SELECT `user_identities`; for a new link also SELECT `users` (and SELECT `roles`, **INSERT** `users` + `user_roles` for a new person) and **INSERT** `user_identities`; then **UPDATE** `users`, **INSERT** `refresh_tokens` | |

The exact SQL behind each repository function is in §7.6. The same functions organised **by model**, with
the SQLAlchemy method each one calls and the moment it runs, are in `ARCHITECTURE_DEEP_DIVE.md` §9.3.

### 7.5 When is data saved? `flush`, `commit` and `rollback`

Think of the database session as a **draft in pencil**:

| Command | Analogy | What really happens | Where it's used |
|---|---|---|---|
| `db.add(obj)` | Writing on your draft | The object is remembered. No SQL is sent yet | Every repository `add…` function |
| `db.flush()` | Showing the draft to PostgreSQL, still in pencil | The pending SQL is sent inside the open transaction. Other connections can't see it yet, but you get results back, such as the new `id` | Only in `user_repo.add_user`, to get `user.id` before inserting the role link |
| `db.commit()` | Signing it in ink | Everything pending is sent and made **permanent** and visible to everyone | In the services: `register_user`, `login`, `refresh`, `logout`, `update_me`, `update_user`, `create_user`, `set_user_roles`, `sign_in_with_google` |
| `db.rollback()` | Rubbing the draft out | Everything since the last commit is cancelled | In `register_user` and `create_user` when the email turns out to be taken. It also happens automatically when a request fails before its commit, because `get_db` closes the session |

**Why it matters:** in registration, the `users` row and the `user_roles` row are committed together.
If anything fails in between, both are cancelled, so there can never be a user without a role.

### 7.6 The SQL behind each repository function

SQLAlchemy builds these statements. Values are always sent as separate parameters (`:email`), never
pasted into the SQL text.

| Function | SQL (simplified) |
|---|---|
| `user_repo.get_by_email` | `SELECT … FROM users WHERE email = :email` |
| `user_repo.get_by_id`, `get_current_user` (`db.get`) | `SELECT … FROM users WHERE id = :id`. It is skipped if this user is already loaded in the session |
| `user_repo.get_role_names` | `SELECT roles.name FROM roles JOIN user_roles ON user_roles.role_id = roles.id WHERE user_roles.user_id = :id ORDER BY roles.name` |
| `user_repo.get_permission_codes` | The 4-table join shown in §7.3 |
| `user_repo.list_users` / `list_users_in_department` | `SELECT … FROM users [WHERE department_id = :d] ORDER BY id` |
| `user_repo.add_user` | `INSERT INTO users (…) VALUES (…) RETURNING id` (sent by the flush) |
| `user_repo.add_user_role` | `INSERT INTO user_roles (user_id, role_id) VALUES (…)` (sent at the next flush or commit) |
| `user_repo.set_user_roles` | `DELETE FROM user_roles WHERE user_id = :id`, then `INSERT INTO user_roles …` for each role |
| `role_repo.get_by_name` / `get_by_names` | `SELECT … FROM roles WHERE name = :n` / `WHERE name IN (…)` |
| `role_repo.list_role_permissions` | `SELECT roles.name, roles.description, permissions.code FROM roles LEFT OUTER JOIN role_permissions … LEFT OUTER JOIN permissions … ORDER BY roles.name, permissions.code` |
| `token_repo.add` | `INSERT INTO refresh_tokens (user_id, token_hash, expires_at) VALUES (…)` |
| `token_repo.get_by_hash_for_update` | `SELECT … FROM refresh_tokens WHERE token_hash = :h FOR UPDATE` |
| `token_repo.revoke_all_for_user` | `UPDATE refresh_tokens SET revoked_at = :when WHERE user_id = :uid AND revoked_at IS NULL` |
| `identity_repo.get` / `add` | `SELECT … FROM user_identities WHERE provider = :p AND provider_subject = :s` / `INSERT INTO user_identities …` |
| `department_repo.get_by_id` | `SELECT … FROM departments WHERE id = :id` |
| Changing attributes, then `commit()` (`login`, `refresh`, `logout`, `update_me`, `update_user`, `sign_in_with_google`) | `UPDATE <table> SET <only the changed columns> WHERE id = :id`. For `users`, `updated_at = now()` is added automatically |
| `health` | `SELECT 1` |

---

## 8. One real example from start to finish

**The story:** the admin logs in and opens the People page. They create a new employee, Priya, in
Engineering, and give her the manager role. Then Priya logs in herself.

```mermaid
sequenceDiagram
    actor A as Admin
    actor P as Priya
    participant FE as Browser pages
    participant API as FastAPI
    participant DB as PostgreSQL

    A->>FE: 1 · signs in on index.html
    FE->>API: POST /api/auth/login
    API->>DB: check password, save a session
    A->>FE: 2 · app.html opens
    FE->>API: POST /api/auth/refresh, GET /api/me, GET /api/users
    API->>DB: rotate session, read profile, read all users
    A->>API: 3 · Swagger: POST /api/users (Priya, employee)
    API->>DB: INSERT users + user_roles
    A->>API: 4 · Swagger: PUT /api/users/12/roles (manager)
    API->>DB: DELETE + INSERT user_roles
    P->>FE: 5 · signs in on index.html
    FE->>API: login, refresh, GET /api/me, GET /api/users
    API->>DB: her new permissions, her department only
```

Priya gets id 12 in this example.

### Step 1 — The admin logs in

- **Frontend:** `index.html` loads `auth.js`. First, `auth.js` tries `refreshAccessToken()`. There is no
  cookie yet, so `POST /api/auth/refresh` answers **401 No refresh token** and the form stays on
  screen. The admin types their email and password and clicks **Sign in**.
- **Endpoint:** `POST /api/auth/login` (form data).
- **Python:** route `login()` → `auth_service.login()` → `user_repo.get_by_email` →
  `verify_password` → `needs_rehash` → `issue_refresh_token` (`new_refresh_token`, `token_repo.add`) →
  `db.commit()` → `create_access_token` → `set_refresh_cookie`.
- **Checks:** the password matches the Argon2id hash, and the account is active.
- **Tables:** SELECT `users`, UPDATE `users` (`last_login_at`), INSERT `refresh_tokens`.
- **Response:** **200** `TokenOut` + `Set-Cookie: refresh_token`. `auth.js` opens `/app.html`.

### Step 2 — The People page opens

`app.js` `main()` makes three calls, one after another:

| Call | Python | Checks | Tables | Response |
|---|---|---|---|---|
| `POST /api/auth/refresh` (from `refreshAccessToken`) | `check_origin` → `auth_service.refresh` → `token_repo.get_by_hash_for_update` → `user_repo.get_by_id` → `issue_refresh_token` → commit → `create_access_token` | Origin allowed, token found, not used, not expired, user active | `refresh_tokens` SELECT FOR UPDATE, UPDATE, INSERT; `users` SELECT | **200**, a new access token (kept in `api.js`) + a new cookie |
| `GET /api/me` (from `main`) | `read_me` → `get_current_user` → `user_service.build_me` → `get_role_names`, `get_permission_codes` | Logged in and active | `users`; `roles` + `user_roles`; the permission join | **200** `MeOut`: `roles ["admin"]` and five permissions |
| `GET /api/users` (from `loadUsers`) | `list_users` → `get_current_user` → `get_principal` → checker → `list_visible_users` → `user_repo.list_users` | Logged in, active, `users:read:all` | `users` (caller), the permission join, `users` (all) | **200**, every user. The table is labelled "Everyone" and has Edit buttons |

### Step 3 — The admin creates Priya

The People page has no "create" form, so the admin uses Swagger.

- **Frontend:** `http://127.0.0.1:8000/docs`. The admin clicks **Authorize** and enters their email and
  password. Swagger sends `POST /api/auth/login` (the `tokenUrl` of `oauth2_scheme`) and keeps the access
  token it gets back.
- **Endpoint:** `POST /api/users` with the JSON body shown in flow G: Priya, department 1,
  `"roles": ["employee"]`.
- **Python:** route `create_user()` → dependencies `get_current_user` → `get_principal` →
  `require_any_permission("users:create")` → `user_service.create_user` → escalation guard (only
  `employee`, so fine) → `user_repo.get_by_email` → `role_service.resolve_roles` (`role_repo.get_by_names`)
  → `department_repo.get_by_id(1)` → `hash_password` → `user_repo.add_user` (flush, id 12) →
  `user_repo.set_user_roles` → `db.commit()` → `db.refresh(user)`.
- **Checks:** logged in, active, `users:create`, no escalation, email free, role exists, department
  exists.
- **Tables:** SELECT `users`, `roles`, `departments`; INSERT `users`; DELETE + INSERT `user_roles`.
- **Response:** **201** `UserOut`: `{"id": 12, "email": "priya@example.com", "full_name": "Priya Sharma",
  "department_id": 1, "is_active": true, "last_login_at": null, …}`.

Priya appears in the admin's People table the next time `app.html` loads, because the table is only
fetched when the page opens and after a **Save**.

### Step 4 — The admin assigns Priya the manager role

- **Endpoint:** `PUT /api/users/12/roles` with `{"roles": ["manager"]}`, from Swagger.
- **Python:** route `set_user_roles()` → `manage_roles` (that is, `require_any_permission("roles:manage")`)
  → `role_service.set_user_roles` → `user_repo.get_by_id(12)` → not yourself → `resolve_roles` →
  `user_repo.set_user_roles` → `db.commit()`.
- **Checks:** logged in, active, `roles:manage`, user 12 exists, user 12 isn't the admin, `manager`
  exists.
- **Tables:** SELECT `users`, `roles`; DELETE `user_roles WHERE user_id = 12`; INSERT `user_roles`
  `(12, <manager's id>)`.
- **Response:** **200** `{"user_id": 12, "roles": ["manager"]}`.

If you skip this step, Priya stays a plain employee. In step 5 she would see her profile only, with no
People table.

### Step 5 — Priya logs in

- **Frontend:** on `index.html`, Priya signs in. The same functions as step 1 run. `verify_password`
  compares her password with the hash created in step 3. **Tables:** SELECT and UPDATE `users`, INSERT
  `refresh_tokens`. **Response:** **200** + cookie, then `/app.html`.
- **`app.html`:** `main()` repeats step 2 for her:
  - **Refresh:** her first session row is rotated.
  - **`GET /api/me`:** returns `roles ["manager"]` and the permissions `profile:update`,
    `users:read:dept`, `users:update:dept`. These are read fresh from the join, so step 4 is already in
    effect.
  - **Table:** `canListUsers` is true, so `loadUsers` calls `GET /api/users`. `list_visible_users` sees
    `users:read:dept` and department 1, and `user_repo.list_users_in_department(db, 1)` returns only
    Engineering.
- **What she sees:** the table "Your department", with **Edit** on everyone except herself. The dialog
  offers only Phone and Job title (`MANAGER_FIELDS`).

### The whole story in one table

| Step | Frontend file | Endpoint | Main Python functions | Authorization | Tables | Response |
|:-:|---|---|---|---|---|---|
| 1 | `auth.js` | `POST /api/auth/login` | `auth_service.login` | Password + active | `users`, `refresh_tokens` | 200 + cookie |
| 2 | `app.js` → `api.js` | `POST /api/auth/refresh`, `GET /api/me`, `GET /api/users` | `refresh`, `build_me`, `list_visible_users` | Active + `users:read:all` | `refresh_tokens`, `users`, `user_roles`, `roles`, `role_permissions`, `permissions` | 200 ×3 |
| 3 | Swagger | `POST /api/users` | `user_service.create_user` | `users:create` + escalation guard | `users`, `roles`, `departments`, `user_roles` | 201 |
| 4 | Swagger | `PUT /api/users/12/roles` | `role_service.set_user_roles` | `roles:manage` + not yourself | `users`, `roles`, `user_roles` | 200 |
| 5 | `auth.js`, then `app.js` | login, refresh, `/api/me`, `/api/users` | `login`, `refresh`, `build_me`, `list_users_in_department` | `users:read:dept` + same department | as in steps 1 and 2 | 200, Engineering only |

---

## 9. Draw it and explain it

### 9.1 On a whiteboard

Draw six boxes from top to bottom and connect them with arrows: **Browser (pages + `api.js`)** →
**FastAPI routes** → **Dependencies: who are you, may you?** → **Services: rules** →
**Repositories + SQLAlchemy** → **PostgreSQL**. Put **Google** to the side, with one arrow from the
browser and one into FastAPI. Then add three labels:

1. On the arrow into FastAPI: **"Bearer access token (15 min, memory) or refresh cookie (7 days,
   HttpOnly)"**.
2. Next to Dependencies: **"401 / 403"**. Next to Services: **"404 / 403 / 400 / 409"**.
3. Next to PostgreSQL: **"8 tables; permissions = user → user_roles → role_permissions →
   permissions"**.

### 9.2 In an interview, in about a minute

> "Auth POC is a FastAPI application with a vanilla JavaScript frontend served from the same origin, and
> PostgreSQL through SQLAlchemy. Requests go from a route, through FastAPI dependencies that
> authenticate the caller from a 15-minute JWT and load their permissions, to a service layer that
> applies department and field rules, and then to repositories that run the queries.
>
> Login checks an Argon2id hash and issues two tokens. The access token lives only in JavaScript memory.
> The refresh token is an HttpOnly, SameSite=Strict cookie whose SHA-256 hash is stored in the database,
> rotated on every use, with reuse detection that revokes all of a user's sessions.
>
> Roles map to permission codes in the database, and access is decided from the caller's codes, never
> their role name. Out-of-scope
> records return 404 so their existence isn't revealed. Deactivation takes effect on the next request,
> because every request reloads the user.
>
> Google sign-in uses OpenID Connect with PKCE, state and nonce through Authlib. It matches accounts by
> Google's `sub`, links only verified emails, and then issues the same session as a password login."

### 9.3 Check yourself

| Can you…? | Where it's covered |
|---|---|
| Draw the architecture and explain each arrow | §1.4, §9.1 |
| Say what each component does | Chapter 2 |
| Name the file that handles login, JWTs, permissions, queries | §3.2, §3.3 |
| Follow a request from the browser to the database and back | Chapter 4 |
| Explain registration, login, Google, refresh and logout | §5A–§5E |
| Explain how GET, POST and PATCH run | §5F–§5H |
| Say where authentication and authorization happen | §1.5, Chapter 6 |
| List the Python functions run by an operation | Chapter 8 |
| Say when PostgreSQL is read or changed | §7.4–§7.6 |

