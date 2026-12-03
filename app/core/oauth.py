from authlib.integrations.starlette_client import OAuth

from app.core.config import settings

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
