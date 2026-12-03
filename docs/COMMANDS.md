# Auth POC — Commands

Every command you need to set up, run, inspect, test and debug the Auth POC on **Windows** (VS Code terminal,
**PowerShell**), from the project folder `C:\dev\auth-poc` unless stated otherwise.

**Conventions**
- `YOUR-…` = replace with your own value. **Never paste real passwords or tokens into chats or tickets.**
- "venv on" = the virtual environment is activated (your prompt starts with `(.venv)`).
- Run psql SQL either inside `psql` (end each statement with `;`) or with `psql … -c "…"`.

## Contents
1. [Python environment](#1-python-environment) · 2. [Virtual environment](#2-virtual-environment) ·
3. [Dependencies](#3-dependency-installation) · 4. [PostgreSQL](#4-postgresql) · 5. [Database creation](#5-database-creation) ·
6. [Database inspection](#6-database-inspection) · 7. [Alembic](#7-alembic-migrations) · 8. [Seed data](#8-seed-data) ·
9. [Admin creation](#9-admin-creation) · 10. [FastAPI server](#10-fastapi-server) · 11. [Swagger UI](#11-swagger-ui) ·
12. [Pytest](#12-pytest) · 13. [Individual tests](#13-individual-test-execution) · 14. [Test database](#14-test-database) ·
15. [Git](#15-git) · 16. [Troubleshooting](#16-troubleshooting) · 17. [Development and debugging](#17-development-and-debugging)

---

## 1. Python environment

| Command | What it does | When | Expected result |
|---|---|---|---|
| `python --version` | Shows the Python version on your PATH | After installing Python; when something behaves oddly | `Python 3.12.x` |
| `where.exe python` | Lists every `python.exe` Windows can find, in order | To see which Python runs (in PowerShell, plain `where` is a different command — use `where.exe`) | With venv on, the first line ends in `\.venv\Scripts\python.exe` |
| `py -0` | Lists Pythons installed via the Python launcher | If several versions are installed | e.g. ` -V:3.12 *` |
| `python -c "import sys; print(sys.executable)"` | Prints the exact interpreter in use | To confirm the venv is active | `C:\dev\auth-poc\.venv\Scripts\python.exe` |

## 2. Virtual environment

| Command | What it does | When | Expected result |
|---|---|---|---|
| `python -m venv .venv` | Creates the private package folder `.venv` | Once, on a fresh checkout | A `.venv` folder appears; no output |
| `.venv\Scripts\Activate.ps1` | Activates the venv in **PowerShell** | Every new terminal | Prompt starts with `(.venv)` |
| `.venv\Scripts\activate.bat` | Activates the venv in **cmd.exe** | If you use cmd instead | `(.venv)` prompt |
| `deactivate` | Leaves the venv | When finished | `(.venv)` disappears |

If activation fails with *"running scripts is disabled on this system"*, allow local scripts for your user
(once):
```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```
Expect a confirmation prompt; answer `Y`. Then activate again.

**VS Code:** `Ctrl+Shift+P` → *Python: Select Interpreter* → choose `.venv`. New terminals then activate it automatically.

**Rebuild a broken venv** (deletes the folder — only packages, not your code):
```powershell
deactivate
Remove-Item -Recurse -Force .venv
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## 3. Dependency installation

| Command | What it does | When | Expected result |
|---|---|---|---|
| `python -m pip install --upgrade pip` | Updates pip itself | After creating the venv | `Successfully installed pip-…` or "already satisfied" |
| `pip install -r requirements.txt` | Installs the exact versions the project uses | Fresh setup; after pulling changes | `Successfully installed …` (fastapi, uvicorn, sqlalchemy, …) |
| `pip list` | Lists installed packages | To check what's installed | Table including `fastapi 0.165.0`, `SQLAlchemy 2.1.9`, `Authlib 1.9.10`, `pytest 9.2.0` |
| `pip show fastapi` | Details for one package | To check a version | `Name: fastapi` `Version: 0.165.0` |
| `pip check` | Verifies no broken requirements | After installing/upgrading | `No broken requirements found.` |
| `pip install <package>` then `pip freeze > requirements.txt` | Adds a package and records the new exact versions | Only when you deliberately add a dependency | `requirements.txt` updated |

## 4. PostgreSQL

| Command | What it does | When | Expected result |
|---|---|---|---|
| `psql --version` | Confirms `psql` is on PATH | After installing PostgreSQL | `psql (PostgreSQL) 18.x` |
| `Get-Service -Name postgresql*` | Shows the PostgreSQL Windows service and its status | When the app can't reach the DB | `Running  postgresql-x64-18 …` (note the exact name) |
| `Start-Service postgresql-x64-18` | Starts the service (**run PowerShell as Administrator**; use the name from `Get-Service`) | If the status is `Stopped` | Status becomes `Running` |
| `Restart-Service postgresql-x64-18` | Restarts PostgreSQL (Administrator) | After changing PostgreSQL config | No output; service running |
| `psql -U postgres` | Opens psql as the superuser (asks for the postgres password) | Creating users/databases | `postgres=#` prompt |
| `psql -U aiden_user -d db_auth` | Opens psql as the app user on the app database | Inspecting data | `db_auth=>` prompt |

If `psql` is "not recognized", add `C:\Program Files\PostgreSQL\18\bin` to your **user PATH** (Windows
Settings → *Edit environment variables for your account* → `Path` → *New*), then restart VS Code.

**Inside psql:**

| Meta-command | What it does |
|---|---|
| `\conninfo` | Which database/user/host you're connected to |
| `\l` | List databases |
| `\c db_auth_test` | Switch database |
| `\dt` | List tables |
| `\d users` | Columns, indexes, constraints of a table |
| `\du` | List roles (database users) |
| `\x` | Toggle expanded (vertical) output for wide rows |
| `\q` | Quit |

## 5. Database creation

Run as the superuser (each asks for the `postgres` password).

| Command | What it does | When | Expected result |
|---|---|---|---|
| `psql -U postgres -c "CREATE USER aiden_user WITH PASSWORD 'YOUR-DB-PASSWORD';"` | Creates the app's login role | Fresh machine, if the role doesn't exist | `CREATE ROLE` |
| `psql -U postgres -c "CREATE DATABASE db_auth OWNER aiden_user;"` | Creates the application database | Fresh setup | `CREATE DATABASE` |
| `psql -U postgres -c "CREATE DATABASE db_auth_test OWNER aiden_user;"` | Creates the separate test database | Before running pytest the first time | `CREATE DATABASE` |
| `psql -U aiden_user -d db_auth -c "SELECT 1;"` | Proves the app user can connect | After creating | A one-row result `1` |

Then put the matching URL in `.env`:
```
DATABASE_URL=postgresql+psycopg://aiden_user:YOUR-DB-PASSWORD@localhost:5432/db_auth
```
If the password contains special characters such as `@`, `:`, `/` or `%`, URL-encode them (e.g. `@` → `%40`).

**Start the dev database from scratch** (⚠️ deletes **all** data in `db_auth`; stop Uvicorn first, or you'll
get "database is being accessed by other users"):
```powershell
psql -U postgres -c "DROP DATABASE db_auth;"
psql -U postgres -c "CREATE DATABASE db_auth OWNER aiden_user;"
alembic upgrade head
python -m scripts.create_admin
```

## 6. Database inspection

Open `psql -U aiden_user -d db_auth`, then:

**Users with department and roles**
```sql
SELECT u.id, u.email, d.name AS department, r.name AS role, u.is_active, u.last_login_at
FROM users u
LEFT JOIN departments d ON d.id = u.department_id
LEFT JOIN user_roles ur ON ur.user_id = u.id
LEFT JOIN roles r ON r.id = ur.role_id
ORDER BY u.id;
```
`LEFT JOIN` keeps users without a department or role. Expect one row per (user, role).

**Effective permissions of one user** (the same join the app uses)
```sql
SELECT DISTINCT p.code
FROM permissions p
JOIN role_permissions rp ON rp.permission_id = p.id
JOIN user_roles ur ON ur.role_id = rp.role_id
JOIN users u ON u.id = ur.user_id
WHERE u.email = 'neha@example.com'
ORDER BY p.code;
```
Employee → `profile:update` only.

**Role → permission matrix**
```sql
SELECT r.name AS role, p.code
FROM roles r
LEFT JOIN role_permissions rp ON rp.role_id = r.id
LEFT JOIN permissions p ON p.id = rp.permission_id
ORDER BY r.name, p.code;
```

**Latest refresh-token sessions** (never shows the raw token)
```sql
SELECT id, user_id, left(token_hash, 12) AS hash_start, created_at, expires_at, revoked_at
FROM refresh_tokens
ORDER BY id DESC
LIMIT 10;
```
Active session = `revoked_at` is empty and `expires_at` is in the future.

**Active sessions per user**
```sql
SELECT u.email, count(*) AS active_sessions
FROM refresh_tokens t JOIN users u ON u.id = t.user_id
WHERE t.revoked_at IS NULL AND t.expires_at > now()
GROUP BY u.email;
```

**Google-linked accounts**
```sql
SELECT u.id, u.email, u.password_hash IS NULL AS google_only, i.provider, left(i.provider_subject, 6) AS sub_start
FROM user_identities i JOIN users u ON u.id = i.user_id;
```

**Departments (ids are what the UI shows)**
```sql
SELECT id, name FROM departments ORDER BY id;
```

**Migration version**
```sql
SELECT version_num FROM alembic_version;
```
Expected: `5b09919592b5`.

**One-liners from PowerShell**
```powershell
psql -U aiden_user -d db_auth -c "SELECT count(*) FROM users;"
psql -U aiden_user -d db_auth -c "\dt"
```

## 7. Alembic migrations

Run from the project folder with the venv on (Alembic reads `DATABASE_URL` from `.env` via `alembic/env.py`).

| Command | What it does | When | Expected result |
|---|---|---|---|
| `alembic current` | Shows the revision the database is on | Any time | `5b09919592b5 (head)` |
| `alembic heads` | Shows the newest revision in the code | Before upgrading | `5b09919592b5 (head)` |
| `alembic history --verbose` | Lists all revisions in order | To understand the chain | 4 revisions: `2c26d4ee163e → b64af6a1b71d → 877318c56a87 → 5b09919592b5` |
| `alembic upgrade head` | Applies all missing migrations (tables **and** seed data) | Fresh DB; after pulling new migrations | `INFO [alembic.runtime.migration] Running upgrade … -> …` lines; nothing if already current |
| `alembic upgrade head --sql` | Prints the SQL that would run, **without** touching the DB (offline mode) | To review DDL | `CREATE TABLE departments (…)` … |
| `alembic downgrade -1` | Undoes the most recent migration | Rarely, in development | `Running downgrade 5b09919592b5 -> 877318c56a87` |
| `alembic revision --autogenerate -m "describe change"` | Compares models with the DB and **writes** a new migration file (doesn't apply it) | After changing a model | `Generating …\alembic\versions\2026_…_describe_change.py ... done` — review the file, then `alembic upgrade head` |
| `alembic check` | Reports whether the models and the DB differ | Before committing model changes | `No new upgrade operations detected.` |

⚠️ `alembic downgrade base` drops **every** table and all data — development only.

## 8. Seed data

The seed data (3 departments, 3 roles, 7 permissions, role→permission links) is **migration
`5b09919592b5`**. There is no separate seed command:

| Command | What it does | When | Expected result |
|---|---|---|---|
| `alembic upgrade head` | Inserts the seed rows (once) | Fresh database | `Running upgrade 877318c56a87 -> 5b09919592b5, seed departments roles and permissions` |
| `psql -U aiden_user -d db_auth -c "SELECT name FROM roles ORDER BY name;"` | Checks the roles exist | After upgrading | `admin`, `employee`, `manager` |
| `psql -U aiden_user -d db_auth -c "SELECT code FROM permissions ORDER BY code;"` | Checks the permissions | After upgrading | 7 codes |

**Re-running the seed** (`alembic downgrade 877318c56a87` then `alembic upgrade head`) only works when **no
user has a role**: `user_roles.role_id` is `ON DELETE RESTRICT`, so deleting roles in use fails with a
foreign-key error. On a database with users, use the "from scratch" steps in §5 instead.

## 9. Admin creation

```powershell
python -m scripts.create_admin
```
- **Does:** asks for email, full name and the password twice (hidden), validates them with the same rules as
  registration, creates the user with the `admin` role.
- **When:** once per fresh database (or to recover if no admin is left).
- **Expect:** `Admin created: admin@example.com (id 1)`.
- **Errors:** `Passwords do not match.` · `Invalid input: password: String should have at least 12 characters`
  · `A user with this email already exists.` · `The 'admin' role is missing. Run: alembic upgrade head`
  · `ModuleNotFoundError: No module named 'app'` → you ran `python scripts/create_admin.py` or are in the wrong
  folder; use `python -m …` from the project root.

## 10. FastAPI server

| Command | What it does | When | Expected result |
|---|---|---|---|
| `uvicorn app.main:app --reload` | Starts the server on `http://127.0.0.1:8000`; restarts automatically when a `.py` file changes | Daily development (keep this terminal open) | `Uvicorn running on http://127.0.0.1:8000` … `Application startup complete.` |
| `python -m uvicorn app.main:app --reload` | Same, if `uvicorn` isn't found on PATH | When "uvicorn is not recognized" | Same output |
| `uvicorn app.main:app` | Starts without auto-reload | Demos | Same, without `Will watch for changes` |
| `uvicorn app.main:app --reload --log-level debug` | More detailed server logs | Debugging | Extra `DEBUG` lines |
| `Ctrl+C` (in the server terminal) | Stops the server | To stop or before restarting | `Shutting down` … `Finished server process` |

- **Restart** after editing `.env` (it's only read at startup; `--reload` only watches `.py` files): `Ctrl+C`,
  then run the command again.
- ⚠️ **Keep port 8000 and host `127.0.0.1`.** The Origin allowlist (`ALLOWED_ORIGINS`) and the Google redirect
  URI expect `http://127.0.0.1:8000` (or `localhost:8000`). On another port, `/api/auth/refresh` answers
  **403 Origin not allowed** and Google sign-in fails unless you update those settings.

**Port 8000 already in use / an old server still answering**
```powershell
netstat -ano | findstr :8000
```
Shows lines ending in a PID; more than one `LISTENING` line means an old server is still running. Stop it:
```powershell
taskkill /PID 12345 /F
```
(Use your PID.) Expected: `SUCCESS: The process with PID 12345 has been terminated.`

**Quick checks while it runs (second terminal)**
```powershell
curl.exe http://127.0.0.1:8000/api/health
```
Expected: `{"status":"ok","database":"ok"}` (`{"status":"error","database":"unreachable"}` with 503 = DB problem).
Use `curl.exe`, not `curl` — in Windows PowerShell `curl` is an alias for a different command.

## 11. Swagger UI

| URL | What it is |
|---|---|
| `http://127.0.0.1:8000/` | The app's login page |
| `http://127.0.0.1:8000/app.html` | The app page (redirects to login if there's no session) |
| `http://127.0.0.1:8000/docs` | **Swagger UI**: try every endpoint |
| `http://127.0.0.1:8000/redoc` | ReDoc: read-only API documentation |
| `http://127.0.0.1:8000/openapi.json` | The raw API description Swagger draws from |

**Log in inside Swagger:** click **Authorize 🔒** → `username` = email, `password` = password, leave
client_id/secret empty → **Authorize** → **Close**. Padlocks close; protected endpoints now send the Bearer
token. Reloading `/docs` forgets it; the token expires after 15 minutes.

## 12. Pytest

Prerequisites: `db_auth_test` exists (§14) and `.env` has `TEST_DATABASE_URL` pointing to it. The server
doesn't need to be running.

| Command | What it does | When | Expected result |
|---|---|---|---|
| `pytest` | Runs all tests quietly (`-q` from `pytest.ini`) | Before and after every change | `..................` then `18 passed in …s` |
| `pytest -v` | One line per test with its name | To see what ran | `tests/test_smoke.py::test_health PASSED` … |
| `pytest -x` | Stops at the first failure | While fixing a bug | Stops early on failure |
| `pytest --lf` | Re-runs only the tests that failed last time | After a fix | Only those tests |
| `pytest -k reuse` | Runs tests whose names contain "reuse" | Focusing on a feature | `1 passed, 17 deselected` |
| `pytest -s` | Shows `print()` output | Debugging inside a test | Your prints appear |
| `pytest --collect-only` | Lists tests without running them | To check discovery | 18 test ids |
| `pytest --durations=5` | Shows the 5 slowest tests | Performance curiosity | A "slowest durations" table |

## 13. Individual test execution

| Command | Runs |
|---|---|
| `pytest tests/test_smoke.py` | The 2 smoke tests |
| `pytest tests/test_sessions.py` | The 6 session tests |
| `pytest tests/test_authorization.py` | The 10 authorization tests |
| `pytest tests/test_sessions.py::test_logout_revokes_token_and_clears_cookie` | Exactly one test |
| `pytest tests/test_authorization.py::test_users_create_cannot_be_used_to_make_an_admin -v` | One test, verbose |
| `pytest tests/test_authorization.py -k "manager"` | Authorization tests with "manager" in the name |

Test names: see TESTING_GUIDE.md or run `pytest --collect-only`.

## 14. Test database

| Command | What it does | When | Expected result |
|---|---|---|---|
| `psql -U postgres -c "CREATE DATABASE db_auth_test OWNER aiden_user;"` | Creates it | Once | `CREATE DATABASE` |
| `(Select-String -Path .env -Pattern '^TEST_DATABASE_URL=').Count` | Checks the `.env` line exists **without printing it** | When pytest says "Set TEST_DATABASE_URL…" | `1` |
| `psql -U aiden_user -d db_auth_test -c "\dt"` | Shows the tables pytest built | After the first run | 9 tables incl. `alembic_version` |
| `psql -U aiden_user -d db_auth_test -c "SELECT count(*) FROM roles;"` | Checks seed data in the test DB | After the first run | `3` |
| `psql -U postgres -c "DROP DATABASE db_auth_test;"` then the CREATE command | Resets the test DB completely | If it gets into a strange state | Recreated empty; next `pytest` rebuilds it |

The `.env` line looks like (your password):
```
TEST_DATABASE_URL=postgresql+psycopg://aiden_user:YOUR-DB-PASSWORD@localhost:5432/db_auth_test
```
The name **must** contain `db_auth_test`, or the tests refuse to run (they empty the `users` table).

## 15. Git

| Command | What it does | When | Expected result |
|---|---|---|---|
| `git init` | Starts a repository in the folder | Once | `Initialized empty Git repository in …` |
| `git status` | Shows changed/untracked files | Before every commit | `.env` and `.venv/` must **not** be listed |
| `git check-ignore -v .env` | Proves `.env` is ignored and by which rule | Before the first commit | `.gitignore:5:.env	.env` |
| `git add .` | Stages all non-ignored files | Before committing | No output |
| `git commit -m "Describe the change"` | Saves a snapshot | After tests pass | `[main …] Describe the change` |
| `git log --oneline` | Lists commits | Any time | One line per commit |
| `git diff` | Shows unstaged changes line by line | Reviewing your edits | Diff output |
| `git restore app/services/user_service.py` | Discards uncommitted changes to one file | After a "break it on purpose" experiment | File back to the last commit |

💡 `.gitignore` currently ignores `.venv/`, `.env` and `__pycache__/` only. Consider also adding
`.pytest_cache/` (test cache) and deciding whether the `Claude outputs/` folder belongs in the repository.

## 16. Troubleshooting

| Symptom | Command / action | What to look for |
|---|---|---|
| App won't start: `Field required` / `at least 32 characters` | Command **A** below | Expect `3`; then check each secret is ≥32 characters |
| Health returns 503 | `Get-Service -Name postgresql*` and `psql -U aiden_user -d db_auth -c "SELECT 1;"` | Service `Running`; login works (wrong password in `DATABASE_URL` shows `password authentication failed`) |
| `psql` not recognized | Add `C:\Program Files\PostgreSQL\18\bin` to PATH; restart VS Code | `psql --version` works |
| `ModuleNotFoundError: No module named 'app'` | `Get-Location` | Must be `C:\dev\auth-poc`; use `python -m …` for scripts |
| `uvicorn` / `alembic` / `pytest` not recognized | `where.exe python` | venv not active → `.venv\Scripts\Activate.ps1` |
| Endpoint missing in Swagger | `curl.exe http://127.0.0.1:8000/openapi.json` and command **B** below | More than one `LISTENING` line = old server still running → `taskkill` (§10) |
| `/refresh` says "No refresh token" right after login | `(Select-String -Path .env -Pattern '^REFRESH_COOKIE_SECURE=false').Count` | Expect `1`; restart; use `127.0.0.1` everywhere (not `localhost`) |
| `/refresh` returns 403 "Origin not allowed" | Check the address bar host/port | Must be `127.0.0.1:8000` or `localhost:8000` |
| Google not working | `python -c "from app.core.oauth import google_enabled; print(google_enabled())"` | `True`; if `False`, `GOOGLE_CLIENT_ID/SECRET` are missing |
| Check non-secret settings | `python -c "from app.core.config import settings; print(settings.refresh_cookie_secure, settings.allowed_origins, settings.google_redirect_uri)"` | e.g. `False ['http://127.0.0.1:8000', 'http://localhost:8000'] http://127.0.0.1:8000/api/auth/oauth/google/callback` |
| Tests refuse to start | `(Select-String -Path .env -Pattern '^TEST_DATABASE_URL=.*db_auth_test').Count` | `1` |

**A — check the required `.env` lines exist (prints only a count):**
```powershell
(Select-String -Path .env -Pattern '^(DATABASE_URL|JWT_SECRET_KEY|SESSION_SECRET_KEY)=').Count
```

**B — who is listening on port 8000:**
```powershell
netstat -ano | findstr :8000
```

⚠️ Don't print `settings.database_url`, secrets or `.env` to the terminal if anyone can see your screen.

## 17. Development and debugging

**Generate a secret** (for `JWT_SECRET_KEY`, `SESSION_SECRET_KEY` — use different values):
```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
```
Expect ~43 random characters.

**Log in from PowerShell and call `/api/me`** (form data, like the browser):
```powershell
$r = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/auth/login -Body @{ username = "neha@example.com"; password = "YOUR-PASSWORD" }
$h = @{ Authorization = "Bearer $($r.access_token)" }
Invoke-RestMethod -Uri http://127.0.0.1:8000/api/me -Headers $h
```
Expect Neha's profile with `roles` and `permissions`. (`Invoke-RestMethod` sends a hashtable body as form data.)

**The same with curl.exe**, showing status and headers:
```powershell
curl.exe -i -X POST http://127.0.0.1:8000/api/auth/login --data-urlencode "username=neha@example.com" --data-urlencode "password=YOUR-PASSWORD"
curl.exe -i http://127.0.0.1:8000/api/me -H "Authorization: Bearer PASTE_ACCESS_TOKEN"
```
`-i` shows the status line and headers (look for `set-cookie: refresh_token=…; HttpOnly; Path=/api/auth; SameSite=strict`).

**Read a JWT's payload locally** (no signature check — for inspection only; never paste tokens into websites):
```powershell
python -c "import jwt,sys; print(jwt.decode(sys.argv[1], options={'verify_signature': False}))" PASTE_ACCESS_TOKEN
```
Expect `{'sub': '3', 'type': 'access', 'iat': …, 'exp': …, 'jti': '…'}`.

**Find the database row of a refresh cookie** (copy the value from DevTools → Application → Cookies):
```powershell
python -c "import hashlib,sys; print(hashlib.sha256(sys.argv[1].encode()).hexdigest())" PASTE_COOKIE_VALUE
```
Then in psql: `SELECT id, user_id, revoked_at FROM refresh_tokens WHERE token_hash = 'PASTE_HASH';`

**Simulate attacks**
```powershell
curl.exe -i -X POST http://127.0.0.1:8000/api/auth/refresh -H "Origin: https://evil.example"
curl.exe -i -X POST http://127.0.0.1:8000/api/auth/refresh -H "Cookie: refresh_token=PASTE_OLD_VALUE"
curl.exe -i -X POST http://127.0.0.1:8000/api/auth/refresh
```
Expect **403** `Origin not allowed`; **401** `Refresh token reuse detected…` (for an already-used value);
**401** `No refresh token`.

**Make access tokens expire quickly:** in `.env` set `ACCESS_TOKEN_EXPIRE_MINUTES=1`, restart Uvicorn, test,
then set it back to `15` and restart.

**Deactivate / reactivate in SQL** (for testing):
```sql
UPDATE users SET is_active = false WHERE email = 'neha@example.com';
UPDATE users SET is_active = true  WHERE email = 'neha@example.com';
```

**Make someone a manager in Engineering via SQL** (test setup; the API way is `PUT /api/users/{id}/roles`):
```sql
BEGIN;
UPDATE users SET department_id = (SELECT id FROM departments WHERE name = 'Engineering')
WHERE email = 'ravi@example.com';
UPDATE user_roles SET role_id = (SELECT id FROM roles WHERE name = 'manager')
WHERE user_id = (SELECT id FROM users WHERE email = 'ravi@example.com');
COMMIT;
```
Expect `UPDATE 1`, `UPDATE 1`; if any shows `UPDATE 0` or `ERROR`, type `ROLLBACK;` instead of `COMMIT;`.

**Call a repository function from Python** (uses `.env`'s database):
```powershell
python -c "from app.db.session import SessionLocal; from app.repositories import user_repo; db = SessionLocal(); print(user_repo.get_permission_codes(db, 1)); db.close()"
```
Expect a list such as `['profile:update', 'roles:manage', 'users:create', 'users:read:all', 'users:update:all']`.

**Browser DevTools (F12)**
| Tab | Use |
|---|---|
| Network (tick *Preserve log*) | See every request/response, status, `set-cookie`, the `/refresh` → `/api/me` sequence |
| Application → Cookies → `http://127.0.0.1:8000` | See `refresh_token` (HttpOnly ✓, Path `/api/auth`) and `oauth_session` |
| Console | `document.cookie` (refresh token absent = HttpOnly works); `const {api} = await import("/js/api.js")` to call the API as the logged-in page |
