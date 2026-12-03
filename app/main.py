from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.core.config import settings
from app.routers import auth, google, health, me, roles, users

app = FastAPI(title="Auth POC")

# Short-lived signed cookie that holds OAuth state/nonce/PKCE during the trip to Google and back.
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret_key,
    session_cookie="oauth_session",
    max_age=600,                               # 10 minutes is plenty for a sign-in
    path="/api/auth/oauth",                    # only sent to the Google login/callback endpoints
    same_site="lax",                           # must be sent when Google redirects back
    https_only=settings.refresh_cookie_secure,
)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    errors = [{k: v for k, v in e.items() if k not in ("input", "ctx")} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


app.include_router(health.router)
app.include_router(auth.router)
app.include_router(me.router)
app.include_router(users.router)
app.include_router(roles.router)
app.include_router(google.router)

# Last: any path that isn't an API route is served as a file from frontend/ ("/" gives index.html).
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
