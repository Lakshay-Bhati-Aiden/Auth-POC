from fastapi import Response

from app.core.config import settings

REFRESH_COOKIE = "refresh_token"
REFRESH_COOKIE_PATH = "/api/auth"


def set_refresh_cookie(response: Response, raw: str) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE, value=raw,
        max_age=settings.refresh_token_expire_days * 24 * 60 * 60,
        httponly=True, secure=settings.refresh_cookie_secure,
        samesite="strict", path=REFRESH_COOKIE_PATH,
    )


def clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        REFRESH_COOKIE, path=REFRESH_COOKIE_PATH, httponly=True,
        secure=settings.refresh_cookie_secure, samesite="strict",
    )
