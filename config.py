import os
import secrets
from datetime import timedelta


def _require_env(key: str, fallback: str = None, warn: bool = False) -> str:
    """Get an env var; raise in production if missing, warn in dev."""
    value = os.environ.get(key, fallback)
    if not value:
        raise RuntimeError(f"Required environment variable {key!r} is not set.")
    if warn and value == fallback and os.environ.get("FLASK_ENV") != "development":
        import warnings
        warnings.warn(f"{key} is using an insecure fallback value. Set it in production!", stacklevel=2)
    return value


class Config:
    # --- Security ---
    # SECRET_KEY must be set in production. In development a random key is
    # generated per-process (sessions won't survive restarts — that's intentional).
    SECRET_KEY = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

    JWT_SECRET_KEY = os.environ.get("JWT_SECRET_KEY") or SECRET_KEY
    # Short-lived access token + long-lived, rotating, revocable refresh token.
    JWT_QUERY_STRING_NAME = "dl"
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(minutes=int(os.environ.get("ACCESS_TOKEN_MINUTES", "30")))
    JWT_REFRESH_TOKEN_EXPIRES = timedelta(days=int(os.environ.get("REFRESH_TOKEN_DAYS", "30")))

    if os.environ.get("FLASK_ENV", "development") != "development":
        if not os.environ.get("SECRET_KEY"):
            raise RuntimeError(
                "SECRET_KEY environment variable must be set in production. "
                "Generate one with: python -c \"import secrets; print(secrets.token_hex(32))\""
            )

    # --- Database ---
    # No credentials in source. Production must set DATABASE_URL; development
    # falls back to a local SQLite file.
    _db_url = os.environ.get("DATABASE_URL")
    if not _db_url:
        if os.environ.get("FLASK_ENV", "development") != "development":
            raise RuntimeError("DATABASE_URL environment variable must be set in production.")
        _db_url = "sqlite:///estatecore_dev.db"
    # Render provides postgres:// but SQLAlchemy requires postgresql://
    if _db_url.startswith("postgres://"):
        _db_url = _db_url.replace("postgres://", "postgresql://", 1)

    SQLALCHEMY_DATABASE_URI = _db_url
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # --- CORS ---
    # Development with no explicit list: allow any origin so a phone/other PC can open the web build.
    # (Bearer-token API, no cookies. Production still requires an explicit CORS_ORIGINS.)
    CORS_ORIGINS = [o.strip() for o in os.environ.get(
        "CORS_ORIGINS",
        "*" if os.environ.get("FLASK_ENV", "development") == "development" else "",
    ).split(",") if o.strip()]
    if os.environ.get("FLASK_ENV", "development") != "development" and not os.environ.get("CORS_ORIGINS"):
        raise RuntimeError("CORS_ORIGINS must be set in production (comma-separated allowed origins).")

    # --- Environment ---
    ENV = os.environ.get("FLASK_ENV", "development")
    DEBUG = ENV == "development"
