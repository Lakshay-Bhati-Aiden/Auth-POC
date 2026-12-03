# Auth POC — Security Design

> Why each security technology and design choice exists, what attack it stops, exactly where it lives in the
> code, and what breaks if it's done wrong. ✅ = implemented · 💡 = recommended, not implemented.

## Contents
1. [Threat model in one page](#1-threat-model-in-one-page)
2. [Credentials and secrets](#2-credentials-and-secrets) — Argon2id · JWT/HS256 · SHA-256 token hashing · `secrets`
3. [Cookies, CSRF and XSS](#3-cookies-csrf-and-xss) — HttpOnly · Secure · SameSite · Origin · CSRF · XSS
4. [External login](#4-external-login) — OAuth 2.0 · OpenID Connect · PKCE · state and nonce
5. [Sessions](#5-sessions) — access-token expiry · refresh rotation · reuse detection
6. [Authorization](#6-authorization) — RBAC · department restrictions · field-level authorization · mass assignment
7. [Defence in depth — where each attack is stopped](#7-defence-in-depth--where-each-attack-is-stopped)
8. [Known gaps and production improvements](#8-known-gaps-and-production-improvements)

---

## 1. Threat model in one page

| Asset | Who might attack it | Main protections |
|---|---|---|
| Passwords | Someone who steals a database copy | Argon2id hashes, no plaintext anywhere |
| Sessions | Someone who steals a token (XSS, malware, a leaked log) | Short access tokens; HttpOnly refresh cookie; rotation + reuse detection; hashed storage |
| Other users' data | A logged-in user exploring the API (changing ids in URLs) | Permission check, department scope with 404, field rules |
| Admin powers | A user trying to promote themselves | No `roles` field in self-service schemas; `roles:manage` checks; self guards; escalation check |
| The browser session | A malicious website the user visits (CSRF) | SameSite=Strict, Origin allowlist, Bearer headers for API calls |
| The page itself | Injected script (XSS) | `textContent` rendering, no inline scripts, fixed error messages |
| Google sign-in | Forged callbacks, intercepted codes, replayed tokens, unverified emails | state, PKCE, nonce, ID-token validation, `email_verified`, `sub` matching |

**Guiding principles used throughout:** the server never trusts the browser; **allowlists** over
blocklists; **fail closed** (when unsure, deny); one rule in one place; secrets only in `.env`.

---

## 2. Credentials and secrets

### 2.1 Argon2id ✅
1. **What it means:** a password-hashing algorithm designed to be **slow** and **memory-hard**, with a random
   **salt** per hash. "id" combines resistance to GPU cracking and side-channel attacks.
2. **Problem it addresses:** if the `users` table leaks, attackers try billions of guesses per second against
   fast hashes. Argon2id makes each guess expensive; salts stop pre-computed tables and identical hashes for
   identical passwords.
3. **How we use it:** `PasswordHasher()` (argon2-cffi defaults: Argon2id, 3 iterations, 64 MiB, 4 lanes).
   Passwords are hashed at registration, admin creation and admin user creation; verified at login; silently
   upgraded with `needs_rehash`. A **dummy hash** is verified for unknown emails so timing doesn't reveal which
   accounts exist. Password length is capped at 128 to stop "hash a 10 MB password" denial of service.
4. **Implemented in:** `app/core/security.py` (`hash_password`, `verify_password`, `needs_rehash`);
   `app/services/auth_service.py` (`register_user`, `login`, `_DUMMY_HASH`); `user_service.create_user`;
   `scripts/create_admin.py`; limits in `schemas/auth.py`.
5. **If done wrong:** plain SHA-256/MD5 → leaked hashes cracked in hours; no dummy verify → attackers learn
   valid emails from response times; catching only some exceptions in `verify_password` → a corrupted hash
   could crash login (500) instead of failing safely.

### 2.2 JWT and HS256 ✅
1. **What it means:** a JSON Web Token is `header.payload.signature`, base64url-encoded. HS256 = the
   signature is HMAC-SHA256 with a shared server secret. Anyone can **read** it; only the server can **create
   or change** it.
2. **Problem it addresses:** proving "this request comes from user 7" on every call without a database
   session lookup for the token itself.
3. **How we use it:** claims `sub` (user id), `type="access"`, `iat`, `exp` (+15 min), `jti`. Decoding pins
   `algorithms=["HS256"]` (blocks `alg: none` / algorithm-confusion tricks), requires `exp, iat, sub, type`,
   and rejects any `type` other than `access`. **No roles/permissions inside** — they're loaded from the
   database on every request, so changes apply instantly. The secret must be ≥32 characters or the app won't
   start.
4. **Implemented in:** `app/core/security.py` (`create_access_token`, `decode_access_token`);
   `app/dependencies/auth.py` (`get_current_user`); `app/core/config.py` (`jwt_secret_key`, `jwt_algorithm`).
5. **If done wrong:** a weak/committed secret → anyone can forge tokens for any user; not pinning algorithms →
   forged unsigned tokens; putting roles in the token → a demoted admin keeps admin rights until expiry;
   storing sensitive data in the payload → readable by anyone holding the token.

### 2.3 SHA-256 hashing of refresh tokens ✅
1. **What it means:** store only `sha256(raw_token)` in the database; the raw token exists only in the cookie.
2. **Problem it addresses:** a database leak would otherwise hand out working sessions.
3. **How we use it:** `token_hash CHAR(64)` with a UNIQUE index; every refresh/logout hashes the cookie and
   looks the hash up. A **fast** hash is correct here (unlike passwords) because the token is 256 random bits —
   unguessable — and we need deterministic lookup (a salted hash couldn't be searched).
4. **Implemented in:** `app/core/security.py` (`hash_refresh_token`, `new_refresh_token`);
   `app/repositories/token_repo.py`; `app/models/refresh_token.py`.
5. **If done wrong:** storing raw tokens → DB leak = account takeover; using Argon2 → impossible to look up;
   short/predictable tokens → SHA-256 could be brute-forced.

### 2.4 Python `secrets` module ✅
1. **What it means:** randomness from the operating system's cryptographically secure generator.
2. **Problem it addresses:** `random` is predictable — an attacker who sees some outputs can predict others.
3. **How we use it:** `secrets.token_urlsafe(32)` for every refresh token; the same command generates
   `JWT_SECRET_KEY`/`SESSION_SECRET_KEY`. (`uuid4()` provides the JWT `jti`; Authlib generates state, nonce and
   the PKCE verifier securely.)
4. **Implemented in:** `app/core/security.py` (`new_refresh_token`); setup instructions in `.env.example`.
5. **If done wrong:** predictable tokens/secrets → session hijacking and token forgery.

**Secrets handling ✅:** `.env` holds the DB password, both secrets and the Google client secret; it's in
`.gitignore`; `.env.example` documents names with placeholders; the 422 handler strips submitted values so a
rejected password is never echoed. 💡 Production: a secrets manager and key rotation.

---

## 3. Cookies, CSRF and XSS

### 3.1 HttpOnly cookies ✅
1. **What it means:** a cookie flag that hides the cookie from JavaScript (`document.cookie` can't see it).
2. **Problem it addresses:** if a script is ever injected (XSS), it can't steal the long-lived session.
3. **How we use it:** the `refresh_token` cookie and the `oauth_session` cookie are HttpOnly. The access token
   lives only in a JS variable (memory), never in `localStorage`.
4. **Implemented in:** `app/core/cookies.py` (`set_refresh_cookie`, `clear_refresh_cookie`);
   `SessionMiddleware` in `app/main.py`; `frontend/js/api.js` (`accessToken`).
5. **If done wrong:** refresh token in `localStorage` or a readable cookie → one XSS = a 7-day account takeover.

### 3.2 Secure cookies ✅ (configurable)
1. **What it means:** the browser sends the cookie **only over HTTPS**.
2. **Problem it addresses:** anyone on the network path (public Wi-Fi, proxies) reading the cookie.
3. **How we use it:** `secure=settings.refresh_cookie_secure` (default **true**); `.env` sets `false` only for
   local `http://127.0.0.1`. The `oauth_session` cookie follows the same setting (`https_only`).
4. **Implemented in:** `app/core/config.py`, `app/core/cookies.py`, `app/main.py`.
5. **If done wrong:** `false` in production → session tokens travel in clear text; `true` on local http → some
   browsers refuse the cookie and refresh fails ("No refresh token").

### 3.3 SameSite cookies ✅
1. **What it means:** controls whether the browser sends a cookie on requests **started by another site**.
   `Strict` = never; `Lax` = only on top-level navigations (link clicks, redirects).
2. **Problem it addresses:** cross-site request forgery — another site making your browser call our API with
   your cookies.
3. **How we use it:** `refresh_token` → **Strict** (the frontend is same-site, so it never needs cross-site
   sending). `oauth_session` → **Lax**, because Google's redirect back to `/callback` is a cross-site navigation;
   it holds only one-time values and lives 10 minutes.
4. **Implemented in:** `app/core/cookies.py` (`samesite="strict"`), `app/main.py` (`same_site="lax"`).
5. **If done wrong:** `SameSite=None` → CSRF possible; `Strict` on `oauth_session` → every Google callback fails
   its state check.

### 3.4 Origin validation ✅
1. **What it means:** browsers add an `Origin` header (scheme + host + port) to POST requests; the server checks
   it against an allowlist.
2. **Problem it addresses:** a second lock against CSRF on the two cookie-authenticated endpoints, in case
   SameSite is weakened or a browser behaves differently.
3. **How we use it:** `check_origin` runs before `/api/auth/refresh` and `/api/auth/logout`; a present but
   unknown `Origin` → 403. A missing `Origin` (curl, scripts) is allowed — they can't ride a victim's cookies.
   Allowlist: `settings.allowed_origins` (`http://127.0.0.1:8000`, `http://localhost:8000` by default).
4. **Implemented in:** `app/dependencies/origin.py`; `app/routers/auth.py` (`dependencies=[Depends(check_origin)]`);
   `app/core/config.py`.
5. **If done wrong:** missing check + weak SameSite → a malicious site could rotate or kill sessions; an overly
   broad allowlist (`*`) → no protection; forgetting to update it in production → legitimate refreshes get 403.

### 3.5 CSRF protection — the whole picture ✅
1. **What it means:** CSRF = tricking a logged-in browser into sending a request the user didn't intend,
   relying on the browser attaching cookies automatically.
2. **Problem it addresses:** unwanted state changes (logout, token rotation) triggered from other sites.
3. **How we use it (layers):**
   - Normal API calls authenticate with an `Authorization: Bearer` **header**, which browsers **never** attach
     automatically → immune to CSRF by design.
   - Only `/refresh` and `/logout` use a cookie; that cookie is `SameSite=Strict`, `Path=/api/auth`, and both
     endpoints check `Origin`.
   - The Google callback is protected by the OAuth `state` value (§4.4).
   - One origin for pages and API → no CORS configuration that could be misconfigured.
4. **Implemented in:** `frontend/js/api.js` (Bearer header), `app/core/cookies.py`, `app/dependencies/origin.py`,
   `app/main.py` (no CORS middleware; static files on the same origin).
5. **If done wrong:** authenticating API calls with cookies alone (without SameSite/Origin/CSRF tokens) → any
   website could act as the user.

### 3.6 XSS protection ✅ (frontend)
1. **What it means:** cross-site scripting = attacker-controlled text being executed as code in our page.
2. **Problem it addresses:** a script in the page can call the API as the user and read the in-memory access token.
3. **How we use it:** every value from the server is written with `textContent` through `el()`; never
   `innerHTML`. Google error messages come from a fixed `ERRORS` map using `Object.hasOwn`, never from URL text.
   No inline scripts or `on…=` attributes (all JS in `/js/*.js` modules). The refresh token is out of reach
   (HttpOnly). Pydantic limits lengths and formats on input.
4. **Implemented in:** `frontend/js/app.js` (`el`, `row`, `renderProfile`, `showEditError`),
   `frontend/js/auth.js` (`ERRORS`), `frontend/index.html`, `frontend/app.html`.
5. **If done wrong:** one `innerHTML = user.full_name` → a user named `<img src=x onerror=…>` runs code in an
   admin's browser. 💡 Add a `Content-Security-Policy` header (`script-src 'self'`) — the code is ready for it.

---

## 4. External login

### 4.1 OAuth 2.0 ✅
1. **What it means:** a standard for letting an app obtain **permission** from a provider (Google) without ever
   seeing the user's Google password. Terms: client ID, client secret, scope, redirect URI, authorization code.
2. **Problem it addresses:** "sign in with your existing account" without handling third-party passwords.
3. **How we use it:** the **Authorization Code** flow: browser → Google → back to our callback with a one-time
   `code`, which **our server** exchanges (with the client secret) at Google's token endpoint. Scope is minimal:
   `openid email profile`. The redirect URI is fixed in settings, never built from the `Host` header.
4. **Implemented in:** `app/core/oauth.py` (`oauth.register(...)`), `app/routers/google.py`
   (`google_login`, `google_callback`), `app/core/config.py`.
5. **If done wrong:** implicit flow (tokens in the URL), broad scopes, a client secret in frontend code, or a
   redirect URI built from request headers (host-header attacks send codes to attackers).

### 4.2 OpenID Connect (OIDC) ✅
1. **What it means:** an identity layer on OAuth 2.0 that adds an **ID token** — a JWT signed by Google stating
   who the user is (`sub`, `email`, `email_verified`, `name`).
2. **Problem it addresses:** OAuth alone proves *permission*, not *identity*; OIDC gives a verifiable identity.
3. **How we use it:** Authlib loads Google's **discovery document**, verifies the ID token's signature with
   Google's published keys (JWKS), and checks issuer, audience (= our client ID), expiry and nonce. We then map
   the person by **`sub`** (permanent) via `user_identities`; email is used only to **link** an existing
   account, and only if `email_verified is True`. After that, Google is out of the picture — the user gets
   **our** session, roles and permissions.
4. **Implemented in:** `app/core/oauth.py` (`server_metadata_url`), `app/routers/google.py`
   (`authorize_access_token`), `app/services/oauth_service.py` (`sign_in_with_google`, `_find_link_or_create`),
   `app/repositories/identity_repo.py`, `app/models/user_identity.py` (unique `provider` + `provider_subject`).
5. **If done wrong:** trusting an unverified ID token → anyone can claim any identity; matching on email
   instead of `sub` → breaks or mis-links when emails change; linking on an **unverified** email → account
   takeover.

### 4.3 PKCE ✅
1. **What it means:** "Proof Key for Code Exchange". The app creates a random **verifier**, sends Google only
   its SHA-256 **challenge** (`code_challenge_method=S256`), and must present the verifier when redeeming the code.
2. **Problem it addresses:** an intercepted authorization code (logs, browser history, malicious extensions)
   being redeemed by someone else.
3. **How we use it:** `client_kwargs={"code_challenge_method": "S256"}` makes Authlib generate the verifier,
   store it in `oauth_session`, add the challenge to the authorize URL, and send the verifier at token exchange.
   Defence in depth on top of the client secret.
4. **Implemented in:** `app/core/oauth.py`; storage via `SessionMiddleware` (`app/main.py`).
5. **If done wrong:** `plain` method or no PKCE → a stolen code may be redeemable.

### 4.4 State and nonce ✅
1. **What they mean:** **state** = a random value sent to Google and expected back unchanged in the callback
   URL; **nonce** = a random value that Google embeds **inside** the ID token.
2. **Problems they address:** state → login CSRF (an attacker making your browser finish **their** sign-in on
   our site); nonce → replaying an old/stolen ID token.
3. **How we use them:** Authlib creates both in `authorize_redirect`, stores them in the signed, HttpOnly,
   10-minute, `Path=/api/auth/oauth` `oauth_session` cookie; `authorize_access_token` compares the state and
   validates the nonce, then clears them (the cookie is deleted). Any mismatch → `/?error=google_failed`.
4. **Implemented in:** `app/routers/google.py`, `app/main.py` (`SessionMiddleware`, `SESSION_SECRET_KEY`).
5. **If done wrong:** no state → session-swapping attacks; no nonce → replayable ID tokens; an unsigned
   session cookie → attackers could plant their own state; mixing `localhost`/`127.0.0.1` → the cookie isn't
   sent and every sign-in fails.

---

## 5. Sessions

### 5.1 Access-token expiration ✅
1. **What it means:** each access token carries `exp`; after 15 minutes it's rejected.
2. **Problem it addresses:** limits how long a stolen access token is useful (access tokens can't be revoked —
   the server keeps no list of them).
3. **How we use it:** `ACCESS_TOKEN_EXPIRE_MINUTES=15`; PyJWT enforces `exp`; `get_current_user` answers
   401 "Token expired"; `api.js` refreshes once and retries.
4. **Implemented in:** `app/core/security.py`, `app/dependencies/auth.py`, `frontend/js/api.js`.
5. **If done wrong:** long-lived access tokens (hours/days) → a leaked token works for a long time, even after
   logout. ⚠️ Even now, logout doesn't kill an access token early. 💡 `jti` blocklist if needed.

### 5.2 Refresh-token rotation ✅
1. **What it means:** every successful refresh **retires** the presented token and issues a **new** one (single use).
2. **Problem it addresses:** a stolen refresh token stays useful only until the real user's next refresh, and
   any later use becomes detectable (§5.3).
3. **How we use it:** `auth_service.refresh` locks the row (`SELECT … FOR UPDATE`), sets `revoked_at`, inserts a
   new row with a fresh 7-day expiry (sliding), commits both together, and sets the new cookie. The frontend
   prevents self-inflicted races: one shared Promise per tab, and the **Web Locks API** across tabs.
4. **Implemented in:** `app/services/auth_service.py` (`refresh`, `issue_refresh_token`),
   `app/repositories/token_repo.py` (`get_by_hash_for_update`), `app/routers/auth.py`, `frontend/js/api.js`
   (`refreshAccessToken`).
5. **If done wrong:** reusable refresh tokens → a stolen token works for 7 days silently; no row lock → two
   simultaneous requests could both succeed (token duplication); no frontend coordination → normal multi-tab
   use trips reuse detection and logs users out.

### 5.3 Refresh-token reuse detection ✅
1. **What it means:** if a token that was already used (or logged out) appears again, assume it was stolen.
2. **Problem it addresses:** the server can't tell the thief from the real user, so it ends **all** of that
   user's sessions — the thief's copy dies, the real user just logs in again.
3. **How we use it:** in `auth_service.refresh`, `row.revoked_at is not None` → `token_repo.revoke_all_for_user`
   → **commit before raising** → 401 "Refresh token reuse detected". Revoked rows are **kept** (logout marks,
   doesn't delete) precisely so they can be recognised later.
4. **Implemented in:** `app/services/auth_service.py`, `app/repositories/token_repo.py` (`revoke_all_for_user`);
   tested by `test_refresh_rotates_and_reuse_revokes_everything`.
5. **If done wrong:** raising before committing → revocations rolled back; deleting rows at logout → replays
   look "unknown" and the warning sign is lost.

---

## 6. Authorization

### 6.1 RBAC — role-based access control ✅
1. **What it means:** users have roles; roles grant permission codes; **code checks permissions**, not role names.
2. **Problem it addresses:** scattered `if role == "admin"` checks are rigid and easy to get inconsistent.
3. **How we use it:** 3 roles, 7 permissions (seed migration). `get_principal` loads the caller's codes from the
   DB **on every request**; `require_any_permission(...)` guards endpoints (403). Role **assignment** is an API
   (`roles:manage`); role **definitions** change only through migrations (code review). Self-role-change is
   blocked.
4. **Implemented in:** `app/dependencies/auth.py`, `app/core/principal.py`, `app/repositories/user_repo.py`
   (`get_permission_codes`), `app/services/role_service.py`, `app/routers/roles.py`, `alembic/versions/…5b09919592b5…`.
5. **If done wrong:** caching permissions in the JWT → stale rights after demotion; an endpoint without a
   permission dependency → open to every logged-in user (the most common API bug).

### 6.2 Department-based access restrictions ✅
1. **What it means:** `…:dept` permissions apply only to users in the **caller's own department**.
2. **Problem it addresses:** Broken Object Level Authorization (IDOR) — passing the endpoint check but reading
   or changing records you shouldn't by changing ids.
3. **How we use it:** `list_visible_users` (all / own department / nobody), `can_see` + `get_visible_user`
   (404 for out-of-scope **and** missing ids, identical responses), `editable_fields` (same department rule for
   edits). The department comes from the caller's **database row**, never from the request. NULL departments
   never match. Fail closed.
4. **Implemented in:** `app/services/user_service.py`; `app/repositories/user_repo.py`
   (`list_users_in_department`).
5. **If done wrong:** checking only the endpoint permission → managers see everyone; returning 403 instead of
   404 → leaks which ids exist; a `None`-means-no-filter query → a manager without a department sees everyone.

### 6.3 Field-level authorization ✅
1. **What it means:** even when you may edit a record, only certain **fields** are yours to change.
2. **Problem it addresses:** managers deactivating people or moving them between departments; anyone editing
   emails or roles.
3. **How we use it:** `ADMIN_FIELDS` / `MANAGER_FIELDS` sets; `update_user` computes
   `forbidden = changes.keys() - allowed` → 403 naming the fields; department existence checked (400); self-edit
   blocked (403). The frontend mirrors the sets **only** to decide which inputs to show.
4. **Implemented in:** `app/services/user_service.py` (`editable_fields`, `update_user`); `frontend/js/app.js`
   (`editableFields`, `openEditor`, `collectChanges`).
5. **If done wrong:** relying on the UI hiding fields → anyone with DevTools changes anything (test 9 in
   TESTING_GUIDE.md proves the server enforces it).

### 6.4 Mass-assignment protection ✅
1. **What it means:** never copying "whatever the client sent" into a database row.
2. **Problem it addresses:** a user adding `"is_active": true`, `"department_id": 1`, `"roles": ["admin"]` or
   `"password_hash"` to a profile update.
3. **How we use it:** request schemas are **allowlists** with `extra="forbid"` (unknown fields → 422):
   `RegisterRequest`, `MeUpdate` (`full_name`, `phone` only), `UserUpdate`, `UserCreate`, `UserRolesUpdate`.
   `update_me` assigns fields explicitly; `update_user` uses `setattr` **only** after both the schema and the
   per-role allowlist. Response schemas (`UserOut`, `MeOut`) are output allowlists — `password_hash` never leaves.
4. **Implemented in:** `app/schemas/auth.py`, `app/schemas/user.py`, `app/schemas/role.py`,
   `app/services/user_service.py`.
5. **If done wrong:** `for k, v in body.items(): setattr(user, k, v)` → privilege escalation and account
   tampering in one request.

**Privilege-escalation prevention ✅** (summary): no `roles` field in self-service schemas; role endpoints need
`roles:manage`; no self-role change; `create_user` requires `roles:manage` to assign anything but `employee`
(checked **before** any write).

---

## 7. Defence in depth — where each attack is stopped

| Attack | Layer 1 | Layer 2 | Layer 3 |
|---|---|---|---|
| Steal DB copy → passwords | Argon2id | Salts | Length limits |
| Steal DB copy → sessions | SHA-256 token hashes | 7-day expiry | Reuse detection |
| XSS steals session | `textContent` rendering | HttpOnly refresh cookie | 15-min access tokens (💡 CSP) |
| CSRF on cookie endpoints | SameSite=Strict | Origin allowlist | `Path=/api/auth` |
| Token replay | Rotation | Reuse detection | Row lock |
| IDOR / other departments | Permission check | `can_see` scope | 404 indistinguishable |
| Mass assignment | `extra="forbid"` | Per-role field sets | Explicit assignment |
| Self-promotion | No `roles` in schemas | `roles:manage` | Self guard |
| Google login forgery | state | PKCE + client secret | ID-token signature, audience, nonce |
| Account takeover via Google | `email_verified` required | Match on `sub` | Unique (`provider`, `provider_subject`) |
| Duplicate accounts | Python email check | UNIQUE constraint + `IntegrityError` → 409 | Lower-case CHECK constraint |

---

## 8. Known gaps and production improvements

### 8.1 Current gaps (honest list)
| Gap | Risk |
|---|---|
| No rate limiting / lockout on `/api/auth/login` | Online password guessing |
| Logout/deactivation don't kill **access** tokens early | Up to 15 minutes of continued API access with a stolen token (deactivation is still enforced because every request checks `is_active`) |
| Old refresh token not revoked at re-login; no clean-up job | Orphaned active sessions; table growth |
| No security headers (CSP, `X-Content-Type-Options`, `Referrer-Policy`, HSTS) | Weaker XSS/clickjacking defence |
| No email verification for password registration | Anyone can register any address |
| No last-admin guard | Two admins could demote each other simultaneously (recover with `create_admin`) |
| Google `hd` claim not checked | Relies on Google's `email_verified` for all domains |
| `REFRESH_COOKIE_SECURE=false` and `http://` in local `.env` | Must never be used in production |
| No audit log of security events | Hard to investigate incidents |
| No MFA for password users | Password-only accounts |

### 8.2 Recommended before production 💡

**Must have**
1. HTTPS everywhere; `REFRESH_COOKIE_SECURE=true`; HSTS; production origin in `ALLOWED_ORIGINS`; production
   redirect URI registered at Google and in `GOOGLE_REDIRECT_URI`.
2. Rate limiting and temporary lockout on login (per IP and per account), plus on register and refresh.
3. Secrets in a secrets manager (not a file on disk); rotate `JWT_SECRET_KEY`, `SESSION_SECRET_KEY` and the
   Google secret on a schedule and after any suspected leak.
4. Security headers: `Content-Security-Policy: default-src 'self'; script-src 'self'`,
   `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `frame-ancestors 'none'`.
5. Remove or protect `/docs` and `/openapi.json` in production.

**Should have**
6. Revoke the previous refresh token when the same browser logs in again; scheduled clean-up of expired/revoked
   rows; revoke all sessions on deactivation and on password change.
7. Audit logging (logins, failures, refresh reuse, role changes, deactivations) without logging secrets.
8. Last-admin guard (count active admins inside a locked transaction).
9. Email verification and password-reset flows; invite links instead of admin-set passwords.
10. MFA (TOTP authenticator apps or passkeys) for password users, at least for admins.
11. Check Google's `hd` claim when only company accounts should link; handle first-sign-in races
    (`IntegrityError` → retry/409) in `oauth_service`.

**Nice to have**
12. `jti` blocklist for instant access-token revocation (or shorter access tokens).
13. Password breach checks (e.g. k-anonymity lookups) and a minimum-strength meter.
14. Asymmetric JWT signing (RS256/EdDSA) if other services must verify tokens without sharing a secret.
15. Dependency and vulnerability scanning in CI; run the 18 tests on every change.
