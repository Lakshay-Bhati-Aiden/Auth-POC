import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.cookies import set_refresh_cookie
from app.core.oauth import google_enabled, oauth
from app.db.session import get_db
from app.services import oauth_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth/oauth/google", tags=["auth"])


@router.get("/login")
async def google_login(request: Request):
    if not google_enabled():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Google sign-in is not configured")
    # Authlib creates state, nonce and the PKCE verifier, saves them in request.session,
    # and returns a 302 redirect to Google's sign-in page.
    return await oauth.google.authorize_redirect(
        request, settings.google_redirect_uri, prompt="select_account"
    )


def _back_to_login(error: str) -> RedirectResponse:
    return RedirectResponse(f"/?error={error}", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/callback")
async def google_callback(request: Request, db: Session = Depends(get_db)):
    if not google_enabled():
        return _back_to_login("google_unavailable")
    try:
        # Checks state, swaps code + PKCE verifier + secret, verifies the ID token's signature and claims.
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
