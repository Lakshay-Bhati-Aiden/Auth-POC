# Auth POC — Architecture Deep Dive: data flow, tokens and authorization

> This guide follows **how data travels** through Auth POC: which file calls which, what data passes
> between them, and in **what format**. Its highest priority is the full life of the access token and
> the refresh token. Every file, function, endpoint and table name is taken from the repository. Where
> the code doesn't do something, the guide says so.
>
> - New to the project? Read `ARCHITECTURE_AND_EXECUTION_FLOW.md` first. It gives the simpler overview
>   that this guide builds on.
> - For line-by-line function explanations, see `AUTH_POC_COMPLETE_GUIDE.md` §12. For why each security
>   choice was made, see `SECURITY_DESIGN.md`.
>
> **Diagrams** are Mermaid. They render on GitHub. In VS Code, install the *Markdown Preview Mermaid
> Support* extension and press `Ctrl+Shift+V`.

## Contents

Read the chapters in order; each one builds on the ones before it.

| Chapter | Topic |
|:-:|---|
| [1](#1-the-big-picture-and-the-shapes-data-takes) | The big picture, and the shapes data takes |
| [2](#2-which-file-talks-to-which-and-what-they-pass) | File-to-file map, the data passed between files, one request's lifecycle |
| [3](#3-registration-and-password-login) | Registration and password login, with function cards |
| [4](#4-the-access-token-from-creation-to-rejection) | The access token, from creation to rejection |
| [5](#5-the-refresh-token-and-both-tokens-together) | The refresh token: storage, rotation, reuse detection, automatic refresh across tabs |
| [6](#6-sign-in-with-google-oauth-20--openid-connect) | Google OAuth / OpenID Connect |
| [7](#7-authorization-roles-departments-fields-and-escalation) | Authorization: roles, departments, fields, privilege escalation |
| [8](#8-crud-how-each-operation-travels-and-touches-the-database) | CRUD: GET users, GET profile, POST, PATCH, deactivate, logout |
| [9](#9-the-database-table-by-table) | Database tables and session records |
| [10](#10-the-whole-story-from-start-to-finish) | One complete story from start to finish |

---

## 1. The big picture, and the shapes data takes

### 1.1 The whole application on one page

```mermaid
flowchart TB
    U(["User"])
    subgraph BROWSER["BROWSER"]
        PAGES["HTML + CSS<br/>index.html, app.html, style.css"]
        JS["Page scripts<br/>auth.js (login page)<br/>app.js (app page)"]
        API["api.js<br/>holds the ACCESS token in memory<br/>refreshAccessToken() · api() · logout()"]
        JAR[("Cookie jar<br/>REFRESH token<br/>HttpOnly, SameSite=Strict")]
    end
    subgraph SERVER["PYTHON SERVER  ·  Uvicorn runs app/main.py"]
        MW["FastAPI app · app/main.py<br/>SessionMiddleware · 422 handler<br/>include_router × 6 · StaticFiles"]
        RT["Routers · app/routers/*.py<br/>one function per endpoint"]
        SCH["Schemas · app/schemas/*.py<br/>Pydantic: check input, filter output"]
        DEP["Dependencies · app/dependencies/<br/>get_current_user = AUTHENTICATION<br/>require_any_permission = AUTHORIZATION<br/>check_origin · get_db"]
        SVC["Services · app/services/*.py<br/>business + security rules, commit"]
        SEC["core/security.py<br/>Argon2id · JWT HS256 · SHA-256<br/>creates both tokens"]
        REPO["Repositories + models<br/>app/repositories/ · app/models/"]
        ORM["SQLAlchemy Session<br/>app/db/session.py"]
    end
    DB[("PostgreSQL · db_auth<br/>users, roles, permissions …<br/>refresh_tokens = token HASHES")]
    G["Google<br/>accounts.google.com"]

    U <-->|"1"| PAGES
    PAGES <-->|"2"| JS
    JS <-->|"3"| API
    API <-->|"4 · HTTP"| MW
    JAR <-.->|"Cookie / Set-Cookie headers"| MW
    MW <-->|"5"| RT
    RT <-->|"6"| SCH
    RT <-->|"7"| DEP
    RT <-->|"8"| SVC
    SVC <-->|"9"| REPO
    DEP <-.-> REPO
    REPO <-->|"10"| ORM
    ORM <-->|"11 · SQL"| DB
    SVC <-.-> SEC
    DEP <-.-> SEC
    PAGES -.->|"G1 · Google link"| G
    G -.->|"G2 · callback"| MW
```

**How to read it:**

- **Solid two-way arrows (1–11)** are the main road. Every request travels **down** them, and the answer
  travels back **up** the same arrows.
- **Dotted arrows** are side roads that only some requests use.
- **ACCESS** and **REFRESH** in capitals show where the two tokens live. Chapters 4 and 5 follow them
  in detail.

The full path:

```
Down: User → HTML → auth.js / app.js → api.js → HTTP → main.py → router → (schema, dependencies) → service → repository → Session → PostgreSQL
Up:   PostgreSQL → Session → repository → service → router → (schema filters the output) → HTTP → api.js → app.js → HTML → User
```

### 1.2 Every connection on the main road

| # | Between | Going down (request) | Coming back up (response) | Format |
|:-:|---|---|---|---|
| **1** | User ↔ HTML | Clicks and typing | What appears on the screen | Browser events, pixels |
| **2** | HTML ↔ page scripts | A `submit` or `click` event reaches `auth.js` or `app.js` | The script changes the page with `textContent` or `hidden` | JavaScript events, DOM |
| **3** | Page scripts ↔ `api.js` | `app.js` calls `api("/api/users")` or `refreshAccessToken()` | A `Response` object, or `true`/`false` | JavaScript function calls returning Promises |
| **4** | Browser ↔ server | An **HTTP request**: method, URL, headers (e.g. `Authorization: Bearer …`), sometimes a body | An **HTTP response**: status code, headers (sometimes `Set-Cookie`), usually a JSON body | Text over the network |
| **5** | `main.py` ↔ routers | FastAPI matches method + path to one route function | The route's result becomes a `Response` | Python objects |
| **6** | Router ↔ schemas | **In:** the body becomes a Pydantic object, or a **422** | **Out:** the result is filtered by `response_model` and turned into JSON | Pydantic objects ↔ JSON |
| **7** | Router ↔ dependencies | The token from the header, the cookie, the `Origin` header | A `User` or `Principal` object, or a **401/403** error | Python objects |
| **8** | Router ↔ service | The Pydantic object, the `Principal`, the database `Session` | ORM objects, a Pydantic object or a tuple of tokens, or an error | Python objects |
| **9** | Service ↔ repository | Plain values: an email string, an id | ORM objects (`User`, `RefreshToken`) or lists of strings | Python objects |
| **10** | Repository ↔ Session | A SQLAlchemy statement such as `select(User).where(...)` | Rows turned into ORM objects | SQLAlchemy objects |
| **11** | Session ↔ PostgreSQL | SQL text plus separate parameter values | Rows (records), or "done" for writes | PostgreSQL's network protocol |

**One exception to arrow 3:** at login, `auth.js` calls `fetch` itself and doesn't go through `api.js`.
Login has no access token to attach yet.

### 1.3 The side roads

| Dotted link | What it is |
|---|---|
| **Cookie jar ↔ server** | The browser stores the refresh cookie when a response says `Set-Cookie`. It sends it back **by itself** as a `Cookie:` header on requests to `/api/auth/…`. No JavaScript is involved, and none could read it (HttpOnly) |
| **Dependencies / Services ↔ `core/security.py`** | Plain function calls with strings in and strings or booleans out: password + hash → `True`/`False`; user id → JWT; raw token → SHA-256 hash |
| **Dependencies ↔ Repositories** | `get_principal` asks `user_repo.get_permission_codes` for the caller's permissions |
| **G1 / G2: Google** | The **Sign in with Google** link sends the browser to Google, and Google sends it back to `/api/auth/oauth/google/callback` (Chapter 6) |

**Middleware.** The app has exactly one, `SessionMiddleware`, added in `main.py`. It sees every request
but only reads or writes the short-lived `oauth_session` cookie, which the browser sends only to
`/api/auth/oauth/…`. Two more things in `main.py` aren't middleware but sit at the same level:

- the **422 handler**, which removes submitted values from validation errors,
- **`StaticFiles`**, which serves the frontend files for any path that isn't an API route.

**Not in the code:** there's no CORS middleware (not needed, because the pages and the API share one
address), no rate limiting, and no CSRF-token middleware. CSRF is handled by `SameSite=Strict` plus
`check_origin` instead.

### 1.4 The ten data formats

The same information changes shape as it travels. These are all the shapes used in this app:

| Format | What it is | Where it lives | Example from this app |
|---|---|---|---|
| **JSON** | Text that writes data as `{"key": value}` | In HTTP bodies, on the network | `{"job_title": "Lead Engineer"}` |
| **HTTP headers** | Labelled lines at the top of a request or response, `Name: value` | Request and response | `Authorization: Bearer eyJ…`, `Content-Type: application/json` |
| **Request body** | The data **sent** after the headers. GET requests have none | Request | Login: form data. PATCH and POST: JSON |
| **Response body** | The data **returned** after the headers | Response | `{"access_token": "…", "token_type": "bearer", "expires_in": 900}` |
| **Cookies** | Values the browser stores and resends. On the network they are **headers**: `Set-Cookie:` coming in, `Cookie:` going out | Browser cookie jar, then headers | `refresh_token=k9F2x…` |
| **Python dict** | Python's key-value container | Server memory | The JWT payload in `create_access_token`; `changes = data.model_dump(exclude_unset=True)` in `update_user`; Google's `claims` |
| **Pydantic object** | A Python object with typed, validated fields | Server memory, at the HTTP edge | Incoming: `RegisterRequest`, `UserUpdate`. Outgoing: `UserOut`, `MeOut`, `TokenOut` |
| **SQLAlchemy ORM object** | A Python object that stands for one database row | Server memory, inside a Session | `User(id=7, email="neha@example.com", …)`, `RefreshToken(…)` |
| **SQL query** | The text command PostgreSQL understands | Sent from SQLAlchemy to PostgreSQL | `SELECT … FROM users WHERE users.email = %(email_1)s` |
| **Database record** | One stored row in a table | PostgreSQL's disk | The row for user 7 in `users` |

**Pydantic objects vs ORM objects:**

- A **Pydantic object** describes data **crossing the HTTP edge**. It's checked on the way in and
  filtered on the way out.
- An **ORM object** describes data **in a table**. It holds every column, including `password_hash`,
  and changes to it become SQL.

That's why the code never sends a `User` straight out. It always goes through `UserOut` or `MeOut`.

### 1.5 One login, watched through every format

Here is the email Neha types, followed from her keyboard to PostgreSQL and back:

| # | Where | Format | What it looks like |
|:-:|---|---|---|
| 1 | Login form, read by `auth.js` | JavaScript string | `form.email.value` = `"Neha@Example.com"` |
| 2 | `fetch` in `auth.js` | HTTP request **body**, form-encoded (not JSON) | `username=Neha%40Example.com&password=Correct-Horse-42%21` |
| 3 | FastAPI, for `login()` in `routers/auth.py` | A Python object of class `OAuth2PasswordRequestForm` | `form.username` = `"Neha@Example.com"` |
| 4 | `auth_service.login(db, email, password)` | Python strings | `email.strip().lower()` → `"neha@example.com"` |
| 5 | `user_repo.get_by_email` | SQLAlchemy statement | `select(User).where(User.email == email)` |
| 6 | Session → PostgreSQL | SQL + separate parameters | `SELECT users.id, users.email, … FROM users WHERE users.email = %(email_1)s` with `{'email_1': 'neha@example.com'}` |
| 7 | PostgreSQL → Session | Database record | `(7, 'neha@example.com', '$argon2id$…', 'Neha', …)` |
| 8 | Back in the service | ORM object | `User(id=7, email='neha@example.com', …)` |
| 9 | `verify_password(password, user.password_hash)` | Two strings in, a boolean out | `True` |
| 10 | `create_access_token(7)` | Python dict, then a JWT string | `{"sub": "7", "type": "access", …}` → `"eyJhbGciOi…"` |
| 11 | `issue_refresh_token` + `db.commit()` | ORM object, then SQL | `RefreshToken(user_id=7, token_hash="3f9a…", …)` → `INSERT INTO refresh_tokens …` |
| 12 | Route returns | Pydantic object, then JSON **body** + a cookie **header** | `TokenOut(...)` → `{"access_token": "eyJ…", …}` and `set-cookie: refresh_token=…` |
| 13 | Browser | Response object, plus the cookie jar | `res.ok` is `true`. The cookie is stored, and `auth.js` opens `/app.html` |

The email is converted many times on its way, and each change has a reason: the network needs text,
Python needs objects, PostgreSQL needs SQL.

### 1.6 Headers vs body vs cookies, seen as raw text

An HTTP message is plain text: a first line, then headers, a blank line, then the body.

**`PATCH /api/users/7`** from the Edit dialog:

```
PATCH /api/users/7 HTTP/1.1              ← method + path
Host: 127.0.0.1:8000                     ← headers start
Authorization: Bearer eyJhbGciOi…        ← access token (added by api.js)
Content-Type: application/json           ← says "the body is JSON"
                                         ← blank line
{"job_title": "Lead Engineer"}           ← request body
```

```
HTTP/1.1 200 OK                          ← status
content-type: application/json
                                         ← blank line
{"id":7,"email":"neha@example.com",…}    ← response body (UserOut)
```

**`POST /api/auth/refresh`** from `api.js`:

```
POST /api/auth/refresh HTTP/1.1
Origin: http://127.0.0.1:8000            ← checked by check_origin
Cookie: refresh_token=k9F2x…             ← added by the BROWSER, not by JavaScript
                                         ← no body
```

```
HTTP/1.1 200 OK
set-cookie: refresh_token=Q7mZ…; HttpOnly; Max-Age=604800; Path=/api/auth; SameSite=strict
content-type: application/json

{"access_token":"eyJ…","token_type":"bearer","expires_in":900}
```

The two tokens travel by different routes: the **access token** in the `Authorization` header and the
JSON body, the **refresh token** only in cookie headers.

**See it yourself:** DevTools (F12) → **Network** → click any request. The **Headers** tab shows headers
and cookies, and the **Payload** and **Response** tabs show the bodies.

---

## 2. Which file talks to which, and what they pass

Chapter 1 showed the layers. This chapter names the **files and functions** at each layer, and the
**data** that moves between them.

### 2.1 Frontend files → backend routers

```mermaid
flowchart LR
    subgraph FE["FRONTEND FILES · browser"]
        IDX["index.html<br/>Sign in with Google link"]
        AUTHJS["auth.js<br/>login form submit handler"]
        APPJS["app.js<br/>main · loadUsers<br/>Edit submit · Log out click"]
        APIJS["api.js<br/>refreshAccessToken · api · logout"]
        SW["Swagger /docs or curl<br/>no page in the frontend"]
    end
    subgraph RT["ROUTER FILES · app/routers/"]
        RG["google.py<br/>google_login · google_callback"]
        RA["auth.py<br/>register · login · refresh · logout"]
        RM["me.py<br/>read_me · update_me"]
        RU["users.py<br/>list_users · get_user<br/>update_user · create_user"]
        RR["roles.py<br/>list_roles · set_user_roles"]
    end
    IDX -->|"GET /api/auth/oauth/google/login"| RG
    AUTHJS -->|"POST /api/auth/login"| RA
    AUTHJS -->|"imports refreshAccessToken"| APIJS
    APPJS -->|"imports api, logout,<br/>refreshAccessToken"| APIJS
    APIJS -->|"POST /api/auth/refresh<br/>POST /api/auth/logout"| RA
    APIJS -->|"GET /api/me"| RM
    APIJS -->|"GET /api/users<br/>PATCH /api/users/{user_id}"| RU
    SW -->|"POST /api/auth/register"| RA
    SW -->|"PATCH /api/me"| RM
    SW -->|"POST /api/users<br/>GET /api/users/{user_id}"| RU
    SW -->|"GET /api/roles<br/>PUT /api/users/{user_id}/roles"| RR
```

Each arrow is one HTTP request, labelled with its method and path.

- **`auth.js`** calls only `POST /api/auth/login` itself. For "am I already signed in?" it borrows
  `refreshAccessToken` from `api.js`.
- **`app.js`** never calls `fetch` itself. Every request goes through **`api.js`**, which adds the access
  token.
- **`index.html`** reaches the backend once, through the **Sign in with Google** link. It's a normal
  link, so the whole page navigates.
- **Swagger or curl** is the only way to reach six endpoints that have no page.

### 2.2 Routers → services → helpers

```mermaid
flowchart TB
    RG["routers/google.py<br/>google_login · google_callback<br/>deps: get_db"]
    RA["routers/auth.py<br/>register · login · refresh · logout<br/>deps: get_db, check_origin"]
    RM["routers/me.py<br/>read_me · update_me<br/>deps: get_current_user or<br/>require_any_permission"]
    RU["routers/users.py<br/>list_users · get_user<br/>update_user · create_user<br/>deps: require_any_permission"]
    RR["routers/roles.py<br/>list_roles · set_user_roles<br/>deps: require_any_permission"]

    SO["services/oauth_service.py<br/>→ identity_repo, user_repo, role_repo<br/>→ user_identities, users, user_roles"]
    SA["services/auth_service.py<br/>→ user_repo, role_repo, token_repo<br/>→ users, user_roles, refresh_tokens"]
    SU["services/user_service.py<br/>→ user_repo, department_repo<br/>→ users, user_roles, departments"]
    SR["services/role_service.py<br/>→ role_repo, user_repo<br/>→ roles, role_permissions, user_roles"]

    OA["core/oauth.py<br/>Authlib client for Google"]
    CK["core/cookies.py<br/>set / clear the refresh cookie"]
    SEC["core/security.py<br/>Argon2id · JWT · refresh tokens"]

    RG --> SO
    RA --> SA
    RM --> SU
    RU --> SU
    RR --> SR
    SO -->|"issue_refresh_token"| SA
    SU -->|"resolve_roles"| SR
    RG -.-> OA
    RG -.-> CK
    RA -.-> CK
    SA -.-> SEC
    SU -.-> SEC

    classDef router fill:#e8f0fe,stroke:#3b6fd8,color:#111
    classDef service fill:#e6f4ea,stroke:#2f8f4e,color:#111
    classDef core fill:#fef3e0,stroke:#c77c02,color:#111
    class RG,RA,RM,RU,RR router
    class SO,SA,SU,SR service
    class OA,CK,SEC core
```

**Colours:** blue = routers, green = services, orange = helpers in `app/core/`.

- Each router calls **one** service. The *deps* line on each blue box shows what runs before the
  route.
- Each green box lists the repositories it uses, then the tables they touch.
- Services call each other twice: `oauth_service` borrows `issue_refresh_token` from `auth_service`, and
  `user_service` borrows `resolve_roles` from `role_service`.
- `user_service` also imports the `DEFAULT_ROLE` constant from `auth_service`. That's a shared value, not
  a call.
- One link isn't drawn, to keep the picture readable: `dependencies/auth.py` calls
  `core/security.decode_access_token` and `user_repo.get_permission_codes`. Section 2.4 shows it.

### 2.3 The complete file map

**A. From the frontend to the route, and what comes back**

| Operation | Frontend file → function | HTTP request | Route (file → function) | What comes back, and what the frontend does |
|---|---|---|---|---|
| Sign in | `auth.js` → submit handler (`fetch`) | `POST /api/auth/login` · form body `username`, `password` | `auth.py` → `login` | **200** `TokenOut` JSON + `Set-Cookie`. `auth.js` ignores the body and opens `/app.html`. **401/403**: shows the message |
| Already signed in? | `auth.js` top level → `api.js` `refreshAccessToken` | `POST /api/auth/refresh` · cookie + `Origin`, no body | `auth.py` → `refresh` | **200**: goes to `/app.html`. **401**: the form stays |
| Open the app | `app.js` `main` → `refreshAccessToken` | same | `auth.py` → `refresh` | **200**: the access token goes into memory. **401**: `toLogin()` |
| Load profile | `app.js` `main` → `api.js` `api` | `GET /api/me` · Bearer header | `me.py` → `read_me` | **200** `MeOut` JSON → the top bar and `renderProfile` |
| People table | `app.js` `loadUsers` → `api` | `GET /api/users` · Bearer | `users.py` → `list_users` | **200** list of `UserOut` → table rows built with `textContent` |
| Save an edit | `app.js` Edit submit handler + `collectChanges` → `api` | `PATCH /api/users/{user_id}` · Bearer + JSON body | `users.py` → `update_user` | **200** `UserOut` → closes the dialog, runs `loadUsers` again. An error's JSON `detail` → `showEditError` |
| Log out | `app.js` click handler → `api.js` `logout` | `POST /api/auth/logout` · cookie + `Origin` | `auth.py` → `logout` | **204**, and the cookie is deleted → `toLogin()` |
| Google: start | `index.html` link | `GET /api/auth/oauth/google/login` (page navigation) | `google.py` → `google_login` | **302** to Google + the `oauth_session` cookie |
| Google: return | Google redirects the browser | `GET …/google/callback?code=…&state=…` + `oauth_session` cookie | `google.py` → `google_callback` | **303** to `/app.html` + `Set-Cookie`, or to `/?error=<code>`, which `auth.js` turns into a message |
| Any 401 | `api.js` `api` | refreshes once, then repeats the original request once | `refresh`, then the original route | The user doesn't notice |

**B. From the route down to the tables**

Every **protected** route also runs `get_current_user`, which calls `decode_access_token` and reads
`users`. Routes guarded by `require_any_permission` additionally read the permission join (`permissions`,
`role_permissions`, `user_roles`). The table lists only what comes **after** that.

**R** = read, **I** = insert, **U** = update, **D** = delete.

| Route | Dependencies | Service function(s) | Security / core helpers | Repository functions | Tables |
|---|---|---|---|---|---|
| `register` | `get_db` | `auth_service.register_user` | `hash_password` | `user_repo.get_by_email`, `add_user`, `add_user_role`; `role_repo.get_by_name` | `users` R/I, `roles` R, `user_roles` I |
| `login` | `get_db` (+ the form) | `auth_service.login` | `verify_password`, `needs_rehash`, `hash_password` (only when rehashing), `new_refresh_token`, `create_access_token`; `set_refresh_cookie` | `user_repo.get_by_email`; `token_repo.add` | `users` R/U, `refresh_tokens` I |
| `refresh` | `check_origin`, `get_db` | `auth_service.refresh` | `hash_refresh_token`, `new_refresh_token`, `create_access_token`; `set_refresh_cookie` | `token_repo.get_by_hash_for_update`, `revoke_all_for_user`, `add`; `user_repo.get_by_id` | `refresh_tokens` R/U/I, `users` R |
| `logout` | `check_origin`, `get_db` | `auth_service.logout` | `hash_refresh_token`; `clear_refresh_cookie` | `token_repo.get_by_hash_for_update` | `refresh_tokens` R/U |
| `google_login` | — | — | `google_enabled`, `oauth.google.authorize_redirect` | — | none |
| `google_callback` | `get_db` | `oauth_service.sign_in_with_google` → `_find_link_or_create`; `auth_service.issue_refresh_token` | `authorize_access_token`; `new_refresh_token`; `set_refresh_cookie` | `identity_repo.get`/`add`; `user_repo.get_by_id`/`get_by_email`/`add_user`/`add_user_role`; `role_repo.get_by_name`; `token_repo.add` | `user_identities` R/I, `users` R/I/U, `roles` R, `user_roles` I, `refresh_tokens` I |
| `read_me` | `get_current_user` | `user_service.build_me` | — | `user_repo.get_role_names`, `get_permission_codes` | role and permission tables R |
| `update_me` | `require_any_permission("profile:update")` | `user_service.update_me` → `build_me` | — | as `read_me` | `users` U |
| `list_users` | `require_any_permission("users:read:all", "users:read:dept")` | `user_service.list_visible_users` | — | `user_repo.list_users` or `list_users_in_department` | `users` R |
| `get_user` | same | `user_service.get_visible_user` (`can_see`) | — | `user_repo.get_by_id` | `users` R |
| `update_user` | `require_any_permission("users:update:all", "users:update:dept")` | `user_service.update_user` (`get_visible_user`, `editable_fields`) | — | `user_repo.get_by_id`; `department_repo.get_by_id` | `users` R/U, `departments` R |
| `create_user` | `require_any_permission("users:create")` | `user_service.create_user` → `role_service.resolve_roles` | `hash_password` | `user_repo.get_by_email`, `add_user`, `set_user_roles`; `role_repo.get_by_names`; `department_repo.get_by_id` | `users` R/I, `roles` R, `departments` R, `user_roles` D/I |
| `list_roles` | `dependencies=[Depends(manage_roles)]` | `role_service.list_roles` | — | `role_repo.list_role_permissions` | `roles`, `role_permissions`, `permissions` R |
| `set_user_roles` | `manage_roles` | `role_service.set_user_roles` → `resolve_roles` | — | `user_repo.get_by_id`, `set_user_roles`; `role_repo.get_by_names` | `users` R, `roles` R, `user_roles` D/I |
| `health` | `get_db` | — | — | — (`db.execute(text("SELECT 1"))`) | none |

### 2.4 The life of one request, with the data at every step

**Example:** Ravi (a manager in Engineering, user 2 in this example) changes Neha's (user 7) job title to
"Lead Engineer".

```mermaid
sequenceDiagram
    actor R as Ravi (manager)
    participant FE as Frontend<br/>app.js + api.js
    participant F as FastAPI<br/>main.py + routers/users.py
    participant D as dependencies/auth.py<br/>+ core/security.py
    participant S as services/user_service.py
    participant P as user_repo + Session
    participant DB as PostgreSQL

    R->>FE: 1 · clicks Save in the Edit dialog
    Note over FE: collectChanges() returns a JS object<br/>{job_title: "Lead Engineer"}
    FE->>F: 2 · HTTP PATCH /api/users/7<br/>header Authorization: Bearer eyJ...<br/>body JSON {"job_title": "Lead Engineer"}
    Note over F: 3 · route update_user chosen, path "7" becomes int 7
    F->>D: 4 · token string from the header
    D->>D: decode_access_token: string → dict {"sub": "2", ...}
    D->>P: db.get(User, 2)
    P->>DB: SELECT users WHERE id = 2
    DB-->>P: record
    P-->>D: User object (Ravi), active
    D->>P: get_permission_codes(db, 2)
    P->>DB: SELECT DISTINCT permissions.code ... (4-table join)
    DB-->>P: records
    P-->>D: list of strings
    D-->>F: 5 · Principal(user, frozenset of codes), passes the checker
    Note over F: 6 · JSON body → UserUpdate(job_title="Lead Engineer")
    F->>S: 7 · update_user(db, principal, 7, data)
    S->>P: get_by_id(db, 7)
    P->>DB: SELECT users WHERE id = 7
    DB-->>P: record
    P-->>S: User object (Neha)
    Note over S: can_see → True, not yourself<br/>changes = data.model_dump(exclude_unset=True)<br/>dict {"job_title": "Lead Engineer"}<br/>allowed = MANAGER_FIELDS, nothing forbidden<br/>setattr(target, "job_title", ...)
    S->>DB: 8 · db.commit(): UPDATE users SET job_title, updated_at WHERE id = 7, COMMIT
    S-->>F: 9 · User object (Neha, updated)
    Note over F: 10 · response_model UserOut → JSON text
    F-->>FE: 11 · 200 OK, body JSON {"id": 7, "job_title": "Lead Engineer", ...}
    Note over FE: api() returns the Response<br/>dialog closes, loadUsers(me) runs again
    FE-->>R: 12 · the table shows the new job title
```

Solid arrows go down and dashed arrows come back. The yellow notes show work done inside one component.
This table goes through every connection:

| # | From → To | Triggered by | Data passed (format) | What the receiver does | Returns (format) | Next |
|:-:|---|---|---|---|---|---|
| 1 | User → `app.js` Edit submit handler | Clicking **Save** | Form fields (page inputs) | `preventDefault()`, then `collectChanges(form, user, fields)` keeps only allowed, changed fields | JS object `{job_title: "Lead Engineer"}` | Calls `api()` |
| 2 | `app.js` → `api.js` `api()` | The submit handler | Path string + options object (`method`, `headers`, `body: JSON.stringify(changes)`) | Adds `Authorization: Bearer <accessToken>` and calls `fetch` | A Promise of a `Response` | The request leaves the browser |
| 3 | Browser → FastAPI (`main.py`) | `fetch` | HTTP request: method, path, headers, **JSON text** body | Matches `PATCH /api/users/{user_id}` to `update_user`, converts `"7"` to the integer `7` | — | Runs the dependencies |
| 4 | FastAPI → `oauth2_scheme` | Dependency | The `Authorization` header | Removes `Bearer ` | Token **string** | `get_current_user` |
| 5 | `get_current_user` → `security.decode_access_token` | Function call | Token string | Checks the HS256 signature, `exp`, the required claims, and `type == "access"` | **dict** `{"sub": "2", "type": "access", …}` | Loads the user |
| 6 | `get_current_user` → Session (`db.get`) → PostgreSQL | Function call | The `User` class + `int(sub)` | `SELECT … FROM users WHERE id = 2` | **ORM object** `User` (Ravi) | Checks `is_active`, returns the `User` |
| 7 | `get_principal` → `user_repo.get_permission_codes` | Dependency chain | Session + user id | The 4-table join | **list of strings** | Builds `Principal(user, frozenset(codes))` |
| 8 | `checker` (made by `require_any_permission`) | Dependency | `Principal` | `has_any("users:update:all", "users:update:dept")` → yes | `Principal` | FastAPI checks the body |
| 9 | FastAPI → `UserUpdate` (schema) | After the dependencies | JSON text body | Parses it; `extra="forbid"`, lengths, `null` rules | **Pydantic object** `UserUpdate(job_title="Lead Engineer")` | Runs the route body |
| 10 | `routers/users.py` `update_user` → `user_service.update_user` | The route body | `db`, `principal`, `7`, `data` | The rules (rows 11–12) | **ORM object** `User` (Neha) | Back to the route |
| 11 | `update_user` → `get_visible_user` → `user_repo.get_by_id` → PostgreSQL | Inside the service | Session + `7` | `SELECT … FROM users WHERE id = 7`, then `can_see` → yes; not yourself | ORM object `User` (Neha) | Field checks: `changes = data.model_dump(exclude_unset=True)` → **dict** `{"job_title": …}`, compared with `MANAGER_FIELDS` → allowed |
| 12 | Service → `db.commit()` → PostgreSQL | After `setattr(target, "job_title", …)` | The changed ORM object | `UPDATE users SET job_title = …, updated_at = now() WHERE id = 7; COMMIT` | — | Returns `target` |
| 13 | Route → FastAPI | `return` | ORM object `User` | `response_model=UserOut` reads its attributes (`from_attributes=True`) and keeps 9 fields | **JSON text** body, status **200** | Sent to the browser |
| 14 | FastAPI → `api.js` | HTTP response | Status + headers + JSON | `fetch` resolves. Not a 401, so there's no retry | `Response` object | Returned to `app.js` |
| 15 | `api.js` → `app.js` | `return res` | `Response` | `res.ok` is true, so it closes the dialog and calls `loadUsers(me)` | — | `GET /api/users` runs, and the table shows the new title |

### 2.5 How the answer travels back, in short

**On success:**

```
ORM object (User) → response_model UserOut → JSON text → HTTP response
  → Response object (api.js) → res.json() → JavaScript object (app.js) → textContent on the page
```

**On error:** a function raises `HTTPException(403, "You may not change: is_active")`, and every layer
below stops. FastAPI turns it into `{"detail": "You may not change: is_active"}` with status 403. `api()`
returns it (it only retries on 401), and `showEditError` shows `detail` in the dialog. Nothing was
committed, so `get_db` closing the session discards any pending change.


---

## 3. Registration and password login

Each important function gets a **function card**. Small helpers share one table at the end of each part.
Chapters 4 and 5 go deeper into the two tokens, so they're only introduced here.

### 3.1 Registration

**There is no registration page in the frontend.** No HTML form or JavaScript function sends this
request, so the flow starts from **Swagger** (`/docs`) or **curl**. The first admin is created a
different way, by `scripts/create_admin.py` in the terminal, which uses the same building blocks without
HTTP.

```mermaid
sequenceDiagram
    participant C as Swagger or curl
    participant F as FastAPI<br/>routers/auth.py register()
    participant V as schemas/auth.py<br/>RegisterRequest
    participant S as auth_service<br/>register_user()
    participant SEC as core/security.py
    participant P as user_repo, role_repo<br/>+ Session
    participant DB as PostgreSQL

    C->>F: POST /api/auth/register<br/>JSON body: email, full_name, password
    F->>V: JSON text
    Note over V: email valid, then lower-cased · name trimmed<br/>password 12 to 128 chars, without the email's name part<br/>no extra fields (extra="forbid")
    V-->>F: RegisterRequest object (or 422 straight back)
    F->>S: register_user(db, data)
    S->>P: user_repo.get_by_email(db, data.email)
    P->>DB: SELECT users WHERE email = ...
    P-->>S: None, so the email is free (else 409)
    S->>P: role_repo.get_by_name(db, "employee")
    P->>DB: SELECT roles WHERE name = 'employee'
    P-->>S: Role object
    S->>SEC: hash_password(data.password)
    SEC-->>S: "$argon2id$v=19$m=65536,t=3,p=4$salt$hash"
    Note over S: user = User(email, full_name, password_hash)
    S->>P: user_repo.add_user(db, user): add + flush
    P->>DB: INSERT INTO users ... RETURNING id
    P-->>S: user, with user.id filled in
    S->>P: user_repo.add_user_role(db, user.id, role.id): add (pending)
    S->>DB: db.commit(): INSERT user_roles, COMMIT
    S->>DB: db.refresh(user): SELECT users WHERE id = ...
    S-->>F: User object
    Note over F: response_model UserOut keeps 9 fields, no password_hash
    F-->>C: 201 Created + UserOut JSON
```

**What travels, and in what format**

| Step | Data | Format |
|---|---|---|
| Swagger → FastAPI | `{"email": "neha@example.com", "full_name": "Neha", "password": "…"}` | **JSON** request body |
| FastAPI → `register_user` | The same, checked | **Pydantic object** `RegisterRequest` |
| `register_user` → `hash_password` | The password | Python **string** |
| `register_user` → database | A new user and a role link | **ORM objects** → `INSERT` SQL |
| FastAPI → Swagger | The new user, without the hash | **JSON** response body (`UserOut`), status **201** |

#### Function cards

**`register`** — `app/routers/auth.py`

| | |
|---|---|
| **Purpose** | The HTTP door for creating an account |
| **Called by / when** | FastAPI, when `POST /api/auth/register` arrives |
| **Receives (format)** | `data`: a `RegisterRequest` object (FastAPI built it from the JSON body); `db`: a `Session` from `get_db` |
| **Does** | One line: `return auth_service.register_user(db, data)`. It holds no rules |
| **Calls** | `auth_service.register_user` |
| **Database** | Not directly |
| **Returns → to** | A `User` ORM object → FastAPI, which uses `response_model=UserOut` and `status_code=201` to send JSON |
| **In plain words** | The reception desk takes the form and passes it to the right office |

**`RegisterRequest`** (a schema, not a function) — `app/schemas/auth.py`

| | |
|---|---|
| **Purpose** | Reject bad sign-up data before any of the app's code runs |
| **Called by / when** | FastAPI, automatically, because `register` has a parameter of this type |
| **Receives (format)** | The **JSON** body |
| **Does** | `EmailStr` checks the email format; `lowercase_email` lower-cases it; `trim_name` strips spaces; lengths: name 1–120, password 12–128; `password_not_email_name` rejects a password containing the part of the email before `@` (if that part is 3+ characters); `extra="forbid"` rejects unknown fields such as `"role"` |
| **Database** | No |
| **Returns → to** | A valid `RegisterRequest` → the route. Anything wrong → **422**, via the handler in `main.py`, which never echoes the password back |
| **In plain words** | The form template: wrong boxes or missing information, and it's handed straight back |

**`register_user`** — `app/services/auth_service.py`

| | |
|---|---|
| **Purpose** | Create an account with the default role, safely |
| **Called by / when** | The `register` route |
| **Receives (format)** | `db` (`Session`), `data` (`RegisterRequest`) |
| **Does** | 1. `user_repo.get_by_email`: if taken → **409** `Email already registered`. 2. `role_repo.get_by_name(db, "employee")`: if missing → `RuntimeError` (the seed data wasn't loaded), which becomes a **500**. 3. `hash_password(data.password)`. 4. Builds `User(email, full_name, password_hash)`. 5. `add_user` (insert + flush, so `user.id` exists). 6. `add_user_role(db, user.id, role.id)`. 7. `db.commit()`. 8. On `IntegrityError` (two sign-ups at the same instant) → `rollback()` + **409**. 9. `db.refresh(user)` |
| **Calls** | `user_repo.get_by_email`, `role_repo.get_by_name`, `security.hash_password`, `user_repo.add_user`, `user_repo.add_user_role` |
| **Database** | **Reads** `users`, `roles`. **Inserts** one `users` row and one `user_roles` row, in **one** transaction |
| **Returns → to** | The new `User` ORM object → `register` |
| **In plain words** | The office checks the name isn't on file, locks the password in a one-way safe, files the new card and stamps "employee" on it |

**`hash_password`** — `app/core/security.py`

| | |
|---|---|
| **Purpose** | Turn a password into a one-way Argon2id hash |
| **Called by / when** | `register_user`, `create_user`, `scripts/create_admin.py`, and `login` (only when rehashing) |
| **Receives (format)** | The password, a string |
| **Does** | `_hasher.hash(password)`. `_hasher` is argon2-cffi's `PasswordHasher()` with its defaults (time cost 3, 64 MiB memory, parallelism 4) and a **new random salt** every time |
| **Database** | No |
| **Returns → to** | A string like `$argon2id$v=19$m=65536,t=3,p=4$<salt>$<hash>`, which holds the algorithm, the settings, the salt and the hash → `register_user` |
| **In plain words** | A meat grinder: easy to make mince, impossible to rebuild the steak. And because of the random salt, the same password ground twice looks different |

**`user_repo.add_user`** — `app/repositories/user_repo.py`

| | |
|---|---|
| **Purpose** | Insert a user **and get their id now** |
| **Called by / when** | `register_user`, `create_user`, `_find_link_or_create` (Google), `create_admin.py` |
| **Receives (format)** | `db`, a `User` ORM object without an id |
| **Does** | `db.add(user)`, then `db.flush()`, which sends `INSERT … RETURNING id` inside the open transaction |
| **Database** | **Inserts** into `users`. It's not committed yet; the caller commits |
| **Returns → to** | The same `User`, now with `user.id` → the caller, which needs the id for `user_roles` |
| **In plain words** | Writing the new card into the drawer in pencil, so it has a number you can refer to, before signing it in ink |

**Small helpers in registration**

| Function | File | Receives | Does | Returns |
|---|---|---|---|---|
| `get_by_email` | `user_repo.py` | `db`, email string | `SELECT … FROM users WHERE email = :email` | A `User` or `None` |
| `get_by_name` | `role_repo.py` | `db`, `"employee"` | `SELECT … FROM roles WHERE name = :name` | A `Role` or `None` |
| `add_user_role` | `user_repo.py` | `db`, `user_id`, `role_id` | `db.add(UserRole(...))`, pending until the commit | Nothing |

#### Registration questions, answered

| Question | Answer from the code |
|---|---|
| What is submitted? | `email`, `full_name`, `password`, and nothing else is allowed |
| In what format? | A **JSON** body, `Content-Type: application/json` |
| Where is the password hashed? | In `auth_service.register_user`, which calls `hash_password` from `core/security.py`, before the `User` object is even built |
| What gets stored? | **`users`:** `id` (generated), lower-case `email`, trimmed `full_name`, `password_hash`, and `is_active = true` plus `created_at` / `updated_at` (database defaults). `phone`, `job_title`, `department_id` and `last_login_at` are empty. **`user_roles`:** one row linking the user to the `employee` role |
| Why is the original password never stored? | Argon2id is **one-way**, so even a full copy of the database doesn't reveal passwords. It's also **slow** and **salted**, so guessing millions of passwords against stolen hashes is expensive, and identical passwords don't produce identical hashes |
| Does registering create a session? | **No.** The response has no token and no cookie, and no `refresh_tokens` row is created. The person must log in separately |

| If… | Answer |
|---|---|
| Bad email, short password, password contains the email's name, extra field | **422** |
| Email taken (even by two sign-ups at the same instant) | **409** `Email already registered` |

### 3.2 Email and password login

```mermaid
sequenceDiagram
    actor U as User
    participant JS as index.html + auth.js
    participant R as routers/auth.py<br/>login()
    participant S as auth_service<br/>login()
    participant SEC as core/security.py
    participant P as user_repo, token_repo<br/>+ Session
    participant DB as PostgreSQL

    U->>JS: types email + password, clicks Sign in
    Note over JS: submit handler: preventDefault()<br/>new URLSearchParams({username, password})
    JS->>R: POST /api/auth/login<br/>form body: username=...&password=...
    Note over R: OAuth2PasswordRequestForm reads the form<br/>get_db opens a Session
    R->>S: login(db, form.username, form.password)
    S->>P: get_by_email(db, email.strip().lower())
    P->>DB: SELECT users WHERE email = ...
    P-->>S: User object, or None
    alt no such user, or a Google-only user (password_hash is NULL)
        S->>SEC: verify_password(password, _DUMMY_HASH), result ignored
        S-->>JS: 401 Invalid email or password
    else wrong password
        S->>SEC: verify_password(password, user.password_hash)
        SEC-->>S: False
        S-->>JS: 401 Invalid email or password
    else correct password, but is_active is false
        S-->>JS: 403 Account is deactivated
    else correct password and active
        Note over S: needs_rehash? then rehash<br/>user.last_login_at = now
        S->>S: issue_refresh_token(db, user.id)
        S->>SEC: new_refresh_token()
        SEC-->>S: raw token + its SHA-256 hash
        S->>P: token_repo.add(db, user.id, hash, now + 7 days)
        S->>DB: db.commit(): UPDATE users, INSERT refresh_tokens, COMMIT
        S->>SEC: create_access_token(user.id)
        SEC-->>S: JWT string, valid 15 minutes
        S-->>R: (access token, raw refresh token)
        Note over R: set_refresh_cookie(response, raw)<br/>TokenOut(access_token, expires_in=900)
        R-->>JS: 200 TokenOut JSON + Set-Cookie: refresh_token
        Note over JS: res.ok, so location.replace("/app.html")
    end
```

#### Function cards

**Submit handler** (an unnamed function in `frontend/js/auth.js`)

| | |
|---|---|
| **Purpose** | Send the login form without reloading the page, then react to the answer |
| **Called by / when** | The browser, when the login form fires `submit` (the **Sign in** button) |
| **Receives (format)** | A browser `event`; it reads `form.email.value` and `form.password.value` (strings) |
| **Does** | `event.preventDefault()`; hides old errors; calls `fetch("/api/auth/login", { method: "POST", body: new URLSearchParams({ username, password }) })`. If `res.ok` → `location.replace("/app.html")`. If **403** → "This account is deactivated.", otherwise → "Invalid email or password.". If the network fails → "Cannot reach the server…". Always clears the password box after a failure |
| **Calls** | `fetch` (not `api.js`, because there's no token yet) |
| **Database** | No |
| **Returns → to** | Nothing. It changes the page |
| **In plain words** | Hands the form to reception and either walks you in or reads you the refusal |

**`login`** (route) — `app/routers/auth.py`

| | |
|---|---|
| **Purpose** | The HTTP door for password sign-in |
| **Called by / when** | FastAPI, on `POST /api/auth/login` |
| **Receives (format)** | `response` (a `Response` to put the cookie on), `form` (an `OAuth2PasswordRequestForm` with `.username` and `.password`, read from the **form-encoded** body), `db` |
| **Does** | `access_token, refresh_token = auth_service.login(db, form.username, form.password)`; `set_refresh_cookie(response, refresh_token)`; `return TokenOut(access_token=…, expires_in=settings.access_token_expire_minutes * 60)` |
| **Calls** | `auth_service.login`, `cookies.set_refresh_cookie` |
| **Database** | Not directly |
| **Returns → to** | `TokenOut` → FastAPI → **200** JSON body + the `Set-Cookie` header → `auth.js` |
| **In plain words** | Reception gets the two keys from the office, slips the long-term one into a sealed envelope (the cookie) and hands over the short-term one openly |

**`auth_service.login`** — `app/services/auth_service.py`

| | |
|---|---|
| **Purpose** | Decide whether this email and password may start a session, and create it |
| **Called by / when** | The `login` route |
| **Receives (format)** | `db`, `email` (string), `password` (string) |
| **Does** | 1. `get_by_email(db, email.strip().lower())`. 2. No user, or `password_hash` is `NULL` → run `verify_password` against `_DUMMY_HASH` anyway, then **401**. 3. `verify_password` fails → **401**. 4. `is_active` is false → **403**. 5. `needs_rehash` → if true, re-hash. 6. `user.last_login_at = now`. 7. `issue_refresh_token(db, user.id)`. 8. `db.commit()`. 9. `create_access_token(user.id)` |
| **Calls** | `user_repo.get_by_email`, `verify_password`, `needs_rehash`, `hash_password`, `issue_refresh_token`, `create_access_token` |
| **Database** | **Reads** `users`. **Updates** `users` (`last_login_at`, maybe `password_hash`). **Inserts** into `refresh_tokens`. All in one commit |
| **Returns → to** | A tuple `(access_token, raw_refresh_token)`, both strings → the route |
| **In plain words** | The security office checks your ID card against the file, notes the visit time, and issues two keys |

**`verify_password`** — `app/core/security.py`

| | |
|---|---|
| **Purpose** | Check a typed password against a stored Argon2id hash |
| **Called by / when** | `auth_service.login`, every login attempt (including the dummy check) |
| **Receives (format)** | `password` (string), `password_hash` (string) |
| **Does** | `_hasher.verify(password_hash, password)`. It reads the salt and settings **from the hash itself**, recomputes, and compares. A mismatch (`VerificationError`) or a malformed hash (`InvalidHashError`) is caught and becomes `False` |
| **Database** | No |
| **Returns → to** | `True` or `False` → `login` |
| **In plain words** | Grind the new steak the same way and see whether the mince matches |

**`issue_refresh_token`** — `app/services/auth_service.py`

| | |
|---|---|
| **Purpose** | Create a new login session row and the cookie value that goes with it |
| **Called by / when** | `login`, `refresh` (rotation), `oauth_service.sign_in_with_google` |
| **Receives (format)** | `db`, `user_id` (int) |
| **Does** | `raw, token_hash = new_refresh_token()`; `expires_at = now + 7 days`; `token_repo.add(db, user_id, token_hash, expires_at)` |
| **Database** | **Inserts** a `refresh_tokens` row, pending until the caller commits |
| **Returns → to** | The **raw** token string → the caller, and from there to the cookie. The database only ever sees the hash |
| **In plain words** | Cut a new key, keep only its fingerprint on file, hand the key itself to the visitor |

**`create_access_token`** — `app/core/security.py` (full details in Chapter 4)

| | |
|---|---|
| **Purpose** | Make the 15-minute JWT |
| **Receives → returns** | `user_id` (int) → a JWT string signed with HS256: `sub`, `type`, `iat`, `exp`, `jti` |
| **Database** | No. The access token is never stored |

**`set_refresh_cookie`** — `app/core/cookies.py` (full details in Chapter 5)

| | |
|---|---|
| **Purpose** | Put the raw refresh token in a safe cookie |
| **Receives → does** | `response`, `raw` → `response.set_cookie("refresh_token", raw, max_age=7 days, httponly=True, secure=REFRESH_COOKIE_SECURE, samesite="strict", path="/api/auth")` |
| **Returns** | Nothing. It adds a `Set-Cookie` header to the response |

**Small helpers in login**

| Function | File | Receives | Does | Returns |
|---|---|---|---|---|
| `OAuth2PasswordRequestForm` | FastAPI | The form body | Reads the `username` and `password` fields (missing → **422**) | An object with `.username`, `.password` |
| `needs_rehash` | `security.py` | The stored hash | Compares the settings inside it with today's `PasswordHasher` settings | `True` / `False` |
| `new_refresh_token` | `security.py` | — | `raw = secrets.token_urlsafe(32)` (43 random characters), `hash_refresh_token(raw)` | `(raw, sha256_hex)` |
| `hash_refresh_token` | `security.py` | The raw token | `hashlib.sha256(raw.encode()).hexdigest()` | 64 hex characters |
| `token_repo.add` | `token_repo.py` | `db`, `user_id`, hash, `expires_at` | `db.add(RefreshToken(...))` | Nothing (pending) |

#### What happens in each case

| Case | Where it stops | Status and message | Database changes | What `auth.js` shows |
|---|---|---|---|---|
| Unknown email | Step 2 of `login` | **401** `Invalid email or password` | None | "Invalid email or password." |
| Google-only account (no password) | Step 2 | **401**, the same | None | The same |
| Wrong password | Step 3 | **401**, the same | None | The same |
| Correct password, deactivated | Step 4 | **403** `Account is deactivated` | None | "This account is deactivated." |
| Success | — | **200** `TokenOut` + `Set-Cookie` | `users` updated, `refresh_tokens` row inserted | Nothing. It goes to `/app.html` |

**Why the first three cases look identical:** if "no such email" answered differently or **faster** than
"wrong password", an attacker could test which emails have accounts. `_DUMMY_HASH` is created once when
`auth_service.py` loads, and checking against it makes an unknown email cost the same Argon2 time as a
real one.

**Why "deactivated" comes after the password check:** only someone who knows the right password learns
that the account is deactivated.


---

## 4. The access token, from creation to rejection

```mermaid
sequenceDiagram
    participant SEC as core/security.py
    participant AR as routers/auth.py<br/>login or refresh
    participant JS as api.js<br/>let accessToken
    participant F as FastAPI<br/>oauth2_scheme
    participant D as dependencies/auth.py<br/>get_current_user · get_principal
    participant DB as PostgreSQL

    Note over SEC,AR: ① CREATED
    AR->>SEC: create_access_token(user.id)
    Note over SEC: payload dict sub, type, iat, exp, jti<br/>jwt.encode(payload, JWT_SECRET_KEY, HS256)
    SEC-->>AR: JWT string header.payload.signature
    AR-->>JS: ② JSON body {"access_token": "eyJ...", "expires_in": 900}
    Note over JS: ③ kept in memory only<br/>accessToken = data.access_token (refresh only)

    Note over JS,DB: ④ USED on every protected request
    JS->>F: GET /api/users<br/>Authorization: Bearer eyJ...
    F->>D: oauth2_scheme returns the token string
    D->>SEC: decode_access_token(token)
    Note over SEC: signature (HMAC-SHA256)? algorithm HS256?<br/>exp in the future? exp, iat, sub, type present?<br/>type == "access"?
    SEC-->>D: payload dict {"sub": "2", ...}
    D->>DB: db.get(User, 2): exists and is_active?
    D->>DB: get_permission_codes(db, 2): fresh every time
    D-->>F: Principal(user, permissions)
    F-->>JS: 200, the route ran

    Note over JS,DB: ⑤ EXPIRED, 15 minutes after iat
    JS->>F: GET /api/users with the same token
    F->>D: token string
    D->>SEC: decode_access_token(token)
    SEC-->>D: raises ExpiredSignatureError
    D-->>JS: 401 Token expired
    JS->>AR: ⑥ api() calls refreshAccessToken(): POST /api/auth/refresh (cookie)
    AR->>SEC: create_access_token(user.id), a brand-new token
    AR-->>JS: 200, new access token
    Note over JS: accessToken replaced
    JS->>F: ⑦ retry GET /api/users with the new token
    F-->>JS: 200

    Note over JS: ⑧ FORGOTTEN on reload, tab close or logout<br/>(any copy elsewhere still works until its exp)
```

The diagram follows one access token through its whole life: **① created → ② sent → ③ kept in memory →
④ used → ⑤ expired → ⑥ replaced through a refresh → ⑦ the request is retried → ⑧ forgotten**. In step ⑥,
the refresh route reaches `create_access_token` through `auth_service.refresh`.

### 4.1 Twenty questions, answered from the code

| # | Question | Answer |
|:-:|---|---|
| 1 | When is it created? | At **password login** (`auth_service.login`) and at **every refresh** (`auth_service.refresh`). **Not** at the Google callback: that only sets the refresh cookie, and `app.html` then gets its access token by refreshing |
| 2 | Which function creates it? | `create_access_token(user_id)` |
| 3 | Which file? | `app/core/security.py` |
| 4 | What's in its payload? | `sub` (the user id as text, e.g. `"2"`), `type` (`"access"`), `iat` (issued-at), `exp` (iat + 15 min), `jti` (a random id from `uuid4().hex`). Its header is `{"alg": "HS256", "typ": "JWT"}`. There are **no roles, permissions, email or `is_active`** in it |
| 5 | How is it signed? | `jwt.encode(payload, settings.jwt_secret_key, algorithm="HS256")`: an HMAC-SHA256 over `header.payload`, using `JWT_SECRET_KEY` from `.env` (at least 32 characters, or the app won't start) |
| 6 | How long is it valid? | `settings.access_token_expire_minutes`, 15 by default (it can be changed with `ACCESS_TOKEN_EXPIRE_MINUTES` in `.env`) |
| 7 | Where is it returned to the frontend? | In the **JSON body** of `TokenOut`, from `POST /api/auth/login` and `POST /api/auth/refresh` |
| 8 | In what format? | `{"access_token": "<header>.<payload>.<signature>", "token_type": "bearer", "expires_in": 900}`. The token is three base64url parts joined by dots |
| 9 | Where does the frontend keep it? | In `let accessToken` inside `api.js`: **memory only**, never in localStorage, sessionStorage or a cookie. It's set from the **refresh** response. `auth.js` ignores the token from the login response. Swagger keeps its own copy in its page memory |
| 10 | How is it attached to later requests? | `api()` adds `Authorization: Bearer ${accessToken}` to every request it sends |
| 11 | How does FastAPI extract it? | `oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")` reads the `Authorization` header and checks that it starts with `Bearer`. If so, it returns the part after it. If not → **401** `Not authenticated` |
| 12 | Which function validates it? | `decode_access_token` (`core/security.py`), called by `get_current_user` (`dependencies/auth.py`) |
| 13 | How is the signature checked? | `jwt.decode(..., algorithms=["HS256"])` recomputes the HMAC with the same secret and compares. A mismatch → `InvalidSignatureError`. `algorithms=[…]` also refuses any other algorithm the header names, including `"none"` |
| 14 | How is expiry checked? | PyJWT compares `exp` with the current UTC time (no leeway) → `ExpiredSignatureError`. `options={"require": ["exp", "iat", "sub", "type"]}` also rejects a token missing any of them |
| 15 | How is the user identified? | `db.get(User, int(payload["sub"]))` |
| 16 | How is the account status checked? | Right after loading: `if user is None or not user.is_active` → **401** `Credentials no longer valid`. This happens on **every** request |
| 17 | How are roles and permissions found? | Never from the token. For permission-protected routes, `get_principal` → `user_repo.get_permission_codes` reads them **fresh from the database** on every request. `GET /api/me` adds roles and permissions to its response through `build_me` |
| 18 | What happens when it expires? | **401** `Token expired` → `api()` calls `refreshAccessToken()` and, if that works, repeats the request **once** with the new token. If the refresh fails, `app.js` goes to the login page. The frontend doesn't use `expires_in` to refresh early; it waits for the 401 |
| 19 | Is it stored in PostgreSQL? | **No.** Neither the token nor its `jti`. The signature alone proves it's genuine |
| 20 | How does it become invalid or unusable? | (a) `exp` passes. (b) The user is deactivated or deleted: the token is still a valid JWT, but every request answers 401. (c) Someone changes `JWT_SECRET_KEY`: every existing token's signature fails. (d) Any edit breaks the signature. (e) The tab **forgets** it on reload, close or logout. **Not implemented:** there's no denylist, so logout can't cancel a copy of the token that is held somewhere else; that copy works until `exp` |

### 4.2 What happens inside when a request carries `Authorization: Bearer <token>`

Take `GET /api/users`. Before `list_users` runs, FastAPI runs its dependency chain, starting with the
function the others wait for.

**Step 1 — `oauth2_scheme` (from FastAPI) reads the header**

```
Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIyIiwi….k3Xq…
               ──────  └──────────── this string is passed on ─────────────────┘
```

A missing header, or a different scheme such as `Basic …`, gets **401** `Not authenticated` here.

**Step 2 — `get_current_user` → `decode_access_token` checks the token**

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

Inside `jwt.decode`, in order:

1. split into 3 parts and decode them,
2. check that the header's algorithm is HS256,
3. recompute the HMAC and compare,
4. check that the required claims are present,
5. check `exp`.

Then the function itself checks `type`. Today the app only makes access tokens, so the `type` check is a
safeguard for the future.

**Step 3 — `get_current_user` turns the checked token into a person**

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

The **expired** case is caught first, so it gets its own message. Every other token problem is a subclass
of `InvalidTokenError` and becomes `Invalid token`. Each 401 also carries the header
`WWW-Authenticate: Bearer`.

**Step 4 — `get_principal` and the checker (only on permission-protected routes)**

`get_principal` loads the permission codes into a `Principal`. The checker made by
`require_any_permission(...)` then answers **403** if none of the required codes match (Chapter 7).
`GET /api/me` stops after step 3, because it only needs a logged-in user.

### 4.3 Valid, expired, malformed, invalid signature, and other cases

| The request has… | Caught where | Exception | Response | What the frontend does |
|---|---|---|---|---|
| A **valid** token, active user | — | — | The route runs | Uses the data |
| An **expired** token | `jwt.decode` | `ExpiredSignatureError` | **401** `Token expired` | `api()` refreshes, then retries once |
| A **malformed** token (`not-a-jwt`) | `jwt.decode` | `DecodeError` | **401** `Invalid token` | Refreshes, then retries (it doesn't know why it got 401) |
| An **invalid signature** (changed payload, or signed with another key) | `jwt.decode` | `InvalidSignatureError` | **401** `Invalid token` | The same |
| Another algorithm in the header (e.g. `"none"`) | `jwt.decode` | `InvalidAlgorithmError` | **401** `Invalid token` | The same |
| A required claim missing | `jwt.decode` | `MissingRequiredClaimError` | **401** `Invalid token` | The same |
| `type` isn't `"access"` | `decode_access_token` | `InvalidTokenError` | **401** `Invalid token` | The same |
| **No** `Authorization` header, or not `Bearer …` | `oauth2_scheme` | — | **401** `Not authenticated` | The same |
| A valid token, but the user was **deactivated or deleted** | `get_current_user` | — | **401** `Credentials no longer valid` | The refresh also fails, so it goes to the login page |
| A valid token, but **no permission** | the checker | — | **403** `You do not have permission to do this` | No refresh (it isn't a 401). `loadUsers` stops, or `showEditError` shows the message |

### 4.4 Function cards

**`create_access_token`** — `app/core/security.py`

| | |
|---|---|
| **Purpose** | Make a short-lived, signed proof of "this is user N" |
| **Called by / when** | `auth_service.login` (after a successful password check) and `auth_service.refresh` (after a successful rotation), each **after** `db.commit()` |
| **Receives (format)** | `user_id`, an int |
| **Does** | Builds the payload **dict** (`sub`, `type`, `iat`, `exp`, `jti`), then `jwt.encode` with HS256 and `JWT_SECRET_KEY` |
| **Calls** | `datetime.now`, `uuid4`, `jwt.encode` |
| **Database** | No |
| **Returns → to** | The JWT **string** → the service → the route → the `TokenOut` JSON body |
| **In plain words** | A visitor badge with your number and an end time, stamped with a seal only the building can make |

**`decode_access_token`** — `app/core/security.py`

| | |
|---|---|
| **Purpose** | Prove a token is genuine, unexpired, complete, and an access token |
| **Called by / when** | `get_current_user`, on every protected request |
| **Receives (format)** | The token string |
| **Does** | `jwt.decode` (structure, algorithm, signature, required claims, `exp`), then the `type` check |
| **Database** | No |
| **Returns → to** | The payload **dict** → `get_current_user`, or raises a PyJWT error |
| **In plain words** | The guard checks the seal and the end time on your badge |

**`get_current_user`** — `app/dependencies/auth.py`

| | |
|---|---|
| **Purpose** | Turn "a valid token" into "a real, active user" |
| **Called by / when** | FastAPI, as a dependency of `read_me` and of `get_principal`, which every permission-protected route uses |
| **Receives (format)** | `token` (string, from `oauth2_scheme`), `db` (`Session`) |
| **Does** | Decodes the token (401 on failure), loads `User` by `sub`, refuses missing or inactive users (401) |
| **Calls** | `decode_access_token`, `db.get` |
| **Database** | **Reads** `users` (one row by primary key) |
| **Returns → to** | A `User` ORM object → the route, or `get_principal` |
| **In plain words** | After checking the badge, the guard looks you up in the staff list to make sure you still work here |

**`get_principal`** — `app/dependencies/auth.py`

| | |
|---|---|
| **Purpose** | Attach the caller's **current** permissions to their identity |
| **Called by / when** | The checker made by `require_any_permission`, on permission-protected routes |
| **Receives (format)** | `user` (`User`), `db` |
| **Does** | `codes = user_repo.get_permission_codes(db, user.id)`, then `Principal(user=user, permissions=frozenset(codes))` |
| **Database** | **Reads** `permissions`, `role_permissions`, `user_roles` (one join) |
| **Returns → to** | A frozen `Principal` → the checker → the route → the service |
| **In plain words** | The guard checks which doors your badge level opens **today**, not when the badge was printed |

**`api()`** — `frontend/js/api.js`

| | |
|---|---|
| **Purpose** | Send an authenticated request, and survive an expired token without bothering the user |
| **Called by / when** | `app.js` (`main`, `loadUsers`, the Edit submit handler) |
| **Receives (format)** | A path string and an options object (`method`, `headers`, `body`) |
| **Does** | Sends with `Authorization: Bearer <accessToken>`. On **401**, awaits `refreshAccessToken()`. If that returns `true`, sends the **same request once more** with the new token |
| **Database** | No |
| **Returns → to** | A `Response` → `app.js`, which checks its status |
| **In plain words** | A courier who, if turned away for an expired badge, quickly renews it at the desk and tries the door again, once |

### 4.5 Try it yourself

**At the Python prompt** (venv active, in the project folder):

```python
>>> import jwt, time
>>> from app.core.config import settings
>>> from app.core.security import create_access_token, decode_access_token
>>> decode_access_token(create_access_token(1))
{'sub': '1', 'type': 'access', 'iat': …, 'exp': …, 'jti': '…'}

>>> now = int(time.time())
>>> old = jwt.encode({"sub": "1", "type": "access", "iat": now - 3600, "exp": now - 60}, settings.jwt_secret_key, algorithm="HS256")
>>> decode_access_token(old)
jwt.exceptions.ExpiredSignatureError: Signature has expired

>>> forged = jwt.encode({"sub": "1", "type": "access", "iat": now, "exp": now + 900}, "x" * 40, algorithm="HS256")
>>> decode_access_token(forged)
jwt.exceptions.InvalidSignatureError: Signature verification failed

>>> decode_access_token("not-a-jwt")
jwt.exceptions.DecodeError: Not enough segments

>>> no_type = jwt.encode({"sub": "1", "iat": now, "exp": now + 900}, settings.jwt_secret_key, algorithm="HS256")
>>> decode_access_token(no_type)
jwt.exceptions.MissingRequiredClaimError: Token is missing the "type" claim
```

Never `print(settings.jwt_secret_key)`. Using it inside `jwt.encode` is enough.

**Against the running server**, in cmd:

```bat
curl.exe -i http://127.0.0.1:8000/api/me
curl.exe -i -H "Authorization: Basic abc" http://127.0.0.1:8000/api/me
curl.exe -i -H "Authorization: Bearer not-a-jwt" http://127.0.0.1:8000/api/me
```

Expected: `401 Not authenticated`, `401 Not authenticated`, `401 Invalid token`. To see `Token expired`,
type `old` at the prompt to show the expired token, then send it with
`-H "Authorization: Bearer <paste it>"`.


---

## 5. The refresh token, and both tokens together

In this chapter, **AT** means the access token and **RT** means the refresh token.

### 5.1 Twenty refresh-token questions, answered from the code

| # | Question | Answer |
|:-:|---|---|
| 1 | When is it created? | At **password login** (`auth_service.login`), at **every refresh** (`auth_service.refresh`, rotation), and at **Google sign-in** (`oauth_service.sign_in_with_google`). All three go through `issue_refresh_token` |
| 2 | Which function generates it? | `new_refresh_token()` in `app/core/security.py`, called by `issue_refresh_token` in `auth_service.py` |
| 3 | How is it random? | `secrets.token_urlsafe(32)`: 32 bytes (256 bits) from the operating system's cryptographic random generator, written as 43 URL-safe characters. Far too many possibilities to guess |
| 4 | How is it different from the AT? | It's **not a JWT**. It's a meaningless random string that only works by looking it up in the database. Because of that it can be **revoked**, it's **single-use**, it's only stored as a **hash**, and it's only accepted by `/refresh` and `/logout` |
| 5 | Why does it live longer (7 days)? | So you stay signed in without typing your password every 15 minutes. That's safe enough because it's HttpOnly, limited to one path, SameSite=Strict, single-use with reuse detection, revocable, and stored only as a hash |
| 6 | Why an HttpOnly cookie? | **HttpOnly** means JavaScript can't read it, so a script injected into the page (XSS) can't steal it. As a cookie, the browser sends it automatically, and it survives page reloads, which a memory variable doesn't |
| 7 | What do Secure and SameSite=Strict mean? | **Secure:** the browser sends it only over HTTPS. It's set by `REFRESH_COOKIE_SECURE` (`True` by default; the tests set it to false because their client uses plain http). **SameSite=Strict:** the browser never attaches it to a request started by **another website**, even a link. That's the main CSRF protection; `check_origin` is the second lock |
| 8 | How does the browser send it? | In a `Cookie: refresh_token=…` request header, added **automatically** to same-site requests whose path starts with `/api/auth`. That includes `/login` and `/register`, which simply ignore it. Only `refresh` and `logout` read it, through `Cookie(alias="refresh_token")`. It is **not** sent on the Google callback, because that request comes from Google's site and Strict blocks it |
| 9 | Can JavaScript read it? | **No.** `document.cookie` doesn't show it |
| 10 | How is it hashed? | `hash_refresh_token(raw)` = `hashlib.sha256(raw.encode()).hexdigest()`: 64 hex characters |
| 11 | Which table stores the hash? | `refresh_tokens.token_hash`, a `CHAR(64)` column with a UNIQUE rule |
| 12 | What other session information is stored? | `id`, `user_id` (foreign key to `users`, CASCADE), `expires_at`, `revoked_at` (empty = active) and `created_at`. **Not stored:** device, IP address or browser |
| 13 | Is the original stored anywhere? | Only in the **browser's cookie**, plus briefly in server memory while a request is handled. Never in the database or the logs |
| 14 | How does the backend validate it? | `auth_service.refresh`: hash it → `get_by_hash_for_update` (row lock) → it must exist → it must not be revoked (otherwise reuse detection) → it must not be expired → the user must exist and be active |
| 15 | How does it find the session? | By `token_hash` (unique), which gives exactly one row. `row.user_id` says whose session it is |
| 16 | What happens when it expires? | The cookie's `Max-Age` (7 days) makes the browser delete it, so the next refresh gets **401** `No refresh token`. If it's sent anyway (curl), `row.expires_at <= now` → **401** `Refresh token expired`. Each rotation gives a **fresh** 7 days, so the session slides. **Not implemented:** a maximum total session length, so constant use keeps a session alive indefinitely |
| 17 | What happens when it's revoked? | Any later use counts as **reuse** (question 19) |
| 18 | What happens during rotation? | In one commit: the old row gets `revoked_at = now`, a new row is inserted, then a new AT is created. The new cookie replaces the old one (same name and path) |
| 19 | How is reuse detected? | The presented token's row **already has** `revoked_at` set. A real browser always holds the **newest** token, so an old one coming back means someone has a copy |
| 20 | What happens to all of the user's sessions after reuse detection? | `token_repo.revoke_all_for_user` revokes **every** active row of that user in one UPDATE, **commits before raising**, and answers **401**. Every browser and device of that user must log in again. Access tokens already issued still work until they expire (at most 15 minutes), because ATs can't be revoked |

### 5.2 Both tokens through their whole life

```mermaid
sequenceDiagram
    participant JAR as Browser cookie jar<br/>holds RT
    participant JS as auth.js / api.js<br/>holds AT in memory
    participant R as routers/auth.py
    participant S as auth_service<br/>+ core/security.py
    participant DB as PostgreSQL<br/>refresh_tokens
    participant P as Protected route<br/>e.g. GET /api/users

    rect rgb(232, 240, 254)
    Note over JAR,P: 1 · LOGIN
    JS->>R: POST /api/auth/login (email + password)
    R->>S: login()
    Note over S: new_refresh_token(): RT_A + sha256(RT_A)
    S->>DB: INSERT row A: hash of RT_A, expires now + 7 days, revoked_at NULL
    Note over S: create_access_token() → AT_1
    R-->>JAR: Set-Cookie refresh_token = RT_A (HttpOnly, Strict, /api/auth)
    R-->>JS: JSON body AT_1 (auth.js ignores it)
    end

    rect rgb(230, 244, 234)
    Note over JAR,P: 2 · PAGE LOAD = REFRESH WITH ROTATION
    JAR->>R: POST /api/auth/refresh, the browser adds Cookie RT_A
    R->>S: refresh(RT_A)
    S->>DB: SELECT row WHERE token_hash = sha256(RT_A) FOR UPDATE
    S->>DB: UPDATE row A revoked_at = now · INSERT row B · COMMIT
    Note over S: create_access_token() → AT_2
    R-->>JAR: Set-Cookie RT_B (replaces RT_A)
    R-->>JS: JSON body AT_2 → accessToken = AT_2
    end

    rect rgb(254, 243, 224)
    Note over JAR,P: 3 · USE, then 4 · AT EXPIRES
    JS->>P: Authorization: Bearer AT_2
    P-->>JS: 200
    JS->>P: 15 minutes later: Bearer AT_2
    P-->>JS: 401 Token expired
    JAR->>R: refresh with Cookie RT_B → row B revoked, row C inserted
    R-->>JS: AT_3 (and Set-Cookie RT_C)
    JS->>P: retry with Bearer AT_3
    P-->>JS: 200
    end

    rect rgb(252, 232, 230)
    Note over JAR,P: 5 · LOGOUT
    Note over JS: logout(): accessToken = null (AT_3 forgotten)
    JAR->>R: POST /api/auth/logout with Cookie RT_C
    S->>DB: UPDATE row C revoked_at = now · COMMIT (row kept)
    R-->>JAR: 204 + Set-Cookie expired → cookie deleted
    end

    rect rgb(243, 232, 253)
    Note over JAR,P: 6 · REUSE: someone replays an old copy of RT_B
    JAR->>R: POST /api/auth/refresh with RT_B (from curl, say)
    S->>DB: row B found, revoked_at is set
    S->>DB: revoke_all_for_user: UPDATE every active row of this user · COMMIT
    R-->>JAR: 401 Refresh token reuse detected
    end
```

Watch which column each token sits in: the **RT** always travels between the **cookie jar** and
`routers/auth.py`, and the **AT** between **`auth.js`/`api.js`** and the routes.

| Phase | Access token | Refresh token | Database |
|---|---|---|---|
| **1 · Login** | AT_1 is created and sent in the body, but `auth.js` ignores it | RT_A is created and goes into the cookie | Row A inserted (hash only) |
| **2 · Page load** | AT_2 is created and stored in `api.js` memory | RT_A is sent and **rotated**; RT_B replaces it | Row A revoked, row B inserted |
| **3 · Use** | AT_2 goes in `Authorization: Bearer` | Not involved | `users` and the permission tables read |
| **4 · AT expires** | 401 → AT_3 obtained, and the request retried | RT_B is sent and rotated to RT_C | Row B revoked, row C inserted |
| **5 · Logout** | AT_3 is forgotten (`accessToken = null`) | RT_C is sent, then the cookie is deleted | Row C revoked, **kept** |
| **6 · Reuse** | Not involved | An old copy of RT_B is replayed | Every active row of the user revoked, **401** |

### 5.3 Where each token exists

```mermaid
flowchart LR
    subgraph ATL["ACCESS TOKEN · a signed JWT"]
        direction LR
        A1["① Created on the server<br/>create_access_token()"]
        A2["② Response BODY (JSON)<br/>access_token: eyJ…"]
        A3["③ Browser: api.js memory<br/>let accessToken"]
        A4["④ Request HEADER<br/>Authorization: Bearer eyJ…"]
        A5["⑤ FastAPI memory<br/>decoded into a claims dict,<br/>then thrown away"]
        A6[("PostgreSQL<br/>nothing stored")]
        A1 --> A2 --> A3 --> A4 --> A5 -.-> A6
    end
    subgraph RTL["REFRESH TOKEN · a random string"]
        direction LR
        R1["① Created on the server<br/>new_refresh_token()"]
        R2["② Response HEADER<br/>Set-Cookie: refresh_token=…"]
        R3[("③ Browser cookie jar<br/>HttpOnly · Strict · /api/auth")]
        R4["④ Request HEADER<br/>Cookie: refresh_token=…"]
        R5["⑤ FastAPI memory<br/>hashed with SHA-256 at once"]
        R6[("PostgreSQL refresh_tokens<br/>only the HASH + session record")]
        R1 --> R2 --> R3 --> R4 --> R5 -->|"look up by hash"| R6
    end
    classDef at fill:#fff1e0,stroke:#d97706,color:#111
    classDef rt fill:#e6f0ff,stroke:#2563eb,color:#111
    class A1,A2,A3,A4,A5,A6 at
    class R1,R2,R3,R4,R5,R6 rt
```

Each row follows one token through the same five places: created → sent → kept → sent back → checked.

| Location | Access token | Refresh token |
|---|---|---|
| **Frontend JavaScript** | **The full JWT**, in `let accessToken` (`api.js`), only in memory | **Not reachable**: HttpOnly hides it from JavaScript |
| **Browser cookie storage** | Not used | `refresh_token` = the **raw value**; HttpOnly, SameSite=Strict, `Path=/api/auth`, `Max-Age=604800` (7 days), Secure if `REFRESH_COOKIE_SECURE` |
| **HTTP request headers** | `Authorization: Bearer <JWT>`, added by `api()` | `Cookie: refresh_token=<raw>`, added by the browser |
| **HTTP response** | In the **body** (`TokenOut` JSON) from `/login` and `/refresh` | In the **`Set-Cookie` header**, never in the body |
| **FastAPI memory** | Decoded into a **claims dict** by `decode_access_token`, used for `sub`, then thrown away when the request ends | Hashed straight away with `hash_refresh_token`. The raw value is gone when the request ends |
| **PostgreSQL** | **Never stored** | Only the **SHA-256 hash** (`token_hash`), inside a **session record** with `user_id`, `expires_at`, `revoked_at`, `created_at` |

**The five terms:**

| Term | What it is in this app | Example |
|---|---|---|
| **Original token** | The real value that works as a key | AT: `eyJhbGciOi…k3Xq`. RT: `k9F2xQ…` (43 characters) |
| **Token hash** | A one-way fingerprint of the RT, stored instead of it | `3f9a1c…e7` (64 hex characters) |
| **JWT claims** | The readable data inside the AT | `{"sub": "2", "type": "access", "iat": …, "exp": …, "jti": "…"}` |
| **Session record** | One `refresh_tokens` row = one signed-in browser at one point in its rotation chain | `(id 42, user_id 2, token_hash 3f9a…, expires_at …, revoked_at NULL)` |
| **Cookie value** | What the browser stores and sends: the **original** RT | `refresh_token=k9F2xQ…` |

**A token vs its hash:** the cookie holds the **key**; the database holds only a **picture of the key's
fingerprint**. When the key comes back, the server takes its fingerprint again and looks for a matching
picture. A thief who copies the database gets pictures, which won't open anything.

### 5.4 Automatic silent refresh across tabs

```mermaid
sequenceDiagram
    participant A as Tab A<br/>app.js → api.js
    participant B as Tab B<br/>api.js
    participant L as Browser<br/>Web Locks + cookie jar
    participant R as POST /api/auth/refresh<br/>auth_service.refresh
    participant P as Protected route<br/>e.g. GET /api/users

    A->>P: 1 · api("/api/users") with Bearer AT (expired)
    P-->>A: 2 · 401 Token expired
    Note over A: 3 · api() sees the 401<br/>4 · calls refreshAccessToken(), stores the Promise in refreshing
    A->>L: 5 · navigator.locks.request("auth-poc-refresh")
    B->>L: Tab B also needs a refresh: asks for the same lock
    L-->>A: 5 · lock granted to Tab A (Tab B waits)
    A->>R: fetch POST /api/auth/refresh<br/>6 · the browser adds Cookie: refresh_token = RT_1
    Note over R: 7 · validate: hash, SELECT FOR UPDATE,<br/>not revoked, not expired, user active<br/>8 · rotate: revoke RT_1, insert RT_2, COMMIT
    R-->>L: 9 · Set-Cookie RT_2 stored by the browser
    R-->>A: 9 · 200 JSON with a new AT
    A->>L: fetch finished: lock released
    Note over A: 10 · accessToken = new AT, refreshing = null
    A->>P: 11 · retry once with the new AT
    P-->>A: 200
    L-->>B: lock granted to Tab B
    B->>R: POST /api/auth/refresh, the browser adds the NEW cookie RT_2
    Note over R: RT_2 is valid: revoke RT_2, insert RT_3, COMMIT
    R-->>B: 200, Tab B's own new AT (+ Set-Cookie RT_3)
```

The numbers follow the eleven steps below. In the code, the **lock is taken before** the request is sent,
so step 5 (the lock) comes just before step 6 (the browser attaching the cookie).

| Step | What happens | Code |
|:-:|---|---|
| 1 | `app.js` makes a request | `api("/api/users")` |
| 2 | The AT has expired or is rejected | `get_current_user` → **401** `Token expired` |
| 3 | The frontend notices | `if (res.status === 401 && …)` in `api()` |
| 4 | It starts a refresh | `await refreshAccessToken()`. In one tab, every caller shares one Promise (`refreshing`), so only one refresh request is sent |
| 5 | Web Locks makes tabs take turns | `navigator.locks.request("auth-poc-refresh", () => fetch(...))`. Only one tab of this site holds the lock; the others wait |
| 6 | The browser sends the RT | `fetch("/api/auth/refresh", { method: "POST" })`. The browser adds the cookie and the `Origin` header |
| 7 | The backend validates it | `check_origin`, then `auth_service.refresh`: hash, `SELECT … FOR UPDATE`, not revoked, not expired, user active |
| 8 | It rotates the RT | Old row `revoked_at = now`, a new row via `issue_refresh_token`, `db.commit()` |
| 9 | It answers | **200** `TokenOut` (new AT) + `Set-Cookie` (new RT). The browser saves the cookie as soon as the response headers arrive, **before** `fetch` finishes and the lock is released |
| 10 | The frontend stores the new AT | `accessToken = (await res.json()).access_token`, then `refreshing = null` (in `.finally`) |
| 11 | The original request is retried, once | `res = await send()` |

**How the tabs cooperate:** each tab has its own memory, so tab B can't reuse tab A's new AT, and tab B
makes its own refresh. But because it waited for the lock, by the time it sends, the cookie jar already
holds **RT_2**. It sends the new cookie, not the spent one. Without the lock, tab B would send RT_1 after
it was revoked, reuse detection would fire, and **both** tabs would be logged out.

**If the refresh fails** (no cookie, revoked, expired, deactivated), `refreshAccessToken()` returns
`false`. `api()` then returns the original 401, and `app.js` calls `toLogin()`.

**Limitation:** `navigator.locks` only exists on HTTPS or `localhost`/`127.0.0.1`. Over plain
`http://192.168.x.x` it's missing, and `app.html` would stay blank.

### 5.5 Function cards

**`new_refresh_token`** — `app/core/security.py`

| | |
|---|---|
| **Purpose** | Make a new unguessable RT and its fingerprint |
| **Called by / when** | `issue_refresh_token`, at login, refresh and Google sign-in |
| **Receives (format)** | Nothing |
| **Does** | `raw = secrets.token_urlsafe(32)`, then `hash_refresh_token(raw)` |
| **Database** | No |
| **Returns → to** | `(raw, sha256_hex)` → `issue_refresh_token`. The raw value goes to the cookie, the hash to the database |
| **In plain words** | Cut a new key and take its fingerprint |

**`auth_service.refresh`** — `app/services/auth_service.py`

| | |
|---|---|
| **Purpose** | Check an RT and swap it for a new RT + AT |
| **Called by / when** | The `refresh` route, on `POST /api/auth/refresh` |
| **Receives (format)** | `db`, `raw` (string, or `None` if there's no cookie) |
| **Does** | The gates: no cookie → 401; no row → 401; revoked → revoke all + commit + 401; expired → 401; user inactive → revoke this row + commit + 401. Otherwise: revoke the old row, `issue_refresh_token`, commit, `create_access_token` |
| **Calls** | `hash_refresh_token`, `token_repo.get_by_hash_for_update`, `token_repo.revoke_all_for_user`, `user_repo.get_by_id`, `issue_refresh_token`, `create_access_token` |
| **Database** | **Reads and locks** a `refresh_tokens` row; **reads** `users`; **updates** `refresh_tokens.revoked_at`; **inserts** a new `refresh_tokens` row |
| **Returns → to** | `(access_token, new_raw_refresh_token)` → the route |
| **In plain words** | Hand in your used pass and get a fresh one. Hand in one that was already used, and every pass in your name is cancelled |

**`token_repo.get_by_hash_for_update`** — `app/repositories/token_repo.py`

| | |
|---|---|
| **Purpose** | Find a session by its fingerprint and stop anyone else using it at the same moment |
| **Called by / when** | `auth_service.refresh` and `auth_service.logout` |
| **Receives (format)** | `db`, `token_hash` (64-character string) |
| **Does** | `select(RefreshToken).where(token_hash == …).with_for_update()` → `SELECT … FOR UPDATE` |
| **Database** | **Reads** one row and **locks** it until commit or rollback |
| **Returns → to** | A `RefreshToken` ORM object or `None` → the service |
| **In plain words** | Take the file out of the drawer and keep your hand on it until you're finished |

**`token_repo.revoke_all_for_user`** — `app/repositories/token_repo.py`

| | |
|---|---|
| **Purpose** | End every active session of one user |
| **Called by / when** | `auth_service.refresh`, only when reuse is detected |
| **Receives (format)** | `db`, `user_id` (int), `when` (datetime) |
| **Does** | `UPDATE refresh_tokens SET revoked_at = :when WHERE user_id = :uid AND revoked_at IS NULL` |
| **Database** | **Updates** possibly many rows; the caller commits |
| **Returns → to** | Nothing |
| **In plain words** | Change every lock that the stolen key might open |

**`set_refresh_cookie` / `clear_refresh_cookie`** — `app/core/cookies.py`

| | |
|---|---|
| **Purpose** | Write or delete the RT cookie with the same safe settings every time |
| **Called by / when** | Set: the `login`, `refresh` and `google_callback` routes. Clear: the `logout` route |
| **Receives (format)** | `response` (+ `raw` for set) |
| **Does** | Set: `response.set_cookie("refresh_token", raw, max_age=604800, httponly=True, secure=…, samesite="strict", path="/api/auth")`. Clear: `delete_cookie` with the same name, path and flags, which sends an expired cookie |
| **Database** | No |
| **Returns → to** | Nothing. They add a `Set-Cookie` header to the response |
| **In plain words** | Seal the key in a tamper-proof envelope, or take the envelope back |

**`check_origin`** — `app/dependencies/origin.py`

| | |
|---|---|
| **Purpose** | The second CSRF lock on the two cookie endpoints |
| **Called by / when** | FastAPI, before `refresh` and `logout` (`dependencies=[Depends(check_origin)]`) |
| **Receives (format)** | The `Origin` header (string or `None`) |
| **Does** | Present but not in `settings.allowed_origins` → **403** `Origin not allowed`. Missing (curl) → allowed |
| **Database** | No |
| **Returns → to** | `None` (it only passes or fails) |
| **In plain words** | Checks which building the request came from |

**`refreshAccessToken`** — `frontend/js/api.js`

| | |
|---|---|
| **Purpose** | Get a new AT using the cookie, with only one refresh at a time per tab and across tabs |
| **Called by / when** | `auth.js` (page load), `app.js` `main()` (page load), and `api()` (after any 401) |
| **Receives (format)** | Nothing |
| **Does** | If `refreshing` is already set, returns it. Otherwise takes the Web Lock, sends `POST /api/auth/refresh`, sets `accessToken` from the JSON (or `null`), turns network errors into `false`, and clears `refreshing` when done |
| **Database** | No |
| **Returns → to** | A Promise of `true`/`false` → the caller |
| **In plain words** | One person per office queues at the key desk, and the offices take turns |

### 5.6 Try it yourself

**See that JavaScript can't read the RT.** On `app.html`, open DevTools (F12) → **Console** and type
`document.cookie`. You get `""`, even though DevTools → **Application** → **Cookies** shows
`refresh_token`. That's HttpOnly at work.

**Watch rotation in the database.** Reload `app.html` twice, then in `psql` (with your own email):

```sql
SELECT id, left(token_hash, 10) AS hash, created_at, revoked_at
FROM refresh_tokens
WHERE user_id = (SELECT id FROM users WHERE email = 'admin@example.com')
ORDER BY id DESC LIMIT 4;
```

Only the newest row has an empty `revoked_at`.

**Watch the tabs take turns:**

1. Open `app.html` in two tabs.
2. In tab A, open DevTools → **Network** → set throttling to **Slow 3G**.
3. Reload A, then B straight away.

B's `refresh` waits for A's to finish, and both tabs stay signed in.

**The automated proof of reuse detection:** `pytest tests/test_sessions.py -vv`.


---

## 6. Sign in with Google (OAuth 2.0 / OpenID Connect)

**Who does what:** the app's code **configures** Google sign-in and **decides** what happens to the
person afterwards. The protocol work in the middle (state, nonce, PKCE, swapping the code, checking the
ID token) is done by the **Authlib** library, set up in `app/core/oauth.py`. This chapter says clearly
which is which.

```mermaid
sequenceDiagram
    participant B as Browser<br/>index.html · auth.js · app.js
    participant R as routers/google.py
    participant A as Authlib (core/oauth.py)<br/>+ SessionMiddleware
    participant G as Google
    participant S as oauth_service
    participant DB as PostgreSQL

    rect rgb(232, 240, 254)
    Note over B,DB: 1 · START
    B->>R: click "Sign in with Google" → GET /api/auth/oauth/google/login
    Note over R: google_enabled()? (else 503)
    R->>A: authorize_redirect(request, redirect_uri, prompt="select_account")
    Note over A: makes STATE, NONCE and a PKCE VERIFIER<br/>CHALLENGE = sha256(verifier)<br/>saves state, nonce, verifier in request.session
    A-->>B: 302 to accounts.google.com ?client_id, redirect_uri, scope=openid email profile,<br/>state, nonce, code_challenge (S256)<br/>+ Set-Cookie oauth_session (signed, Lax, 10 min, /api/auth/oauth)
    end

    rect rgb(230, 244, 234)
    Note over B,DB: 2 · AT GOOGLE
    B->>G: Google's page: choose an account, sign in (our app never sees this password)
    G-->>B: 302 to /api/auth/oauth/google/callback?code=AUTH_CODE&state=STATE
    end

    rect rgb(254, 243, 224)
    Note over B,DB: 3 · CALLBACK CHECKS
    B->>R: GET /callback?code&state + Cookie oauth_session (Lax allows it)
    R->>A: authorize_access_token(request)
    Note over A: STATE in the URL must equal the saved one
    A->>G: token endpoint: AUTH_CODE + PKCE VERIFIER + client_id + client SECRET
    G-->>A: Google access token + Google ID TOKEN (a JWT signed by Google)
    Note over A: ID token: signature (Google's public keys),<br/>issuer, audience = our client_id, expiry, NONCE
    A-->>R: token["userinfo"] = claims: sub, email, email_verified, name
    end

    rect rgb(252, 232, 230)
    Note over B,DB: 4 · OUR ACCOUNT
    R->>S: run_in_threadpool(sign_in_with_google, db, claims)
    S->>DB: identity_repo.get("google", sub)
    alt sub already linked
        DB-->>S: identity → user_repo.get_by_id
    else not linked and email_verified is true
        S->>DB: user_repo.get_by_email(email)
        Note over S: found → LINK it · not found → CREATE an employee<br/>(password_hash NULL + employee role)
        S->>DB: identity_repo.add(user_id, "google", sub, email)
    else not linked and email not verified
        S-->>R: GoogleSignInError("unverified_email")
    end
    end

    rect rgb(243, 232, 253)
    Note over B,DB: 5 · OUR SESSION
    Note over S: active? (else "deactivated")<br/>last_login_at = now, issue_refresh_token
    S->>DB: COMMIT (user, identity, refresh_tokens row)
    S-->>R: our raw REFRESH token
    R-->>B: 303 to /app.html + Set-Cookie refresh_token (Strict, HttpOnly)
    Note over B: app.html loads → app.js main() → POST /api/auth/refresh<br/>(routers/auth.py, the normal flow): our ACCESS token<br/>is created HERE, by refresh, not in the callback
    end
```

### 6.1 The five phases

| Phase | Where | What happens |
|---|---|---|
| **1 · Start** | `google_login` → Authlib | Three secret values are made and saved in a signed cookie, and the browser is sent to Google |
| **2 · At Google** | Google's own site | The person signs in. Google sends the browser back with a one-time **code** |
| **3 · Callback checks** | `google_callback` → Authlib → Google | The `state` is checked, the code is exchanged for tokens server-to-server, and the **ID token** is verified |
| **4 · Our account** | `oauth_service._find_link_or_create` | The Google `sub` is found, or a verified email is linked, or a new employee is created |
| **5 · Our session** | `sign_in_with_google` → `google_callback` | A **refresh token** goes into the cookie and the browser goes to `/app.html`. The app's **access token** is made afterwards, by the normal refresh in `app.js` `main()`, **not** in the callback |

### 6.2 Each security mechanism and why it's there

| Mechanism | Who does it | What it is | What attack it stops |
|---|---|---|---|
| **state** | Authlib (made in `authorize_redirect`, checked in `authorize_access_token`) | A random value that goes to Google and must come back unchanged, compared with the copy in the cookie | **Login CSRF:** someone tricking your browser into finishing *their* sign-in, so you end up in their account |
| **PKCE** (S256) | Turned on in `core/oauth.py` (`"code_challenge_method": "S256"`), done by Authlib | Authlib keeps a secret **verifier** and sends Google only its SHA-256 (the **challenge**). To exchange the code, it must show the verifier | A **stolen code** being exchanged by someone else |
| **nonce** | Authlib | A random value Google copies into the ID token. Authlib checks it matches | A captured **old ID token** being replayed |
| **Client secret** | `.env` (`GOOGLE_CLIENT_SECRET`), sent by Authlib to Google's token endpoint | Proves to Google that the request comes from **this server** | Another app exchanging codes meant for this one |
| **Fixed redirect URI** | `settings.google_redirect_uri`, also registered in Google Cloud | Google only sends codes to that exact address | Codes being sent to an attacker's site |
| **ID token signature** | Authlib, using Google's public keys (from the discovery document) | Proves **Google** made the token | A forged "I am X" token |
| **issuer, audience, expiry** | Authlib | `iss` must be Google; `aud` must be **this app's** client ID; `exp` must be in the future | A token from another provider, a token Google issued for **another app**, an old token |
| **`email_verified is True` before linking** | **The app's code** (`_find_link_or_create`) | No linking or creating on an unverified email | **Account takeover:** someone claiming your email at Google without owning it |
| **Matching on `sub`** | **The app's code** | `user_identities.provider_subject` stores Google's permanent account ID | Matching the wrong person after an email changes or is reused |
| **`oauth_session` cookie** | `SessionMiddleware` in `main.py` | Holds state, nonce and verifier. **Signed** with `SESSION_SECRET_KEY` (readable, but can't be changed), HttpOnly, SameSite=**Lax**, 10 minutes, only sent to `/api/auth/oauth` | Tampering with the saved values; keeping them around longer than needed |
| **Why Lax and not Strict** | `same_site="lax"` in `main.py` | The callback is a top-level navigation **coming from Google's site**. Strict would block the cookie and the state check would always fail. Lax allows it for top-level GET navigation | — |
| `prompt="select_account"` | The app's code | Google always shows the account chooser | Not a security measure: it lets people switch Google accounts |
| `run_in_threadpool` | The app's code | The database code is blocking, so it runs in a worker thread | Not a security measure: it keeps the async server responsive |

### 6.3 Five things that are easy to mix up

| | **Google authorization code** | **Google access token** | **Google ID token** | **The app's access token** | **The app's refresh token** |
|---|---|---|---|---|---|
| Made by | Google | Google | Google | The app's server (`create_access_token`) | The app's server (`new_refresh_token`) |
| What it is | A one-time ticket | A key for calling Google APIs | A JWT signed by Google: "this person is X" | A JWT signed with the app's secret (HS256) | A random 43-character string |
| Lifetime | Very short, single-use (Google's rules) | Set by Google (typically about an hour) | Set by Google (typically about an hour) | 15 minutes | 7 days, rotated |
| Travels | Google → browser URL → server | Google → server (server to server) | Google → server (server to server) | Server → JSON → `api.js` memory → `Authorization` header | Server → `Set-Cookie` → cookie jar → `Cookie` header |
| The app uses it to | Get the tokens, once | **Nothing.** Authlib receives it, the code never calls a Google API with it, and it's dropped when the request ends | Read `sub`, `email`, `email_verified`, `name`, once | Prove identity on every protected request | Get new access tokens; log out |
| Stored? | No | No | No | No | Only its **hash**, in `refresh_tokens` |
| Seen by the browser's JavaScript? | It's in the address bar for a moment | Never | Never | Yes (memory) | Never (HttpOnly) |

### 6.4 Why Google's ID token isn't the app's JWT

| | Google ID token | The app's access token |
|---|---|---|
| **Issuer** | `https://accounts.google.com` | The app's FastAPI server |
| **Signed with** | Google's **private** key (RS256). Anyone can verify it with Google's public keys | The app's `JWT_SECRET_KEY` (HS256). Only this server can make or verify it |
| **Audience** | The app's Google client ID | No audience claim; only this server reads it |
| **Says** | Google's facts: Google `sub`, email, name | The app's facts: `sub` = **the app's** user id, `type = "access"` |
| **Purpose** | Proves to the server, **once**, that Google authenticated this person | Proves to the API, **every request**, which user is calling |
| **Goes to the browser?** | No | Yes |

The app turns Google's statement into **its own** session for three reasons:

1. Roles, permissions, deactivation and departments live in the app's database, keyed by the app's user
   ids.
2. Sessions must follow the app's rules: 15-minute access tokens, rotating refresh tokens, reuse
   detection, logout.
3. After the callback, Google and password users take **exactly the same path**. Every endpoint has one
   kind of token to check.

### 6.5 Matching the person: `_find_link_or_create`

| Case | Condition | What the code does | Tables |
|---|---|---|---|
| **Returning** | `identity_repo.get("google", sub)` finds a row | `user_repo.get_by_id(identity.user_id)` | `user_identities` R, `users` R |
| **Link** | Not found, `email_verified is True`, and a user with that email exists | `identity_repo.add(user.id, "google", sub, email)` | `users` R, `user_identities` I |
| **New person** | Not found, verified, no user with that email | `add_user(User(email, full_name=name[:120], password_hash=None))`, then the `employee` role, then `identity_repo.add` | `users` I, `roles` R, `user_roles` I, `user_identities` I |
| **Refused** | Not found and `email_verified` isn't `True` | `GoogleSignInError("unverified_email")`, before any commit, so nothing is saved | — |

After that, `sign_in_with_google` checks `is_active` (otherwise `GoogleSignInError("deactivated")`), sets
`last_login_at`, calls `issue_refresh_token` and commits once.

**Good to know:**

- A user created through Google has `password_hash = NULL`. Password login treats them like an unknown
  email (the dummy-hash path). **Not implemented:** a way for them to set a password.
- For a **returning** identity, `email_verified` isn't checked again. The `sub` match is enough.

### 6.6 Function cards

**`google_login`** — `app/routers/google.py`

| | |
|---|---|
| **Purpose** | Start the trip to Google |
| **Called by / when** | The browser, when the **Sign in with Google** link is followed (`GET /api/auth/oauth/google/login`) |
| **Receives (format)** | The Starlette `Request`, needed for its session |
| **Does** | If `google_enabled()` is false → **503**. Otherwise `await oauth.google.authorize_redirect(request, settings.google_redirect_uri, prompt="select_account")` |
| **Database** | No |
| **Returns → to** | A **302** redirect to Google + the `oauth_session` cookie → the browser |
| **In plain words** | Sends you to the passport office with a sealed ticket stub in your pocket |

**`authorize_redirect`** (Authlib library) — set up by `oauth.register(...)` in `app/core/oauth.py`

| | |
|---|---|
| **Does** | Reads Google's **discovery document** (where to send people, where to exchange codes, which public keys to trust), makes `state`, `nonce` and a PKCE verifier, saves them in `request.session`, and builds the Google URL with `client_id`, `redirect_uri`, `scope=openid email profile`, `state`, `nonce`, `code_challenge` |
| **Returns** | A `RedirectResponse` |

**`google_callback`** — `app/routers/google.py`

| | |
|---|---|
| **Purpose** | Finish Google sign-in and start the app's own session |
| **Called by / when** | The browser, redirected by Google to `/callback?code=…&state=…` |
| **Receives (format)** | `request` (query string + `oauth_session` cookie), `db` |
| **Does** | Not configured → `/?error=google_unavailable`. `token = await oauth.google.authorize_access_token(request)`, then `claims = dict(token["userinfo"])`. **Any** exception there → logged, `/?error=google_failed`. Then `await run_in_threadpool(oauth_service.sign_in_with_google, db, claims)`. A `GoogleSignInError` → `/?error=<code>`. Success → **303** to `/app.html` + `set_refresh_cookie` |
| **Calls** | `google_enabled`, `authorize_access_token`, `sign_in_with_google`, `set_refresh_cookie`, `_back_to_login` |
| **Database** | Through `oauth_service` |
| **Returns → to** | A redirect response → the browser |
| **In plain words** | Back from the passport office: check the stub matches, confirm the passport is real, then issue the app's own building pass |

**`authorize_access_token`** (Authlib library)

| | |
|---|---|
| **Does** | Compares the URL's `state` with the saved one; sends `code` + PKCE verifier + client ID + secret to Google's token endpoint; gets the tokens; checks the ID token's signature (Google's public keys), issuer, audience, expiry and nonce; removes the used values from the session; puts the ID token's claims in `token["userinfo"]` |
| **Returns** | A dict that includes the Google access token, the ID token and `userinfo` |

**`sign_in_with_google`** — `app/services/oauth_service.py`

| | |
|---|---|
| **Purpose** | Turn checked Google claims into the app's own session |
| **Called by / when** | `google_callback`, in a worker thread |
| **Receives (format)** | `db`, `claims` (a Python **dict**) |
| **Does** | `user = _find_link_or_create(db, claims)`; inactive → `GoogleSignInError("deactivated")`; `user.last_login_at = now`; `refresh_token = issue_refresh_token(db, user.id)`; `db.commit()` |
| **Calls** | `_find_link_or_create`, `auth_service.issue_refresh_token` |
| **Database** | Through the helpers, then **one commit** |
| **Returns → to** | The raw **refresh** token → `google_callback` → the cookie |
| **In plain words** | Look the person up (or file them), note the visit, issue the long-term key |

**`_find_link_or_create`** — `app/services/oauth_service.py`: see the table in 6.5.

**Small helpers**

| Function | File | Does |
|---|---|---|
| `google_enabled()` | `core/oauth.py` | `True` only when both `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` are set |
| `oauth.register(...)` | `core/oauth.py` | Registers Google with its discovery URL, client ID and secret, `scope "openid email profile"`, PKCE S256 |
| `identity_repo.get` / `add` | `repositories/identity_repo.py` | `SELECT` by `(provider, provider_subject)` / `db.add(UserIdentity(...))` |
| `_back_to_login(error)` | `routers/google.py` | `RedirectResponse(f"/?error={error}", 303)` |
| `GoogleSignInError(code)` | `services/oauth_service.py` | An exception that carries a fixed `code` for the login page |
| `ERRORS` map + `Object.hasOwn` | `frontend/js/auth.js` | Turns only **known** codes into fixed messages and never prints text from the URL. Then `history.replaceState` cleans the address bar |

### 6.7 When it doesn't work

| What went wrong | Where | Result | Message on the login page |
|---|---|---|---|
| Google keys missing in `.env` | `google_login` | **503** JSON | (the link shows the JSON) |
| The same, at the callback | `google_callback` | `/?error=google_unavailable` | "Google sign-in isn't set up on this server." |
| Cancelled at Google, wrong `state`, bad ID token, network failure | `authorize_access_token` raises | `/?error=google_failed` (full details in the server log) | "Google sign-in didn't complete. Please try again." |
| Unverified email, not linked yet | `_find_link_or_create` | `/?error=unverified_email`, nothing saved | "Your Google email address isn't verified…" |
| Account deactivated | `sign_in_with_google` | `/?error=deactivated` | "This account is deactivated." |

### 6.8 Try it yourself

1. Start the server. Open DevTools (F12) → **Network**, tick **Preserve log**, and click **Sign in with
   Google**.
2. Watch the chain: `login` (**302**) → `accounts.google.com` → `callback` (**303**) → `app.html` →
   `refresh` (**200**) → `me`. The `refresh` is where the app's access token is born.
3. During the trip, **Application → Cookies** briefly shows `oauth_session` with path `/api/auth/oauth`.
   Afterwards there's only `refresh_token`.
4. In `psql`:
   ```sql
   SELECT u.id, u.email, u.password_hash IS NULL AS google_only, i.provider, left(i.provider_subject, 6) AS sub_start
   FROM user_identities i JOIN users u ON u.id = i.user_id;
   ```
5. Click **Sign in with Google** again, then **cancel** on Google's page. The login page shows "Google
   sign-in didn't complete", and the Uvicorn terminal logs `Google sign-in failed` with the details.


---

## 7. Authorization: roles, departments, fields and escalation

```mermaid
flowchart TD
    REQ(["Frontend request · api.js<br/>Authorization: Bearer AT"]) --> T1
    subgraph AUTHN["AUTHENTICATION · who are you? · dependencies/auth.py + core/security.py"]
        T1["1 · oauth2_scheme<br/>take the token from the header"]
        T2["2 · decode_access_token<br/>signature · algorithm · exp · claims · type"]
        T3["3 · get_current_user<br/>db.get(User, sub) · is_active"]
    end
    subgraph AZ1["AUTHORIZATION LAYER 1 · may you use this endpoint? · dependencies/auth.py"]
        P1["4 · get_principal<br/>user_repo.get_permission_codes<br/>users → user_roles → role_permissions → permissions"]
        P2["5 · checker made by require_any_permission<br/>Principal.has_any(required codes)"]
    end
    V["6 · schema validation · app/schemas/<br/>UserUpdate · UserCreate · MeUpdate · UserRolesUpdate<br/>types, lengths, extra='forbid'"]
    subgraph AZ2["AUTHORIZATION LAYER 2 · which record, which fields? · services"]
        S1["7 · scope · user_service<br/>list_visible_users · can_see · get_visible_user"]
        S2["8 · not yourself<br/>update_user · role_service.set_user_roles"]
        S3["9 · fields and roles<br/>editable_fields · create_user escalation guard"]
    end
    OK["10 · service does the work<br/>repositories → SQL → COMMIT"]
    RESP(["200 / 201 JSON → frontend"])

    T1 --> T2 --> T3 --> P1 --> P2 --> V --> S1 --> S2 --> S3 --> OK --> RESP

    T1 -.->|"no Bearer header"| E1["401 Not authenticated"]
    T2 -.->|"bad / expired"| E2["401 Invalid token · Token expired"]
    T3 -.->|"missing / inactive"| E3["401 Credentials no longer valid"]
    P2 -.->|"no matching code"| E4["403 You do not have permission to do this"]
    V -.->|"wrong shape / unknown field"| E5["422 validation errors"]
    S1 -.->|"outside your scope"| E6["404 User not found"]
    S2 -.->|"target is you"| E7["403 Use PATCH /api/me … · You cannot change your own roles"]
    S3 -.->|"field or role not allowed"| E8["403 You may not change: … · Assigning roles requires roles:manage"]

    classDef stop fill:#fde8e8,stroke:#c0392b,color:#111
    classDef ok fill:#e6f4ea,stroke:#2f8f4e,color:#111
    class E1,E2,E3,E4,E5,E6,E7,E8 stop
    class OK,RESP ok
```

Solid arrows lead to the next check. Each dotted arrow is an exit with its status code, and nothing after
it runs.

### 7.0 Authentication vs authorization

- **Authentication = who are you?** Boxes 1–3. The result is a `User` object, or a **401**.
- **Authorization = what are you allowed to do?** Boxes 4–9. It starts **from that `User`** and answers
  in two layers:
  - **Layer 1, the endpoint:** "may you use this door at all?" It's a dependency, so it runs before the
    route. Failure gives **403**.
  - **Layer 2, the record and the fields:** "may you touch **this** user, and **these** fields?" It runs
    inside the services. Failure gives **404** or **403**.

**How they connect:** `get_principal` takes the `User` that `get_current_user` produced and attaches the
permission codes. Authentication's output is authorization's input. Box 6 (schema validation) sits
between the layers because FastAPI checks the body **after** the dependencies and **before** the route
body.

### 7.1 Role-based authorization

| Question | Answer in the code |
|---|---|
| **Where are roles defined?** | Table `roles`. The 3 rows (`admin`, `manager`, `employee`) come from the seed migration `5b09919592b5` (its `ROLES` list). Python never checks role **names** to decide what **you** may do |
| **Where are permissions defined?** | Table `permissions`. The 7 codes come from the same migration (`PERMISSIONS`) |
| **How are roles connected to users?** | Table `user_roles`, one row per (user, role). Rows are written by `register_user` and Google sign-up (`employee`), `create_user` (its `roles` list), `PUT /api/users/{user_id}/roles` (`role_service.set_user_roles`) and `scripts/create_admin.py` (`admin`) |
| **How are permissions connected to roles?** | Table `role_permissions`, written **only** by the seed migration. **Not implemented:** an endpoint to change it, even though the seed's description of `roles:manage` mentions "change role permissions" |
| **How are the current user's permissions found?** | `get_principal` → `user_repo.get_permission_codes`, **on every request**. It walks `users` → `user_roles` → `role_permissions` → `permissions` with `SELECT DISTINCT permissions.code …` |
| **How do endpoints enforce them?** | Each protected route declares `Depends(require_any_permission("code", …))`. The caller needs **at least one** of the listed codes |

| Role | Permission codes |
|---|---|
| employee | `profile:update` |
| manager | `profile:update`, `users:read:dept`, `users:update:dept` |
| admin | `profile:update`, `users:read:all`, `users:update:all`, `users:create`, `roles:manage` |

| Endpoint | Required (any one of) |
|---|---|
| `GET /api/me` | Logged in only (`get_current_user`, no code) |
| `PATCH /api/me` | `profile:update` |
| `GET /api/users`, `GET /api/users/{user_id}` | `users:read:all` or `users:read:dept` |
| `PATCH /api/users/{user_id}` | `users:update:all` or `users:update:dept` |
| `POST /api/users` | `users:create` |
| `GET /api/roles`, `PUT /api/users/{user_id}/roles` | `roles:manage` |
| `health`, `register`, `login`, `refresh`, `logout`, Google | Public: no access token needed |

**How `require_any_permission` works (a "function factory"):**

```python
def require_any_permission(*codes: str):
    def checker(principal: Principal = Depends(get_principal)) -> Principal:
        if not principal.has_any(*codes):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to do this")
        return principal
    return checker
```

1. When Python **loads** `routers/users.py`, the call
   `require_any_permission("users:read:all", "users:read:dept")` runs **once** and returns a new function,
   `checker`, which **remembers** those two codes. This is called a *closure*.
2. On **each request**, FastAPI runs that `checker`. It needs `get_principal`, which needs
   `get_current_user`.
3. `Principal.has_any` is `not self.permissions.isdisjoint(codes)`, meaning "do the two sets share at
   least one code?"

**Real examples:**

| Who | Request | Their codes | Result |
|---|---|---|---|
| Neha (employee) | `GET /api/users` | `profile:update` | **403**: no read code |
| Ravi (manager) | `GET /api/users` | includes `users:read:dept` | passes layer 1, and layer 2 limits the list to his department |
| Ravi | `GET /api/roles` | no `roles:manage` | **403** |
| Admin | `POST /api/users` | `users:create` | passes |

### 7.2 The department rule

| Question | Answer in the code |
|---|---|
| **How is the manager's department found?** | `principal.user.department_id`, from the caller's own row, loaded by `get_current_user` on this request. It never comes from the request, so it can't be faked |
| **How is the record's department checked?** | `target.department_id`, from the target's row (`user_repo.get_by_id`), compared with the caller's |
| **Where is it applied?** | `user_service.py` in three places: `list_visible_users` (lists), `can_see` (one user, used by `get_visible_user`), and `editable_fields` (editing needs the same department) |
| **How does SQLAlchemy filter?** | `select(User).where(User.department_id == department_id).order_by(User.id)` in `user_repo.list_users_in_department`, which becomes `SELECT … FROM users WHERE users.department_id = :d ORDER BY users.id`. The filtering happens **in PostgreSQL**, so other departments' rows never reach Python |
| **Why 404 and not 403?** | A 403 would confirm "this id exists, you just can't see it", which lets someone map other departments by trying ids. `get_visible_user` answers `404 User not found` both when the id doesn't exist and when it's out of scope, so the two are indistinguishable. `test_out_of_scope_user_looks_exactly_like_a_missing_user` proves it |

```python
def can_see(principal: Principal, target: User) -> bool:
    if principal.has_any("users:read:all"):
        return True
    dept_id = principal.user.department_id
    return principal.has_any("users:read:dept") and dept_id is not None and target.department_id == dept_id
```

**Fail closed:** a manager with **no** department (`dept_id is None`) sees nobody: `[]` from
`list_visible_users`, **404** for single users.

**Not implemented:** a seniority check inside a department. A manager can view an admin who is in the same
department, and edit that admin's phone or job title.

### 7.3 Field-level rules

| Question | Answer in the code |
|---|---|
| **How are editable fields decided?** | `editable_fields(principal, target)`: `users:update:all` → `ADMIN_FIELDS`; `users:update:dept` **and** the same department → `MANAGER_FIELDS`; otherwise an empty set |
| **Where are they defined?** | In `user_service.py`: `ADMIN_FIELDS = {"full_name", "phone", "job_title", "department_id", "is_active"}`, `MANAGER_FIELDS = {"phone", "job_title"}`. `app.js` has a **copy**, used only to decide which inputs to show |
| **How is incoming JSON checked?** | `UserUpdate` (`schemas/user.py`): only those 5 fields exist; `extra="forbid"`; `full_name` 1–120 and not null or blank; `phone` at most 20 characters, matching `^\+?[0-9 ()-]{7,20}$`; `job_title` at most 100; `department_id ≥ 1`; `is_active` can't be null |
| **How are unauthorized fields rejected?** | `changes = data.model_dump(exclude_unset=True)` (only fields actually **sent**), then `forbidden = sorted(changes.keys() - allowed)`. Anything left over → **403** `You may not change: …` |

**How mass assignment is prevented.** Mass assignment is when a client sends extra fields such as
`"roles"` or `"is_admin"`, and the server saves them. There are four locks:

1. **The schema lists fields explicitly.** `{"roles": ["admin"]}`, `{"email": …}` or
   `{"password_hash": …}` → **422** (`extra="forbid"`).
2. **A per-role allowlist.** A known field this role can't change → **403**.
3. **`exclude_unset=True`.** Fields you didn't send are never touched.
4. **`setattr` runs only after both checks**, so every key it writes has passed both allowlists:
   ```python
   for field, value in changes.items():  # safe: every key passed both allowlists above
       setattr(target, field, value)
   ```

`PATCH /api/me` is even stricter. `MeUpdate` has only `full_name` and `phone`, and `update_me` assigns
them by name rather than in a loop.

**The "You cannot edit this user" message** (the allowed set is empty) can't be reached with today's three
roles, because the scope check returns 404 first. It's a safety net for a future role that could *read*
everyone but *edit* only its own department.

### 7.4 Privilege-escalation protection

| Attempt | What stops it | Function | Result |
|---|---|---|---|
| Employee gives themselves admin via `PATCH /api/me` `{"roles": ["admin"]}` | No `roles` field in `MeUpdate` | Schema, `extra="forbid"` | **422** |
| Employee edits their own row via `PATCH /api/users/{own id}` | No `users:update:*` code | `require_any_permission` | **403** |
| Anyone edits their own row through `/api/users` (even an admin, e.g. to deactivate themselves) | Self rule | `update_user` | **403** `Use PATCH /api/me to edit your own profile` |
| Employee or manager calls `PUT /api/users/{id}/roles` | No `roles:manage` | `manage_roles` dependency | **403** |
| **Admin** changes their **own** roles | Self rule | `role_service.set_user_roles` | **403** `You cannot change your own roles` |
| Assigning a role that doesn't exist | Name check | `role_service.resolve_roles` | **400** `Unknown role(s): …` |
| Manager creates an account | No `users:create` | `require_any_permission("users:create")` | **403** |
| A holder of `users:create` **without** `roles:manage` creates an admin | Escalation guard, run **before** any write | `create_user`: `if names != ["employee"] and not principal.has_any("roles:manage")` | **403** `Assigning roles requires roles:manage` |
| Manager changes `is_active`, `department_id` or someone's `full_name` | Per-role field allowlist | `editable_fields` + `forbidden` | **403** `You may not change: …` |
| Manager edits someone in another department | Scope | `get_visible_user` → `can_see` | **404** |
| Manager opens admin-only features (`/api/roles`, create user, role changes) | Missing codes | `require_any_permission` | **403** |
| Someone edits their JWT to say "admin" | The token holds no roles, and editing breaks the signature | `decode_access_token` | **401** |
| Someone un-hides inputs in the page, or calls the API from the console | The server never trusts the frontend | All of the above | The same answers |

**Changes apply immediately.** Permissions are read fresh on every request, so a demotion takes effect on
the user's **next request**, even with an old access token. `test_role_change_applies_to_an_existing_token`
proves it.

**Not implemented:** protection for the **last** admin beyond the self rule. An admin can't demote
themselves, but two admins could demote each other.

### 7.5 Function cards

**`require_any_permission`** (and its `checker`) — `app/dependencies/auth.py`

| | |
|---|---|
| **Purpose** | Layer 1: refuse an endpoint to callers without a required code |
| **Called by / when** | The factory: once, when a router file loads. The `checker`: by FastAPI, on every request to that route |
| **Receives (format)** | Factory: code strings. `checker`: a `Principal` (from `get_principal`) |
| **Does** | `principal.has_any(*codes)`, or **403** |
| **Database** | Not itself; `get_principal` already read the codes |
| **Returns → to** | The `Principal` → the route, which passes it on to the service |
| **In plain words** | The badge reader at each door, programmed with the badge levels that open it |

**`list_visible_users`** — `app/services/user_service.py`

| | |
|---|---|
| **Purpose** | Return only the users this caller may see |
| **Called by / when** | `list_users` route (`GET /api/users`) |
| **Receives (format)** | `db`, `principal` |
| **Does** | `users:read:all` → `user_repo.list_users`. `users:read:dept` + a department → `list_users_in_department(dept)`. Otherwise `[]` |
| **Database** | **Reads** `users`, everyone or `WHERE department_id = :d` |
| **Returns → to** | A list of `User` objects → the route → `list[UserOut]` JSON |
| **In plain words** | The clerk only pulls the files from drawers your badge covers |

**`can_see` / `get_visible_user`** — `app/services/user_service.py`

| | |
|---|---|
| **Purpose** | The single rule for "may this caller see this one user?", and a loader that enforces it |
| **Called by / when** | `get_visible_user` is used by `get_user` and `update_user` |
| **Receives (format)** | `principal`, `target` (`User`) / `db`, `principal`, `user_id` (int) |
| **Does** | `can_see` (code above). `get_visible_user` loads the target with `user_repo.get_by_id` and answers **404** if it's missing **or** `can_see` is false |
| **Database** | **Reads** one `users` row |
| **Returns → to** | `True`/`False` / the `User` → `update_user` or the route |
| **In plain words** | If the file isn't in a drawer you may open, the clerk says "no such file", whether or not it exists |

**`editable_fields`** — `app/services/user_service.py`

| | |
|---|---|
| **Purpose** | Decide which fields this caller may change on this target |
| **Called by / when** | `update_user` |
| **Receives (format)** | `principal`, `target` |
| **Does** | `ADMIN_FIELDS`, `MANAGER_FIELDS` (same department only) or `frozenset()` |
| **Database** | No |
| **Returns → to** | A frozen set of field names → `update_user` |
| **In plain words** | The list of boxes on the form you're allowed to write in |

**`create_user`** (its authorization part) — `app/services/user_service.py`

| | |
|---|---|
| **Purpose** | Stop "may create users" from becoming "may create admins" |
| **Called by / when** | `create_user` route, after `require_any_permission("users:create")` passed |
| **Receives (format)** | `db`, `principal`, `data` (`UserCreate`) |
| **Does** | First line: `names = sorted(set(data.roles))`; if `names != ["employee"]` and the caller lacks `roles:manage` → **403**. Only then the email, role and department checks and the insert |
| **Database** | Nothing before the guard passes |
| **Returns → to** | The new `User` → the route (**201**) |
| **In plain words** | The person who issues new badges can only issue the basic kind, unless they also manage badge levels |

**`role_service.set_user_roles`** — `app/services/role_service.py`

| | |
|---|---|
| **Purpose** | Replace another user's roles |
| **Called by / when** | `PUT /api/users/{user_id}/roles`, after `manage_roles` passed |
| **Receives (format)** | `db`, `principal`, `user_id` (int), `data` (`UserRolesUpdate`: 1–10 role names, no extra fields) |
| **Does** | Target missing → **404**; target is the caller → **403**; remove duplicates and sort; `resolve_roles` (**400** if unknown); `user_repo.set_user_roles` (DELETE all, then INSERT); `db.commit()` |
| **Database** | **Reads** `users`, `roles`. **Deletes and inserts** `user_roles` |
| **Returns → to** | `UserRolesOut(user_id, roles)` → JSON |
| **In plain words** | Re-printing someone else's badge level, never your own |

### 7.6 Try it yourself

**The automated proofs (10 tests):** `pytest tests/test_authorization.py -vv`.

**As a manager, from the browser console.** Sign in as a manager. Pick the id of a teammate: in the
**Network** tab, click the `users` request and read the ids in its **Response**. Then, in **Console**,
replace `7` with that id:

```js
const { api } = await import("/js/api.js");
const send = (body) => api("/api/users/7", { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

let r = await send({ is_active: false });  r.status
// 403  →  (await r.json()).detail is "You may not change: is_active"

r = await send({ roles: ["admin"] });  r.status
// 422  →  "Extra inputs are not permitted"

r = await send({ job_title: "Lead Engineer" });  r.status
// 200  →  allowed (reload the page to see it in the table)
```

Hiding the "Active" box in the page doesn't protect anything. The server's rules do.


---

## 8. CRUD: how each operation travels and touches the database

**What exists in the code:**

| Operation | Endpoint | Started from |
|---|---|---|
| Read the profile | `GET /api/me` | `app.js` |
| Read users | `GET /api/users`, `GET /api/users/{user_id}` | `app.js` (list); Swagger (one user) |
| Create | `POST /api/users` | **Swagger only** (there's no form) |
| Update | `PATCH /api/users/{user_id}` | `app.js` Edit dialog |
| Replace roles | `PUT /api/users/{user_id}/roles` (the only PUT) | Swagger only |
| Delete | **None.** There's no `DELETE` route anywhere | — |
| Deactivate | `PATCH /api/users/{user_id}` with `{"is_active": false}` | `app.js` Edit dialog (admin) |
| Log out | `POST /api/auth/logout` | `app.js` |

Each operation below follows the same 15 points. Chapter 2.4 already traced the **data formats** of a PATCH
step by step, so this chapter focuses on **what runs and when the database is read or changed**.

### 8.1 GET the profile — `GET /api/me`

```mermaid
sequenceDiagram
    participant FE as app.js main()<br/>→ api.js api()
    participant R as routers/me.py<br/>read_me
    participant D as get_current_user
    participant S as user_service<br/>build_me
    participant DB as PostgreSQL

    Note over FE: page opened, refresh succeeded
    FE->>R: GET /api/me · Authorization: Bearer AT · no body
    R->>D: dependency
    D->>DB: SELECT users WHERE id = sub (db.get)
    DB-->>D: User row, active
    D-->>R: User object
    R->>S: build_me(db, user)
    S->>DB: get_role_names: SELECT roles.name JOIN user_roles
    S->>DB: get_permission_codes: SELECT DISTINCT permissions.code (join)
    S-->>R: MeOut(UserOut fields + roles + permissions)
    R-->>FE: 200 JSON MeOut (read only, nothing committed)
    Note over FE: #who = "Name · roles", renderProfile(me),<br/>canListUsers? then loadUsers(me), page shown
```

| # | Point | What happens |
|:-:|---|---|
| 1 | Frontend action | `app.html` opens, after the refresh succeeds |
| 2 | JavaScript function | `app.js` `main()` → `api.js` `api("/api/me")` |
| 3 | Method + endpoint | `GET /api/me` |
| 4 | Request headers | `Authorization: Bearer <AT>` |
| 5 | Request body | None |
| 6 | FastAPI route | `routers/me.py` → `read_me` |
| 7 | Authentication | `get_current_user` (`oauth2_scheme` → `decode_access_token` → `db.get(User, sub)` → `is_active`) |
| 8 | Authorization | Only "logged in and active". No permission code is needed |
| 9 | Service | `user_service.build_me` |
| 10 | SQLAlchemy | `db.get(User, id)`; `select(Role.name).join(UserRole…)`; `select(Permission.code).join(…).distinct()` |
| 11 | Tables | `users`, `user_roles`, `roles`, `role_permissions`, `permissions` |
| 12 | Database operation | 3 × SELECT |
| 13 | Commit / rollback | None: read-only. `get_db` closes the session |
| 14 | Response | **200** `MeOut` JSON: the 9 `UserOut` fields + `roles` + `permissions` |
| 15 | Frontend update | `#who` = "Name · roles"; `renderProfile(me)` fills Email, Phone, Job title, Department, Permissions; `canListUsers` decides whether to call `loadUsers` |

### 8.2 GET users — `GET /api/users`

```mermaid
sequenceDiagram
    participant FE as app.js loadUsers()<br/>→ api.js api()
    participant R as routers/users.py<br/>list_users
    participant D as dependencies/auth.py
    participant S as user_service<br/>list_visible_users
    participant DB as PostgreSQL

    FE->>R: GET /api/users · Authorization: Bearer AT · no body
    R->>D: require_any_permission("users:read:all", "users:read:dept")
    D->>DB: SELECT user (get_current_user) · SELECT permission codes (get_principal)
    D-->>R: Principal (else 401 / 403)
    R->>S: list_visible_users(db, principal)
    alt users:read:all (admin)
        S->>DB: SELECT users ORDER BY id
    else users:read:dept + a department (manager)
        S->>DB: SELECT users WHERE department_id = :d ORDER BY id
    else no department
        Note over S: [] without touching the database
    end
    DB-->>S: rows → User objects
    S-->>R: list of User
    R-->>FE: 200 JSON list of UserOut (9 fields each, read only)
    Note over FE: scope label "Everyone" / "Your department"<br/>rows built with textContent, Edit buttons where allowed
```

| # | Point | What happens |
|:-:|---|---|
| 1 | Frontend action | `app.html` opens (after `/api/me`, if allowed), and again after each successful **Save** |
| 2 | JavaScript function | `app.js` `loadUsers(me)` → `api("/api/users")` |
| 3 | Method + endpoint | `GET /api/users` |
| 4 | Request headers | `Authorization: Bearer <AT>` |
| 5 | Request body | None |
| 6 | FastAPI route | `routers/users.py` → `list_users` |
| 7 | Authentication | `get_current_user` |
| 8 | Authorization | Layer 1: `require_any_permission("users:read:all", "users:read:dept")`. Layer 2: the scope inside `list_visible_users` |
| 9 | Service | `user_service.list_visible_users` |
| 10 | SQLAlchemy | `select(User).order_by(User.id)`, or `.where(User.department_id == d)` |
| 11 | Tables | `users` (+ the permission join for `get_principal`) |
| 12 | Database operation | SELECT. A manager with no department gets `[]` without the list query |
| 13 | Commit / rollback | None |
| 14 | Response | **200** JSON list of `UserOut` |
| 15 | Frontend update | Scope label, one row per user built with `textContent`, **Edit** where `editableFields(me)` isn't empty and the row isn't yours; the card is shown. **401** → `toLogin()`; anything else not OK → the table stays hidden |

`GET /api/users/{user_id}` (Swagger only) uses the same permissions and returns one `UserOut`, or **404**
through `get_visible_user`.

### 8.3 POST create user — `POST /api/users`

```mermaid
sequenceDiagram
    participant C as Swagger /docs<br/>(no frontend form)
    participant R as routers/users.py<br/>create_user
    participant D as dependencies/auth.py
    participant S as user_service<br/>create_user
    participant DB as PostgreSQL

    C->>R: POST /api/users · Bearer AT · Content-Type: application/json<br/>{"email", "full_name", "password", "department_id", "roles"}
    R->>D: require_any_permission("users:create")
    D->>DB: SELECT user · SELECT permission codes
    D-->>R: Principal (else 401 / 403)
    Note over R: body → UserCreate (else 422)
    R->>S: create_user(db, principal, data)
    Note over S: roles other than ["employee"] need roles:manage (else 403)
    S->>DB: SELECT users WHERE email (else 409)
    S->>DB: SELECT roles WHERE name IN (...) (else 400)
    S->>DB: SELECT departments WHERE id (else 400)
    Note over S: hash_password(password)
    S->>DB: INSERT INTO users ... RETURNING id (add_user + flush)
    S->>DB: DELETE user_roles WHERE user_id · INSERT user_roles (set_user_roles)
    S->>DB: COMMIT (IntegrityError → ROLLBACK + 409)
    S->>DB: SELECT users WHERE id (db.refresh)
    S-->>R: User object
    R-->>C: 201 JSON UserOut
```

| # | Point | What happens |
|:-:|---|---|
| 1 | Frontend action | **None in the app.** An admin uses Swagger: **Authorize**, then **Try it out** on `POST /api/users` |
| 2 | JavaScript function | Swagger UI's own code |
| 3 | Method + endpoint | `POST /api/users` |
| 4 | Request headers | `Authorization: Bearer <AT>`, `Content-Type: application/json` |
| 5 | Request body | JSON: `email`, `full_name`, `password`, optional `department_id`, optional `roles` (default `["employee"]`) |
| 6 | FastAPI route | `routers/users.py` → `create_user` (`status_code=201`) |
| 7 | Authentication | `get_current_user` |
| 8 | Authorization | `require_any_permission("users:create")`, then the escalation guard in the service |
| 9 | Service | `user_service.create_user` → `role_service.resolve_roles`; `security.hash_password` |
| 10 | SQLAlchemy | `select(User).where(email…)`; `select(Role).where(Role.name.in_(names))`; `db.get(Department, id)`; `db.add` + `db.flush()`; `delete(UserRole)…` + `add_all`; `db.refresh(user)` |
| 11 | Tables | `users`, `roles`, `departments`, `user_roles` |
| 12 | Database operation | SELECT ×3 → INSERT `users` (flushed, `RETURNING id`) → DELETE + INSERT `user_roles` → SELECT (refresh) |
| 13 | Commit / rollback | **One COMMIT**. Any check that fails does so before anything is written. A duplicate email at the same instant → `IntegrityError` → **ROLLBACK** + **409** |
| 14 | Response | **201** `UserOut` JSON |
| 15 | Frontend update | Swagger shows the response. The People table shows the new user the next time it loads |

### 8.4 PATCH update user — `PATCH /api/users/{user_id}`

```mermaid
sequenceDiagram
    participant FE as app.js Edit submit<br/>collectChanges → api()
    participant R as routers/users.py<br/>update_user
    participant D as dependencies/auth.py
    participant S as user_service<br/>update_user
    participant DB as PostgreSQL

    FE->>R: PATCH /api/users/7 · Bearer AT · Content-Type: application/json<br/>body: only changed, allowed fields
    R->>D: require_any_permission("users:update:all", "users:update:dept")
    D-->>R: Principal (else 401 / 403)
    Note over R: body → UserUpdate (else 422)
    R->>S: update_user(db, principal, 7, data)
    S->>DB: SELECT users WHERE id = 7 (get_visible_user)
    alt not visible to you
        S-->>FE: 404 User not found
    else it is you
        S-->>FE: 403 Use PATCH /api/me to edit your own profile
    else a field outside editable_fields
        S-->>FE: 403 You may not change: ...
    else department_id that doesn't exist
        S->>DB: SELECT departments WHERE id
        S-->>FE: 400 Department does not exist
    else all allowed
        Note over S: setattr for each changed field
        S->>DB: UPDATE users SET changed columns, updated_at = now() · COMMIT
        S-->>R: User object
        R-->>FE: 200 JSON UserOut
        Note over FE: dialog closes, loadUsers(me) fetches the table again
    end
    Note over FE: any error: showEditError(detail) inside the dialog,<br/>nothing was committed
```

| # | Point | What happens |
|:-:|---|---|
| 1 | Frontend action | **Edit** → change a field → **Save** |
| 2 | JavaScript function | The Edit submit handler → `collectChanges(form, user, fields)` → `api(…, { method: "PATCH", … })`. If nothing changed, the dialog just closes and no request is sent |
| 3 | Method + endpoint | `PATCH /api/users/{user_id}` |
| 4 | Request headers | `Authorization: Bearer <AT>`, `Content-Type: application/json` |
| 5 | Request body | JSON with **only** the changed, allowed fields, e.g. `{"job_title": "Lead Engineer"}` |
| 6 | FastAPI route | `routers/users.py` → `update_user` |
| 7 | Authentication | `get_current_user` |
| 8 | Authorization | `require_any_permission("users:update:all", "users:update:dept")`, then scope (**404**), self (**403**), fields (**403**), and department existence (**400**) |
| 9 | Service | `user_service.update_user` (`get_visible_user`, `editable_fields`) |
| 10 | SQLAlchemy | `db.get(User, id)`; maybe `db.get(Department, id)`; `setattr` marks the object changed, and the UPDATE is built at commit |
| 11 | Tables | `users` (+ `departments` if the department changes) |
| 12 | Database operation | SELECT → **UPDATE** `users SET <only the changed columns>, updated_at = now()` |
| 13 | Commit / rollback | **One COMMIT** on success. On any error, nothing was committed, and `get_db` closing the session discards the pending change |
| 14 | Response | **200** `UserOut` JSON, or `{"detail": …}` with 400/403/404/422 |
| 15 | Frontend update | Success: the dialog closes and `loadUsers(me)` reloads the table. Error: `showEditError` shows the message (a list of messages for 422). **401** → `toLogin()` |

### 8.5 PUT replace roles — `PUT /api/users/{user_id}/roles`

Swagger only, so there's no diagram.

| Point | What happens |
|---|---|
| Headers / body | Bearer + JSON `{"roles": ["manager"]}` (1–10 names, no other fields) |
| Route → checks | `routers/roles.py` `set_user_roles` → `manage_roles` (`roles:manage`) → `role_service.set_user_roles`: target exists (404), not yourself (403), names exist (400) |
| Database | SELECT `users`, `roles` → **DELETE** all `user_roles` of the target → **INSERT** the new ones → **COMMIT** |
| Response | **200** `{"user_id": 7, "roles": ["manager"]}` |
| Effect | The user's permissions change on their **next request**, because they're read fresh every time |

This is the only PUT in the app, and it updates roles, not the user's fields. There's no PUT for users;
partial updates use PATCH.

### 8.6 DELETE or deactivate? — deactivation

**The code has no DELETE endpoint.** Removing someone means **deactivating** them: an admin unticks
**Active** in the Edit dialog, and `collectChanges` sends `{"is_active": false}` through the normal PATCH
(8.4). Only `ADMIN_FIELDS` includes `is_active`, so a manager gets **403** `You may not change: is_active`.

```mermaid
sequenceDiagram
    actor A as Admin's browser<br/>app.js Edit dialog
    participant API as FastAPI<br/>update_user
    participant DB as PostgreSQL
    actor N as Neha's browser<br/>api.js

    A->>API: PATCH /api/users/7 · {"is_active": false}
    Note over API: users:update:all · visible · not self ·<br/>is_active is in ADMIN_FIELDS
    API->>DB: UPDATE users SET is_active = false · COMMIT
    API-->>A: 200 → the row shows "Deactivated"
    Note over DB: refresh_tokens rows are NOT touched
    N->>API: her next request, Bearer AT still a valid JWT
    Note over API: get_current_user reloads her row: inactive
    API-->>N: 401 Credentials no longer valid
    N->>API: api.js refreshes: POST /api/auth/refresh
    API->>DB: auth_service.refresh: user inactive → revoke this row · COMMIT
    API-->>N: 401 → app.js toLogin()
    N->>API: she signs in again (password or Google)
    API-->>N: 403 Account is deactivated (or /?error=deactivated)
```

| # | Point | What happens |
|:-:|---|---|
| 1–8 | Frontend to authorization | As in 8.4, with `{"is_active": false}`; the caller must have `users:update:all` |
| 9–12 | Service and database | `update_user` → **UPDATE** `users SET is_active = false, updated_at = now()` |
| 13 | Commit | **One COMMIT** |
| 14–15 | Response and screen | **200** `UserOut`; after `loadUsers` the row shows **Deactivated** |
| — | What is **not** touched | `refresh_tokens`. Deactivating doesn't revoke sessions immediately; each one is refused the next time it's used |

**How the deactivated person is then stopped:**

| Their action | What answers | Result |
|---|---|---|
| Any API call with their still-valid AT | `get_current_user` reloads the row: `is_active` is false | **401** `Credentials no longer valid` |
| `api.js` tries a refresh | `auth_service.refresh` → inactive user → revokes **that** row, commits | **401** → `toLogin()` |
| Password login | `auth_service.login` (after a correct password) | **403** `Account is deactivated` |
| Google sign-in | `sign_in_with_google` | `/?error=deactivated` |

**Why deactivate instead of delete:** it can be undone (`{"is_active": true}`), and it keeps the person's
history. A real `DELETE` of a `users` row would also CASCADE-delete their `user_roles`, `refresh_tokens`
and `user_identities` rows.

### 8.7 Logout — `POST /api/auth/logout`

```mermaid
sequenceDiagram
    actor U as User
    participant FE as app.js click handler<br/>→ api.js logout()
    participant R as routers/auth.py<br/>check_origin + logout
    participant S as auth_service<br/>logout
    participant DB as PostgreSQL

    U->>FE: clicks Log out
    Note over FE: accessToken = null (forgotten first)
    FE->>R: POST /api/auth/logout · Cookie: refresh_token (browser) · Origin · no body
    Note over R: check_origin (else 403) · no access token needed
    R->>S: logout(db, raw)
    alt no cookie
        Note over S: return, nothing to do
    else cookie matches an active row
        S->>DB: SELECT refresh_tokens WHERE token_hash FOR UPDATE
        S->>DB: UPDATE refresh_tokens SET revoked_at = now · COMMIT
    end
    Note over R: clear_refresh_cookie(response)
    R-->>FE: 204 No Content + Set-Cookie refresh_token (Max-Age=0)
    Note over FE: toLogin() → index.html → auth.js refresh<br/>→ 401 No refresh token → the form stays
```

| # | Point | What happens |
|:-:|---|---|
| 1 | Frontend action | **Log out** button |
| 2 | JavaScript function | The `app.js` click handler → `api.js` `logout()`: `accessToken = null` **first**, then `fetch` |
| 3 | Method + endpoint | `POST /api/auth/logout` |
| 4 | Request headers | `Cookie: refresh_token=<raw>` (added by the browser) and `Origin`. **No** `Authorization` header, because `logout()` uses `fetch`, not `api()` |
| 5 | Request body | None |
| 6 | FastAPI route | `routers/auth.py` → `logout` (`status_code=204`, `dependencies=[Depends(check_origin)]`) |
| 7 | Authentication | No access token needed. The cookie itself identifies the session |
| 8 | Authorization | `check_origin` only (**403** for another website) |
| 9 | Service | `auth_service.logout` |
| 10 | SQLAlchemy | `select(RefreshToken).where(token_hash == …).with_for_update()`; `row.revoked_at = now` |
| 11 | Tables | `refresh_tokens` |
| 12 | Database operation | SELECT … FOR UPDATE → **UPDATE** `revoked_at`. The row is **kept**, not deleted |
| 13 | Commit / rollback | COMMIT **only if** an active row was found. No cookie, an unknown token or an already-revoked token → nothing written |
| 14 | Response | **204 No Content** + `Set-Cookie: refresh_token=""; Max-Age=0; Path=/api/auth…`, which tells the browser to delete it |
| 15 | Frontend update | `toLogin()` → `index.html` → `auth.js` tries a refresh → **401** `No refresh token` → the login form stays |

### 8.8 When is the database read, and when is it changed?

| Operation | Reads (SELECT) | Changes | Commits |
|---|---|---|---|
| `GET /api/me` | `users`, role and permission joins | — | 0 |
| `GET /api/users` | `users`, permission join | — | 0 |
| `POST /api/users` | `users`, `roles`, `departments` | INSERT `users`; DELETE + INSERT `user_roles` | 1 |
| `PATCH /api/users/{user_id}` | `users` (+ `departments`) | UPDATE `users` | 1 |
| Deactivate (PATCH) | `users` | UPDATE `users.is_active` | 1 |
| `PUT /api/users/{user_id}/roles` | `users`, `roles` | DELETE + INSERT `user_roles` | 1 |
| Logout | `refresh_tokens` (locked) | UPDATE `refresh_tokens.revoked_at` | 0 or 1 |
| Every protected request (before any of the above) | `users` (+ the permission join, if a code is required) | — | — |

**The rule of thumb:** the **dependencies** only ever read. Only the **services** change data, and they
finish each change with exactly one `db.commit()`. If anything fails before that commit, the session is
closed and the pending change disappears.

### 8.9 Try it yourself

1. **Watch the reads.** DevTools → **Network**, reload `app.html`: `refresh` → `me` → `users`. None of
   these change data except the refresh's rotation.
2. **Watch an update.** Edit a user's job title and click **Save**. You'll see `PATCH` (**200**) followed
   immediately by a new `users` (**200**), because the table reloads from the server.
3. **Watch the change in the database:**
   ```sql
   SELECT id, email, job_title, is_active, updated_at FROM users ORDER BY updated_at DESC LIMIT 3;
   ```
   The row you edited has the newest `updated_at`.


---

## 9. The database, table by table

### 9.1 The ER diagram

```mermaid
erDiagram
    departments |o--o{ users : "department_id (SET NULL)"
    users ||--o{ user_roles : "user_id (CASCADE)"
    roles ||--o{ user_roles : "role_id (RESTRICT)"
    roles ||--o{ role_permissions : "role_id (CASCADE)"
    permissions ||--o{ role_permissions : "permission_id (CASCADE)"
    users ||--o{ refresh_tokens : "user_id (CASCADE)"
    users ||--o{ user_identities : "user_id (CASCADE)"

    departments {
        int id PK
        varchar name UK "100"
    }
    users {
        bigint id PK
        varchar email UK "255, CHECK lower-case"
        varchar password_hash "255, NULL = Google-only"
        varchar full_name "120"
        varchar phone "20, NULL"
        varchar job_title "100, NULL"
        int department_id FK "NULL, indexed"
        bool is_active "default true"
        timestamptz last_login_at "NULL"
        timestamptz created_at "default now()"
        timestamptz updated_at "set on every UPDATE"
    }
    roles {
        int id PK
        varchar name UK "50"
        varchar description "255, NULL"
    }
    permissions {
        int id PK
        varchar code UK "100"
        varchar description "255, NULL"
    }
    user_roles {
        bigint user_id PK, FK
        int role_id PK, FK "indexed"
    }
    role_permissions {
        int role_id PK, FK
        int permission_id PK, FK "indexed"
    }
    refresh_tokens {
        bigint id PK
        bigint user_id FK "indexed"
        char token_hash UK "64, SHA-256 hex"
        timestamptz expires_at
        timestamptz revoked_at "NULL = active"
        timestamptz created_at "default now()"
    }
    user_identities {
        bigint id PK
        bigint user_id FK "indexed"
        varchar provider "30, e.g. google"
        varchar provider_subject "255, Google sub"
        varchar email "255, NULL"
        timestamptz created_at "default now()"
    }
```

This diagram shows **every column** from `app/models/`.

- `PK` = primary key, `FK` = foreign key, `UK` = unique.
- The text on each line names the foreign-key column and its **ON DELETE** rule.
- `||--o{` means one-to-many. `|o--o{` means "zero or one to many": a user has at most one department, or
  none.
- **NULL** in the notes means the column may be empty. Every column without it is required (`NOT NULL`),
  because the model uses `Mapped[str]` rather than `Mapped[str | None]`.

There's a ninth table, `alembic_version`, which Alembic owns. It holds the id of the latest migration
applied (`5b09919592b5`).

### 9.2 Every table

**R** = read, **I** = insert, **U** = update, **D** = delete.

**`departments`** — the organisation's departments

| | |
|---|---|
| **Why it exists** | Users belong to one, and the manager scope compares departments |
| **Primary key / foreign keys** | `id` (Identity) / none. `name` is UNIQUE |
| **R** | `department_repo.get_by_id`: in `update_user` (new `department_id`) and `create_user` |
| **I** | Seed migration only: Engineering, Sales, Human Resources |
| **U / D** | Never by the app |

**`users`** — one row per person

| | |
|---|---|
| **Why it exists** | The accounts themselves |
| **Primary key / foreign keys** | `id` (BigInteger, Identity) / `department_id` → `departments.id`, **SET NULL**, indexed. `email` UNIQUE + `CHECK (email = lower(email))` |
| **Defaults** | `is_active` → `true`; `created_at`, `updated_at` → `now()` (database); `updated_at` is set to `now()` again by SQLAlchemy on every UPDATE |
| **R** | `get_current_user` (`db.get`, **every protected request**); `user_repo.get_by_email` (login, register, create, Google link); `get_by_id` (refresh, `get_visible_user`, role changes, Google returning user); `list_users`, `list_users_in_department`; `db.refresh` after an insert |
| **I** | `user_repo.add_user`, called by `register_user`, `create_user`, Google sign-up (`_find_link_or_create`) and `create_admin.py` |
| **U** | `login` (`last_login_at`, sometimes `password_hash`); `sign_in_with_google` (`last_login_at`); `update_me` (`full_name`, `phone`); `update_user` (the five editable fields, including `is_active`) |
| **D** | **Never by the app.** The tests empty it with `TRUNCATE … CASCADE` |

**`roles`** — admin, manager, employee

| | |
|---|---|
| **Why it exists** | Named bundles of permissions that users are given |
| **Primary key / foreign keys** | `id` / none. `name` UNIQUE |
| **R** | `role_repo.get_by_name` (register, Google sign-up, `create_admin.py`); `get_by_names` (via `resolve_roles`: create user, role changes); `list_role_permissions` (`GET /api/roles`); the join in `get_role_names` |
| **I** | Seed migration (the tests add a temporary `hr_test` role) |
| **U / D** | Never by the app |

**`permissions`** — the 7 codes

| | |
|---|---|
| **Why it exists** | The rights the code actually checks |
| **Primary key / foreign keys** | `id` / none. `code` UNIQUE |
| **R** | `get_permission_codes` (every permission-protected request, and `build_me`); `list_role_permissions` |
| **I** | Seed migration |
| **U / D** | Never |

**`user_roles`** — link: "user U has role R"

| | |
|---|---|
| **Why it exists** | A user can have several roles and a role has many users (many-to-many). A link table is how SQL stores that |
| **Primary key / foreign keys** | **Composite** `(user_id, role_id)`, so the same pair can't appear twice. `user_id` → `users.id` **CASCADE**; `role_id` → `roles.id` **RESTRICT**, indexed |
| **R** | The joins in `get_role_names` and `get_permission_codes` |
| **I** | `add_user_role` (register, Google sign-up, `create_admin.py`); `set_user_roles` (create user, `PUT …/roles`) |
| **U** | Never. Roles are **replaced**: delete, then insert |
| **D** | `user_repo.set_user_roles` (`DELETE … WHERE user_id = :id`); automatically by CASCADE if a user is deleted |

**`role_permissions`** — link: "role R grants permission P"

| | |
|---|---|
| **Why it exists** | Many-to-many between roles and permissions |
| **Primary key / foreign keys** | Composite `(role_id, permission_id)`. Both → **CASCADE**; `permission_id` indexed |
| **R** | The joins in `get_permission_codes` and `list_role_permissions` |
| **I** | Seed migration (and the tests' `hr_test` role) |
| **U / D** | Never by the app. **Not implemented:** an endpoint to change which permissions a role has |

**`refresh_tokens`** — one row per login session at one step of its rotation

| | |
|---|---|
| **Why it exists** | Sessions that can be rotated, revoked and checked for reuse |
| **Primary key / foreign keys** | `id` (BigInteger) / `user_id` → `users.id` **CASCADE**, indexed. `token_hash` `CHAR(64)` UNIQUE |
| **Other columns** | `expires_at` (required), `revoked_at` (empty = active), `created_at` (default `now()`). **Not stored:** device, IP, browser |
| **R** | `token_repo.get_by_hash_for_update` (refresh, logout), with a row lock |
| **I** | `token_repo.add`, via `issue_refresh_token` (login, refresh, Google) |
| **U** | `refresh` (rotation: the old row; inactive user: that row); `logout` (that row); `revoke_all_for_user` (reuse: all of the user's active rows) |
| **D** | **Never by the app.** Rows stay so that reuse can be recognised. **Not implemented:** a clean-up job, so the table keeps growing |

**`user_identities`** — Google accounts linked to users

| | |
|---|---|
| **Why it exists** | To recognise a Google account by its permanent `sub`, even if its email changes |
| **Primary key / foreign keys** | `id` (BigInteger) / `user_id` → `users.id` **CASCADE**, indexed. UNIQUE `(provider, provider_subject)` (`uq_user_identities_provider_subject`), so one Google account belongs to exactly one user |
| **Other columns** | `provider` (`"google"`), `provider_subject` (Google `sub`), `email` (as it was when linked), `created_at` |
| **R** | `identity_repo.get("google", sub)` in the Google callback |
| **I** | `identity_repo.add`, the first time a Google account signs in |
| **U** | Never. The stored `email` isn't refreshed if it later changes at Google |
| **D** | Never by the app (CASCADE with the user) |

**Indexes.** Every foreign-key column used for lookups has one: `users.department_id`,
`user_roles.role_id`, `role_permissions.permission_id`, `refresh_tokens.user_id`,
`user_identities.user_id`. Each UNIQUE rule also creates an index. That's why finding a token by
`token_hash` or revoking all of a user's tokens by `user_id` is fast.

### 9.3 Which model, which method, and when

This section answers, for every model: **which function uses it**, **which SQLAlchemy method** that
function calls, **what SQL** results, and **when** it runs, meaning which user action and which endpoint
trigger it.

```mermaid
flowchart LR
    GCU["get_current_user<br/>dependencies/auth.py"]
    SVC["services:<br/>set attributes, then commit"]
    UR["user_repo<br/>get_by_email · get_by_id · add_user<br/>list_users · list_users_in_department"]
    URL["user_repo<br/>add_user_role · set_user_roles"]
    URJ["user_repo<br/>get_role_names · get_permission_codes"]
    RR["role_repo<br/>get_by_name · get_by_names<br/>list_role_permissions"]
    TR["token_repo<br/>add · get_by_hash_for_update<br/>revoke_all_for_user"]
    IR["identity_repo<br/>get · add"]
    DR["department_repo<br/>get_by_id"]

    MU[("User<br/>users")]
    MUR[("UserRole<br/>user_roles")]
    MRO[("Role · RolePermission · Permission<br/>roles · role_permissions · permissions")]
    MRT[("RefreshToken<br/>refresh_tokens")]
    MI[("UserIdentity<br/>user_identities")]
    MD[("Department<br/>departments")]

    GCU -->|"R · db.get"| MU
    UR -->|"R · I"| MU
    SVC -->|"U"| MU
    URL -->|"I · D"| MUR
    URJ -->|"R · joins through user_roles"| MRO
    RR -->|"R"| MRO
    TR -->|"R with lock · I · U"| MRT
    SVC -->|"U revoked_at"| MRT
    IR -->|"R · I"| MI
    DR -->|"R · db.get"| MD

    classDef caller fill:#e8f0fe,stroke:#3b6fd8,color:#111
    classDef repo fill:#e6f4ea,stroke:#2f8f4e,color:#111
    classDef model fill:#fef3e0,stroke:#c77c02,color:#111
    class GCU,SVC caller
    class UR,URL,URJ,RR,TR,IR,DR repo
    class MU,MUR,MRO,MRT,MI,MD model
```

**How to read it:** blue boxes are callers outside the repositories, green boxes are repository functions,
and orange cylinders are models with their tables. The labels say what happens: **R** read, **I** insert,
**U** update, **D** delete.

Two kinds of access don't go through a repository:

- `get_current_user` reads `User` directly with `db.get`.
- Services **update** rows by changing attributes on objects they already loaded (for example
  `user.last_login_at = now`, `row.revoked_at = now`, `setattr(target, field, value)`), and then calling
  `db.commit()`.

**The SQLAlchemy methods used, in one place:**

| Method | What it does | SQL it produces |
|---|---|---|
| `db.get(Model, id)` | Load one row by primary key. Returns the cached object if this session already has it | `SELECT … WHERE id = :id` (or nothing) |
| `db.scalars(select(Model).where(…)).first()` | Run a query and take the first object, or `None` | `SELECT … WHERE …` |
| `list(db.scalars(select(…)))` | Run a query and take every result | `SELECT …` |
| `db.execute(select(a, b, c)…)` | Run a query that returns plain rows (several columns) | `SELECT a, b, c …` |
| `db.add(obj)` / `db.add_all([…])` | Mark new objects as pending | `INSERT` at the next flush or commit |
| `db.flush()` | Send pending changes now, inside the transaction | `INSERT … RETURNING id` |
| `db.execute(update(Model)…)` / `db.execute(delete(Model)…)` | Send one UPDATE or DELETE straight away | `UPDATE …` / `DELETE …` |
| `obj.field = value`, then `db.commit()` | Change a loaded object; SQLAlchemy notices and writes it | `UPDATE … SET <changed columns>` |
| `db.refresh(obj)` | Re-read an object after commit, to get values the database filled in | `SELECT … WHERE id = :id` |

#### `User` (`users`)

| Method (file) | SQLAlchemy call | SQL | Called by | When |
|---|---|---|---|---|
| `get_current_user` (`dependencies/auth.py`) | `db.get(User, int(sub))` | `SELECT … WHERE id` | FastAPI, as a dependency | **Every protected request** (`/api/me`, `/api/users…`, `/api/roles…`) |
| `user_repo.get_by_email` | `db.scalars(select(User).where(User.email == email)).first()` | `SELECT … WHERE email` | `register_user`, `login`, `create_user`, `_find_link_or_create` | Register, **password login**, admin creates a user, first Google sign-in (to link by email) |
| `user_repo.get_by_id` | `db.get(User, user_id)` | `SELECT … WHERE id` | `auth_service.refresh`, `get_visible_user`, `role_service.set_user_roles`, `_find_link_or_create` | **Every refresh**, view or edit one user, change roles, returning Google user |
| `user_repo.list_users` | `list(db.scalars(select(User).order_by(User.id)))` | `SELECT … ORDER BY id` | `list_visible_users` | An **admin** opens the People table (`GET /api/users`) |
| `user_repo.list_users_in_department` | `…select(User).where(User.department_id == d).order_by(User.id)` | `SELECT … WHERE department_id ORDER BY id` | `list_visible_users` | A **manager** opens the People table |
| `user_repo.add_user` | `db.add(user)` + `db.flush()` | `INSERT … RETURNING id` | `register_user`, `create_user`, `_find_link_or_create`, `create_admin.py` | Register, admin creates a user, a **new** person signs in with Google, first-admin script |
| Service attribute changes | `user.last_login_at = …`; `user.password_hash = …`; `user.full_name = …`; `setattr(target, field, value)`; then `db.commit()` | `UPDATE users SET … , updated_at = now()` | `login`, `sign_in_with_google`, `update_me`, `update_user` | **Login** (`last_login_at`, maybe a rehash), Google sign-in, `PATCH /api/me`, **Save** in the Edit dialog (including deactivation) |
| `db.refresh(user)` | `db.refresh(user)` | `SELECT … WHERE id` | `register_user`, `create_user` | Right after the new user is committed |

The `User(...)` object itself is built in `register_user`, `create_user`, `_find_link_or_create` and
`scripts/create_admin.py`, and then handed to `add_user`.

#### `UserRole` (`user_roles`)

| Method (file) | SQLAlchemy call | SQL | Called by | When |
|---|---|---|---|---|
| `user_repo.add_user_role` | `db.add(UserRole(user_id=…, role_id=…))` | `INSERT` (at commit) | `register_user`, `_find_link_or_create`, `create_admin.py` | Register (`employee`), new Google person (`employee`), first admin (`admin`) |
| `user_repo.set_user_roles` | `db.execute(delete(UserRole).where(UserRole.user_id == …))` + `db.add_all([UserRole(…), …])` | `DELETE … WHERE user_id`, then `INSERT` per role | `create_user`, `role_service.set_user_roles` | Admin creates a user (`POST /api/users`), admin changes roles (`PUT /api/users/{user_id}/roles`) |
| Joined in `get_role_names`, `get_permission_codes` | part of a `select(…).join(UserRole, …)` | `JOIN user_roles` | `build_me`, `get_principal` | `GET /api/me`; every permission-protected request |

#### `Role` (`roles`)

| Method (file) | SQLAlchemy call | SQL | Called by | When |
|---|---|---|---|---|
| `role_repo.get_by_name` | `db.scalars(select(Role).where(Role.name == name)).first()` | `SELECT … WHERE name` | `register_user`, `_find_link_or_create`, `create_admin.py` | Register, new Google person (looks up `employee`), first-admin script (looks up `admin`) |
| `role_repo.get_by_names` | `list(db.scalars(select(Role).where(Role.name.in_(names))))` | `SELECT … WHERE name IN (…)` | `role_service.resolve_roles` | Admin creates a user, admin changes roles |
| `role_repo.list_role_permissions` | `db.execute(select(Role.name, Role.description, Permission.code).outerjoin(…)…)` | `SELECT … LEFT OUTER JOIN … ORDER BY` | `role_service.list_roles` | `GET /api/roles` (admin, Swagger) |
| `user_repo.get_role_names` | `list(db.scalars(select(Role.name).join(UserRole, …).where(…).order_by(Role.name)))` | `SELECT roles.name … JOIN user_roles` | `build_me` | `GET /api/me` (every load of `app.html`), `PATCH /api/me` |
| Created | `op.bulk_insert` in the seed migration | `INSERT` | Alembic | Once: `alembic upgrade head` |

#### `Permission` (`permissions`) and `RolePermission` (`role_permissions`)

| Method (file) | SQLAlchemy call | SQL | Called by | When |
|---|---|---|---|---|
| `user_repo.get_permission_codes` | `list(db.scalars(select(Permission.code).join(RolePermission, …).join(UserRole, …).where(…).distinct().order_by(…)))` | `SELECT DISTINCT permissions.code … JOIN role_permissions … JOIN user_roles` | `get_principal`, `build_me` | **Every permission-protected request**, and `GET /api/me` |
| `role_repo.list_role_permissions` | (see `Role`) | outer joins | `role_service.list_roles` | `GET /api/roles` |
| Created | `op.bulk_insert` (permissions) and `INSERT … SELECT` by name (links) in the seed migration | `INSERT` | Alembic | Once: `alembic upgrade head`. No endpoint creates, changes or deletes them |

#### `Department` (`departments`)

| Method (file) | SQLAlchemy call | SQL | Called by | When |
|---|---|---|---|---|
| `department_repo.get_by_id` | `db.get(Department, department_id)` | `SELECT … WHERE id` | `update_user`, `create_user` | **Save** with a new department (admin), admin creates a user with a `department_id` |
| Created | `op.bulk_insert` in the seed migration | `INSERT` | Alembic | Once: `alembic upgrade head` |

#### `RefreshToken` (`refresh_tokens`)

| Method (file) | SQLAlchemy call | SQL | Called by | When |
|---|---|---|---|---|
| `token_repo.add` | `db.add(RefreshToken(user_id=…, token_hash=…, expires_at=…))` | `INSERT` (at commit) | `issue_refresh_token` ← `login`, `refresh`, `sign_in_with_google` | **Password login**, **every refresh** (every load of `app.html` and after every 401), Google sign-in |
| `token_repo.get_by_hash_for_update` | `db.scalars(select(RefreshToken).where(RefreshToken.token_hash == h).with_for_update()).first()` | `SELECT … WHERE token_hash FOR UPDATE` | `auth_service.refresh`, `auth_service.logout` | Every refresh, logout |
| Service attribute change | `row.revoked_at = now`, then `db.commit()` | `UPDATE refresh_tokens SET revoked_at WHERE id` | `auth_service.refresh`, `auth_service.logout` | Every successful refresh (the old row), refresh for a deactivated user, **Log out** |
| `token_repo.revoke_all_for_user` | `db.execute(update(RefreshToken).where(user_id == …, revoked_at.is_(None)).values(revoked_at=when))` | `UPDATE … WHERE user_id AND revoked_at IS NULL` | `auth_service.refresh` | Only when an already-used refresh token comes back (reuse detection) |

#### `UserIdentity` (`user_identities`)

| Method (file) | SQLAlchemy call | SQL | Called by | When |
|---|---|---|---|---|
| `identity_repo.get` | `db.scalars(select(UserIdentity).where(provider == …, provider_subject == …)).first()` | `SELECT … WHERE provider AND provider_subject` | `_find_link_or_create` | **Every Google sign-in** (`GET /api/auth/oauth/google/callback`) |
| `identity_repo.add` | `db.add(UserIdentity(user_id=…, provider=…, provider_subject=…, email=…))` | `INSERT` (at commit) | `_find_link_or_create` | The **first** Google sign-in of an account (linking an existing user, or with a new user) |

**Where each change is finally saved.** Repositories never commit. Every insert and update above becomes
permanent at the `db.commit()` of the service that called it: `register_user`, `login`, `refresh`,
`logout`, `update_me`, `update_user`, `create_user`, `role_service.set_user_roles`, `sign_in_with_google`
(and `create_admin.py`). Chapter 2.3B shows the same information organised by endpoint.

### 9.4 From the screen to the database: which page, which click

This section starts from **what you do on screen**: which page, which button or link, or simply opening
the page. For each, it shows the JavaScript that runs, the request it sends, and what happens in
PostgreSQL. **C** = create (INSERT), **R** = read (SELECT), **U** = update, **D** = delete.

Two rules apply everywhere:

- Every protected request **reads** `users` (in `get_current_user`), and also the permission join if the
  endpoint needs a permission code. These reads aren't repeated in every row below.
- When a request **fails** (wrong password, 403, 404, 422…), **nothing is written**. The service raises
  before its `db.commit()`, and the session is closed without saving.

#### On `index.html` (the login page, script `auth.js`)

```mermaid
flowchart LR
    I1["① page opens<br/>auth.js → refreshAccessToken()"]
    I2["② Sign in button<br/>auth.js submit handler"]
    I3["③ Sign in with Google link<br/>(then Google's page, then the callback)"]
    RT1[("refresh_tokens")]
    U1[("users")]
    RT2[("refresh_tokens")]
    U3[("users")]
    UR3[("user_roles")]
    UI3[("user_identities")]
    RT3[("refresh_tokens")]
    I1 -->|"only if a cookie exists:<br/>U old row · C new row"| RT1
    I2 -->|"U last_login_at"| U1
    I2 -->|"C new row"| RT2
    I3 -->|"C if a new person · U last_login_at"| U3
    I3 -->|"C if a new person"| UR3
    I3 -->|"C the first time"| UI3
    I3 -->|"C new row"| RT3
    classDef trig fill:#e8f0fe,stroke:#3b6fd8,color:#111
    classDef tbl fill:#fef3e0,stroke:#c77c02,color:#111
    class I1,I2,I3 trig
    class RT1,U1,RT2,U3,UR3,UI3,RT3 tbl
```

| # | On screen | JavaScript | Request | Reads | Writes | Commits |
|:-:|---|---|---|---|---|:-:|
| ① | **The page opens** | `auth.js` top level → `refreshAccessToken()` | `POST /api/auth/refresh` | **No cookie:** nothing (`refresh` stops before any query). **With a cookie:** `refresh_tokens` (locked), `users` | With a valid cookie only: `refresh_tokens` **U** old row (`revoked_at`), **C** new row. Then the page jumps to `app.html` | 0 or 1 |
| — | The page opens with `?error=…` | `auth.js` shows a fixed message, `history.replaceState` | none | — | — | 0 |
| ② | **Sign in** button (form submit) | the submit handler → `fetch` | `POST /api/auth/login` | `users` (by email) | **Success:** `users` **U** `last_login_at` (and `password_hash` if it needs rehashing); `refresh_tokens` **C**. **Failure:** nothing | 0 or 1 |
| ③ | **Sign in with Google** link | none: it's a plain link | `GET /api/auth/oauth/google/login` (no database), then Google's page, then `GET /api/auth/oauth/google/callback` | `user_identities` (by Google `sub`), `users` (by email), `roles` (for a new person) | `users` **C** (new person) or **U** `last_login_at`; `user_roles` **C** (new person); `user_identities` **C** (first time); `refresh_tokens` **C**. Errors (`unverified_email`, `deactivated`…): nothing | 0 or 1 |

#### On `app.html` (the app page, script `app.js`)

```mermaid
flowchart LR
    A1["① page opens<br/>app.js main()"]
    A2["② Edit button on a row<br/>openEditor()"]
    A3["③ Save in the Edit dialog<br/>submit handler → api(PATCH)"]
    A4["④ Cancel in the dialog"]
    A5["⑤ Log out button<br/>click handler → logout()"]
    RT1[("refresh_tokens")]
    N2(["no request, no database"])
    U3[("users")]
    N4(["no request, no database"])
    RT5[("refresh_tokens")]
    A1 -->|"refresh: U old row · C new row<br/>then /api/me and /api/users only READ"| RT1
    A2 --> N2
    A3 -->|"U the changed fields + updated_at<br/>(is_active when an admin unticks Active)"| U3
    A4 --> N4
    A5 -->|"U revoked_at (row kept)"| RT5
    classDef trig fill:#e8f0fe,stroke:#3b6fd8,color:#111
    classDef tbl fill:#fef3e0,stroke:#c77c02,color:#111
    classDef none fill:#f1f1f1,stroke:#999,color:#555
    class A1,A2,A3,A4,A5 trig
    class RT1,U3,RT5 tbl
    class N2,N4 none
```

| # | On screen | JavaScript | Request | Reads | Writes | Commits |
|:-:|---|---|---|---|---|:-:|
| ① | **The page opens** (after login, on every reload) | `main()` → `refreshAccessToken()` | `POST /api/auth/refresh` | `refresh_tokens` (locked), `users` | `refresh_tokens` **U** old row, **C** new row | 1 |
| | | `main()` → `api("/api/me")` | `GET /api/me` | `users`, `user_roles` + `roles`, the permission join | — | 0 |
| | | `main()` → `loadUsers(me)` (only if allowed) | `GET /api/users` | `users` (everyone, or `WHERE department_id = …`) | — | 0 |
| ② | **Edit** button on a row | `openEditor(user, fields, me)` | **none**: it fills the dialog from data already loaded | — | — | 0 |
| ③ | **Save** in the Edit dialog | the submit handler → `collectChanges()` → `api(…, { method: "PATCH" })`. If nothing changed, it just closes the dialog and sends nothing | `PATCH /api/users/{user_id}` | `users` (the target), `departments` (only if the department changes) | `users` **U** the changed columns + `updated_at`. Unticking **Active** (admin only) is a **U** of `is_active = false`: deactivation | 1 |
| | | after success: `loadUsers(me)` | `GET /api/users` | `users` | — | 0 |
| ④ | **Cancel** in the dialog | closes the dialog | none | — | — | 0 |
| ⑤ | **Log out** button | the click handler → `logout()` (`accessToken = null`, then `fetch`) | `POST /api/auth/logout` | `refresh_tokens` (locked) | `refresh_tokens` **U** `revoked_at`, only if the row was still active. The row is kept | 0 or 1 |
| | | then `toLogin()` opens `index.html`, whose ① finds no cookie | `POST /api/auth/refresh` | nothing | nothing | 0 |

**Hidden extra writes:** if any `api()` call (page open, **Save**) gets a 401 because the access token
expired, `api()` first runs a refresh, which writes `refresh_tokens` **U** + **C**, and then retries the
request.

#### In Swagger (`/docs`) and the terminal: actions with no page in the app

```mermaid
flowchart LR
    S1["POST /api/auth/register"]
    S2["POST /api/users<br/>(admin)"]
    S3["PUT /api/users/{user_id}/roles<br/>(admin)"]
    S4["PATCH /api/me"]
    S5["python -m scripts.create_admin<br/>(terminal)"]
    U1[("users")]
    UR1[("user_roles")]
    U2[("users")]
    UR2[("user_roles")]
    UR3[("user_roles")]
    U4[("users")]
    U5[("users")]
    UR5[("user_roles")]
    S1 -->|"C"| U1
    S1 -->|"C employee"| UR1
    S2 -->|"C"| U2
    S2 -->|"D + C the roles list"| UR2
    S3 -->|"D all + C new roles"| UR3
    S4 -->|"U full_name, phone"| U4
    S5 -->|"C"| U5
    S5 -->|"C admin"| UR5
    classDef trig fill:#e8f0fe,stroke:#3b6fd8,color:#111
    classDef tbl fill:#fef3e0,stroke:#c77c02,color:#111
    class S1,S2,S3,S4,S5 trig
    class U1,UR1,U2,UR2,UR3,U4,U5,UR5 tbl
```

| Action | Request or command | Reads | Writes | Commits |
|---|---|---|---|:-:|
| Swagger **Authorize** | `POST /api/auth/login` | `users` | As the **Sign in** button: `users` **U**, `refresh_tokens` **C** (and the browser's cookie is replaced) | 1 |
| Register | `POST /api/auth/register` | `users` (email taken?), `roles` (`employee`) | `users` **C**; `user_roles` **C** | 1 |
| Admin creates a user | `POST /api/users` | `users`, `roles`, `departments` | `users` **C**; `user_roles` **D** + **C** | 1 |
| Admin changes roles | `PUT /api/users/{user_id}/roles` | `users`, `roles` | `user_roles` **D** (all the user's rows) + **C** | 1 |
| Edit your own name or phone | `PATCH /api/me` | `users` + joins (for the reply) | `users` **U** `full_name`, `phone` | 1 |
| View one user, list roles, profile, health | `GET /api/users/{user_id}`, `GET /api/roles`, `GET /api/me`, `GET /api/health` | yes | — | 0 |
| Set up the database | `alembic upgrade head` | — | `departments`, `roles`, `permissions`, `role_permissions` **C** (once), and `alembic_version` | — |
| Create the first admin | `python -m scripts.create_admin` | `users`, `roles` | `users` **C**; `user_roles` **C** | 1 |

**In one sentence:** in the browser, only **opening a page** (the refresh), **Sign in**, **Sign in with
Google**, **Save** and **Log out** ever write to the database. Everything else on screen only reads, or
doesn't touch the server at all.

### 9.5 How a refresh-token hash connects to a user and a session

```mermaid
flowchart LR
    U[("users · id 2<br/>Ravi")]
    A["refresh_tokens row A<br/>from login<br/>revoked_at = 10:15:01"]
    B["row B<br/>from page load<br/>revoked_at = 10:30:40"]
    C["row C<br/>from the next refresh<br/>revoked_at = NULL"]
    CK(["browser cookie<br/>refresh_token = raw C"])
    L["row L<br/>Ravi's laptop<br/>revoked_at = NULL"]
    A -->|"rotated into"| B -->|"rotated into"| C
    U -.->|"user_id = 2"| A
    U -.->|"user_id = 2"| B
    U -.->|"user_id = 2"| C
    U -.->|"user_id = 2"| L
    CK -->|"sha256 matches token_hash"| C
    classDef dead fill:#f1f1f1,stroke:#999,color:#555
    classDef live fill:#e6f4ea,stroke:#2f8f4e,color:#111
    class A,B dead
    class C,L live
```

- **One row = one session at one step.** Each row is one refresh token. Its `token_hash` identifies it,
  and its `user_id` says whose it is.
- **The browser's cookie points at exactly one row.** The server hashes the cookie value, and the UNIQUE
  `token_hash` finds the single matching row (row C).
- **One user can have several live rows,** one per browser or device (row C on the phone, row L on the
  laptop).
- **The "rotated into" arrows aren't stored anywhere.** There's no column linking A to B to C. The database
  only knows that all those rows share `user_id = 2`.

That last point has a real consequence. When reuse is detected, the code can't revoke just one chain. It
revokes **every** active row with that `user_id`, so the laptop is logged out too. That's a deliberate
trade-off of this design, not a bug.

### 9.6 How the tables support each session feature

| Feature | What the database provides | Code |
|---|---|---|
| **Token rotation** | `revoked_at` on the old row + a new INSERT, in **one transaction**. `SELECT … FOR UPDATE` locks the row, so two requests can't both rotate it. UNIQUE `token_hash` guarantees one row per token | `auth_service.refresh` |
| **Reuse detection** | Revoked rows are **kept**, so an old token still finds its row and shows `revoked_at IS NOT NULL` | `if row.revoked_at is not None` |
| **Revoke everything** | One `UPDATE … WHERE user_id = :uid AND revoked_at IS NULL`, made fast by the `user_id` index | `token_repo.revoke_all_for_user` |
| **Logout** | `revoked_at = now` on one row. The row is kept | `auth_service.logout` |
| **Session expiry** | `expires_at` on each row, compared with the current time | `if row.expires_at <= now` |
| **Account deactivation** | `users.is_active`, checked by `get_current_user` (every request), `refresh`, `login` and `sign_in_with_google`. Session rows aren't changed until they're next used | `update_user` sets it |
| **Deleting a user** (by hand only) | CASCADE removes their sessions, role links and Google links. RESTRICT stops a role still in use from being deleted | Foreign keys |

### 9.7 How each SQL operation is used in the code

| Operation | Where it happens |
|---|---|
| **SELECT** | All repository `get…`/`list…` functions; `db.get` in `get_current_user`; `db.refresh` after inserts; `SELECT 1` in `health`. `get_by_hash_for_update` adds **FOR UPDATE** (a row lock) |
| **INSERT** | `add_user` (→ `users`, sent by an explicit flush); `add_user_role` and `set_user_roles` (→ `user_roles`); `token_repo.add` (→ `refresh_tokens`); `identity_repo.add` (→ `user_identities`); the seed migration (departments, roles, permissions, links) |
| **UPDATE** | Changing attributes of a loaded object, then committing: `login`, `refresh`, `logout`, `update_me`, `update_user`, `sign_in_with_google`. Only the changed columns are sent. `revoke_all_for_user` sends one UPDATE statement directly |
| **DELETE** | **Only** `user_repo.set_user_roles` (`DELETE FROM user_roles WHERE user_id = …`). Also CASCADE (database rules), the tests' `TRUNCATE`, and the seed migration's `downgrade` |
| **FLUSH** | Explicitly **only** in `user_repo.add_user`, to get the new `id` before the role link is inserted. Every `commit()` also flushes. With `autoflush=False`, nothing is sent early by accident |
| **COMMIT** | In the services, once per successful operation: `register_user`, `login`, `refresh` (and its two "commit before raising" paths), `logout` (only if a row changed), `update_me`, `update_user`, `create_user`, `role_service.set_user_roles`, `sign_in_with_google`; plus `create_admin.py` and the test fixtures |
| **ROLLBACK** | Explicitly in `register_user` and `create_user` when the email turns out to be taken (`IntegrityError`). Implicitly whenever a request fails before its commit: `get_db` closes the session and PostgreSQL discards the work, which also releases any `FOR UPDATE` lock |

**Transactions in one sentence:** each request gets one session from `get_db`. SQLAlchemy opens a
transaction at the first query, the service's `commit()` ends it successfully, and anything not committed
when the session closes is rolled back.

### 9.8 Try it yourself in `psql`

**See the real table definitions:** `\d users`, `\d refresh_tokens`, `\d user_identities`. Look for the
indexes, the UNIQUE constraints, the `ck_users_email_lowercase` check and the foreign keys with their
`ON DELETE` rules.

**See which migration is applied:** `SELECT version_num FROM alembic_version;` (expected
`5b09919592b5`).

**Count sessions per user:**

```sql
SELECT u.email,
       count(*) FILTER (WHERE t.revoked_at IS NULL) AS active,
       count(*) FILTER (WHERE t.revoked_at IS NOT NULL) AS used_or_revoked
FROM users u LEFT JOIN refresh_tokens t ON t.user_id = u.id
GROUP BY u.email ORDER BY u.email;
```

**Watch the database refuse bad data** (use your own admin email in the first line):

```sql
INSERT INTO users (email, full_name) VALUES ('admin@example.com', 'Copy');   -- duplicate key value violates unique constraint
INSERT INTO users (email, full_name) VALUES ('Upper@Example.com', 'Caps');   -- violates check constraint "ck_users_email_lowercase"
INSERT INTO user_roles (user_id, role_id) VALUES (999999, 1);                -- violates foreign key constraint
```

All three are rejected and nothing is saved. These are the database's own safety nets under the Python
checks.


---

## 10. The whole story, from start to finish

**The scenario:** the admin opens the app and signs in. They create a new employee, Priya Sharma, in
Engineering, and give her the manager role. Then Priya signs in herself and uses the app.

```mermaid
sequenceDiagram
    actor A as Admin's browser<br/>index.html · app.html
    participant SW as Swagger /docs<br/>(same browser)
    actor P as Priya's browser<br/>(another browser)
    participant API as FastAPI<br/>routers → services
    participant DB as PostgreSQL

    rect rgb(232, 240, 254)
    Note over A,DB: STEP 1 · admin opens the site and signs in
    A->>API: GET / → index.html, auth.js, api.js · POST /refresh (no cookie) → 401
    A->>API: POST /api/auth/login (form: username, password)
    API->>DB: SELECT user · UPDATE last_login_at · INSERT refresh row A · COMMIT
    API-->>A: 200 AT_1 (ignored) + Set-Cookie RT_A
    end

    rect rgb(230, 244, 234)
    Note over A,DB: STEP 2 · app.html loads
    A->>API: POST /api/auth/refresh (Cookie RT_A)
    API->>DB: lock row A · revoke A · INSERT row B · COMMIT
    API-->>A: 200 AT_2 (kept in memory) + Set-Cookie RT_B
    A->>API: GET /api/me · GET /api/users (Bearer AT_2)
    API->>DB: SELECT user, roles, permissions · SELECT all users
    API-->>A: MeOut (admin) · list of UserOut → "Everyone"
    end

    rect rgb(254, 243, 224)
    Note over A,DB: STEP 3 · admin creates Priya and makes her a manager
    SW->>API: Authorize → POST /api/auth/login → AT_S (+ Set-Cookie RT_S)
    SW->>API: POST /api/users (Bearer AT_S, JSON: Priya, department 1, roles ["employee"])
    API->>DB: SELECT checks · INSERT users (id 12) · DELETE + INSERT user_roles · COMMIT
    API-->>SW: 201 UserOut
    SW->>API: PUT /api/users/12/roles (Bearer AT_S, JSON: roles ["manager"])
    API->>DB: DELETE user_roles WHERE user_id = 12 · INSERT (12, manager) · COMMIT
    API-->>SW: 200 {"user_id": 12, "roles": ["manager"]}
    end

    rect rgb(243, 232, 253)
    Note over A,DB: STEP 4 · Priya signs in and uses the app
    P->>API: POST /api/auth/login (her email + password)
    API->>DB: SELECT · verify against the hash from step 3 · UPDATE · INSERT row P1 · COMMIT
    API-->>P: 200 + Set-Cookie RT_P1
    P->>API: POST /api/auth/refresh → rotate P1 to P2 → AT_P
    P->>API: GET /api/me · GET /api/users (Bearer AT_P)
    API->>DB: permissions via user_roles (manager) · SELECT users WHERE department_id = 1
    API-->>P: MeOut (manager) · Engineering only → "Your department"
    end
```

Each request below is followed through the layers of the earlier chapters. Each row points to the chapter
that explains it in depth.

**Example values:** in a freshly seeded database, Engineering is department **1**, and the roles are
**admin 1, manager 2, employee 3**. Priya gets user id **12** in this example.

**Use a second browser (or a private window) for Priya.** The refresh cookie belongs to the **browser**.
Signing in as Priya in the same browser would replace the admin's cookie.

### 10.1 Step 1 — The admin opens the site and signs in

| # | Request | Frontend → JavaScript | Python path | Checks | Database | Response → screen |
|:-:|---|---|---|---|---|---|
| 1a | `GET /`, then `/css/style.css`, `/js/auth.js`, `/js/api.js` | The address bar | `StaticFiles` (`app.mount` in `main.py`) | — | — | The files. The browser runs `auth.js` as a module (Ch 1) |
| 1b | `POST /api/auth/refresh` · no cookie yet · `Origin` | `auth.js` top level → `refreshAccessToken()` | `check_origin` → `refresh` → `auth_service.refresh` | No cookie | — | **401** `No refresh token` → the form stays (Ch 5) |
| 1c | `POST /api/auth/login` · form body `username=…&password=…` | The submit handler → `fetch` | `login` → `auth_service.login` → `get_by_email` → `verify_password` → `issue_refresh_token` → `create_access_token` → `set_refresh_cookie` | Password matches the Argon2id hash; account active | SELECT `users` · UPDATE `last_login_at` · INSERT `refresh_tokens` **row A** · **COMMIT** | **200** `TokenOut` (AT_1) + `Set-Cookie: refresh_token=RT_A`. `auth.js` ignores AT_1 and opens `/app.html` (Ch 3) |

The login request as it travels:

```
POST /api/auth/login HTTP/1.1
Content-Type: application/x-www-form-urlencoded;charset=UTF-8

username=admin%40example.com&password=…
```

```
HTTP/1.1 200 OK
set-cookie: refresh_token=RT_A…; HttpOnly; Max-Age=604800; Path=/api/auth; SameSite=strict
content-type: application/json

{"access_token":"eyJ…(AT_1)","token_type":"bearer","expires_in":900}
```

### 10.2 Step 2 — `app.html` loads for the admin

| # | Request | Frontend → JavaScript | Python path | Checks | Database | Response → screen |
|:-:|---|---|---|---|---|---|
| 2a | `POST /api/auth/refresh` · `Cookie: refresh_token=RT_A` · `Origin` | `app.js` `main()` → `refreshAccessToken()` (Web Lock) | `check_origin` → `auth_service.refresh` → `get_by_hash_for_update` → `get_by_id` → `issue_refresh_token` → `create_access_token` | Origin allowed; row A found, not revoked, not expired; user active | SELECT … FOR UPDATE row A · SELECT `users` · UPDATE row A `revoked_at` · INSERT **row B** · **COMMIT** | **200** AT_2 + `Set-Cookie: RT_B`. `api.js`: `accessToken = AT_2` (Ch 5) |
| 2b | `GET /api/me` · `Authorization: Bearer AT_2` | `main()` → `api("/api/me")` | `read_me` → `get_current_user` → `build_me` | AT_2 valid; user active | SELECT `users` · role names · permission codes | **200** `MeOut`: `roles ["admin"]`, 5 permissions → top bar + `renderProfile` (Ch 8.1) |
| 2c | `GET /api/users` · Bearer AT_2 | `main()` → `loadUsers(me)` → `api(...)` | `list_users` → `get_principal` → checker → `list_visible_users` → `user_repo.list_users` | `users:read:all` ✓ | SELECT `users` · permission join · SELECT all users | **200** list of `UserOut` → "Everyone", Edit on every row except the admin's own (Ch 8.2) |

### 10.3 Step 3 — The admin creates Priya and makes her a manager

There's no create form in the app, so the admin uses Swagger at `http://127.0.0.1:8000/docs`, in the same
browser.

| # | Request | Frontend | Python path | Checks | Database | Response |
|:-:|---|---|---|---|---|---|
| 3a | **Authorize** → `POST /api/auth/login` (form) | Swagger UI | Same as 1c | Password, active | INSERT **row S** · **COMMIT** | **200** AT_S, which Swagger keeps in its memory. `Set-Cookie: RT_S` **replaces** RT_B in this browser, so row B is left active but unused until it expires |
| 3b | `POST /api/users` · Bearer AT_S · JSON (below) | **Try it out** | `create_user` → checker `users:create` → `UserCreate` → `user_service.create_user` → `resolve_roles` → `hash_password` → `add_user` → `set_user_roles` | `users:create` ✓; roles are only `["employee"]`, so the escalation guard passes; email free; role and department exist | SELECT `users`, `roles`, `departments` · INSERT `users` (**id 12**, flushed) · DELETE + INSERT `user_roles (12, 3)` · **COMMIT** · SELECT (refresh) | **201** `UserOut` (Ch 8.3) |
| 3c | `PUT /api/users/12/roles` · Bearer AT_S · `{"roles": ["manager"]}` | **Try it out** | `set_user_roles` → `manage_roles` → `UserRolesUpdate` → `role_service.set_user_roles` → `resolve_roles` → `user_repo.set_user_roles` | `roles:manage` ✓; user 12 exists; it isn't the admin; `manager` exists | SELECT `users`, `roles` · DELETE `user_roles WHERE user_id = 12` · INSERT `(12, 2)` · **COMMIT** | **200** `{"user_id": 12, "roles": ["manager"]}` (Ch 7, 8.5) |

The body of 3b:

```json
{
  "email": "priya@example.com",
  "full_name": "Priya Sharma",
  "password": "<12+ characters, not containing 'priya'>",
  "department_id": 1,
  "roles": ["employee"]
}
```

What the database now holds for Priya:

- `users`: id 12, `email = "priya@example.com"`, `password_hash = "$argon2id$…"`, `department_id = 1`,
  `is_active = true`, `last_login_at = NULL`
- `user_roles`: `(12, 2)`, meaning manager

The admin's People table shows Priya the next time it loads, because it's only fetched when the page opens
and after a **Save**.

### 10.4 Step 4 — Priya signs in and uses the app (in her own browser)

| # | Request | Frontend → JavaScript | Python path | Checks | Database | Response → screen |
|:-:|---|---|---|---|---|---|
| 4a | `POST /api/auth/refresh` (no cookie) | `auth.js` top level | `auth_service.refresh` | No cookie | — | **401** → the form stays |
| 4b | `POST /api/auth/login` · form | Submit handler | As in 1c | `verify_password` against the hash made in **3b**; active | SELECT · UPDATE `last_login_at` (no longer NULL) · INSERT **row P1** · **COMMIT** | **200** + `Set-Cookie: RT_P1` → `/app.html` |
| 4c | `POST /api/auth/refresh` · Cookie RT_P1 | `main()` → `refreshAccessToken()` | As in 2a | Row P1 valid; user active | Revoke P1 · INSERT **row P2** · **COMMIT** | **200** AT_P (memory) + `Set-Cookie: RT_P2` |
| 4d | `GET /api/me` · Bearer AT_P | `main()` → `api` | `read_me` → `build_me` | AT_P valid | SELECT · role names → `["manager"]` · codes → `profile:update`, `users:read:dept`, `users:update:dept` | **200** `MeOut` → top bar "Priya Sharma · manager". The role change from **3c** is already in effect, because permissions are read fresh |
| 4e | `GET /api/users` · Bearer AT_P | `loadUsers(me)` → `api` | `list_users` → checker (`users:read:dept` ✓) → `list_visible_users` → `list_users_in_department(db, 1)` | Manager scope = her own department | SELECT `users WHERE department_id = 1 ORDER BY id` | **200** → "Your department", Engineering only. Edit on teammates' rows; the dialog shows **Phone** and **Job title** only (`MANAGER_FIELDS`) |

From here, Priya can edit a teammate's job title (Ch 8.4). If she tried `is_active`, a Sales colleague, or
her own row, she'd get 403, 404 and 403 (Ch 7).

### 10.5 The token ledger

| Token | Created in | By | Stored where | What happened to it |
|---|---|---|---|---|
| AT_1 | 1c | `create_access_token` | Nowhere: `auth.js` ignored it | Expired unused |
| RT_A | 1c | `new_refresh_token` | Admin's cookie; **hash** in row A | Rotated in 2a (row A revoked) |
| AT_2 | 2a | `create_access_token` | Admin's `api.js` memory | Used for 2b and 2c; replaced at the next refresh |
| RT_B | 2a | `new_refresh_token` | Admin's cookie; hash in row B | Cookie replaced in 3a; row B stays active, unused, until it expires |
| AT_S | 3a | `create_access_token` | Swagger's page memory | Used for 3b and 3c |
| RT_S | 3a | `new_refresh_token` | Admin's cookie now; hash in row S | The admin's next refresh will rotate it |
| RT_P1 | 4b | `new_refresh_token` | Priya's cookie; hash in row P1 | Rotated in 4c |
| AT_P / RT_P2 | 4c | both creators | Priya's memory / Priya's cookie (hash in row P2) | Her current session |

No access token appears in the database at any point. Every refresh token appears there **only** as a
hash.

### 10.6 The database at the end

| Table | Rows that this story added or changed |
|---|---|
| `users` | Admin: `last_login_at` updated twice (1c, 3a). Priya: inserted (3b), `last_login_at` set (4b) |
| `user_roles` | `(12, 3)` inserted in 3b, deleted in 3c; `(12, 2)` inserted in 3c |
| `refresh_tokens` | Admin: A (revoked), B (active, orphaned), S (active, in the cookie). Priya: P1 (revoked), P2 (active) |
| `roles`, `permissions`, `role_permissions`, `departments` | Only read |
| `user_identities` | Untouched (nobody used Google) |

### 10.7 How the story connects every chapter

| Moment in the story | Concept | Chapter |
|---|---|---|
| Files served, scripts run as modules | The big picture, data formats | 1 |
| Each request's path from file to file | The file map, the request lifecycle | 2 |
| 1c, 3a, 4b | Password login | 3 |
| AT_1, AT_2, AT_S, AT_P | The access token | 4 |
| RT_A → RT_B, P1 → P2, the cookie replaced in 3a | The refresh token, rotation | 5 |
| (not used here) | Google sign-in | 6 |
| `users:create`, the escalation guard, `roles:manage`, the department scope | Authorization | 7 |
| 2b, 2c, 3b, 3c, 4d, 4e | CRUD | 8 |
| Rows inserted, updated, revoked; one commit each | The database | 9 |

### 10.8 Run the story yourself

1. **Admin:** in your normal browser, open `http://127.0.0.1:8000/` with DevTools → **Network** open and
   **Preserve log** ticked. Sign in, and watch 1b → 1c → 2a → 2b → 2c appear in order.
2. **Create Priya:** open `/docs`, **Authorize**, and run `POST /api/users` with the body above. Note the
   `id` in the response, then run `PUT /api/users/{id}/roles` with `{"roles": ["manager"]}`.
3. **Priya:** in a **private window** or another browser, sign in as `priya@example.com`. You'll see "Your
   department" with only Engineering, and the Edit dialog offering Phone and Job title.
4. **Check the database:**
   ```sql
   SELECT u.id, u.email, r.name AS role, u.department_id, u.last_login_at
   FROM users u JOIN user_roles ur ON ur.user_id = u.id JOIN roles r ON r.id = ur.role_id
   WHERE u.email = 'priya@example.com';

   SELECT user_id, count(*) FILTER (WHERE revoked_at IS NULL) AS active,
          count(*) FILTER (WHERE revoked_at IS NOT NULL) AS revoked
   FROM refresh_tokens GROUP BY user_id;
   ```
