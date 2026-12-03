from fastapi import Header, HTTPException, status

from app.core.config import settings


def check_origin(origin: str | None = Header(default=None)) -> None:
    """Second CSRF lock for cookie endpoints: reject browser requests from other sites."""
    if origin is not None and origin not in settings.allowed_origins:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Origin not allowed")
