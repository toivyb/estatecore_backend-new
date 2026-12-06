"""
Application configuration.

This file defines a simple configuration class for the Flask application.  You
can extend or replace these settings as needed for different environments.  By
default it uses an SQLite database stored in the project directory.
"""

import os


class Config:
    # Database URI — must be set via environment variable.
    # NO hardcoded credentials. Set SQLALCHEMY_DATABASE_URI (or DATABASE_URL) in .env.
    # Example: postgresql://payment_user:strongpass@localhost:5432/estatecore_payment
    _db_url = os.environ.get("PAYMENT_DATABASE_URL") or os.environ.get("SQLALCHEMY_DATABASE_URI")
    if not _db_url:
        raise RuntimeError(
            "PAYMENT_DATABASE_URL (or SQLALCHEMY_DATABASE_URI) environment variable must be set. "
            "Example: postgresql://user:pass@localhost:5432/estatecore_payment"
        )
    if _db_url.startswith("postgres://"):
        _db_url = _db_url.replace("postgres://", "postgresql://", 1)
    SQLALCHEMY_DATABASE_URI = _db_url
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Email settings for sending invitation links.  These values should be
    # overridden via environment variables in your deployment environment.
    MAIL_SERVER = os.environ.get("MAIL_SERVER", "localhost")
    MAIL_PORT = int(os.environ.get("MAIL_PORT", 25))
    MAIL_USE_TLS = os.environ.get("MAIL_USE_TLS", "false").lower() in {"1", "true", "yes"}
    MAIL_USERNAME = os.environ.get("MAIL_USERNAME")
    MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD")
    MAIL_SENDER = os.environ.get("MAIL_SENDER", "no-reply@example.com")

    # Base URL used to construct invitation links (without trailing slash).
    BASE_URL = os.environ.get("BASE_URL")  # e.g. "http://localhost:5050"

    # JWT — must match the JWT_SECRET_KEY used by the main estatecore app so
    # tokens issued there are accepted here.
    # NO fallback: if the env var is missing the app will raise at startup.
    JWT_SECRET_KEY = os.environ["JWT_SECRET_KEY"]
