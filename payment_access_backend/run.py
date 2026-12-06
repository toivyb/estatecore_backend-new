"""
Entry point for the payment-access Flask sub-application.

Run from the payment_access_backend/ directory:
  cd payment_access_backend
  flask --app run:app run --port 5050

Or with gunicorn:
  gunicorn --bind 0.0.0.0:5050 --chdir payment_access_backend run:app

Environment variables required:
  DATABASE_URL or SQLALCHEMY_DATABASE_URI — PostgreSQL connection string
  JWT_SECRET_KEY                          — must match the main app's JWT_SECRET_KEY
"""

import os
from dotenv import load_dotenv

# Load .env from parent directory if present
_root_env = os.path.join(os.path.dirname(__file__), '..', '.env')
if os.path.exists(_root_env):
    load_dotenv(_root_env)

from app import create_app   # payment_access_backend/app/__init__.py

app = create_app()

if __name__ == "__main__":
    port  = int(os.environ.get("PAYMENT_PORT", 5050))
    debug = os.environ.get("FLASK_ENV", "development") == "development"
    app.run(host="0.0.0.0", port=port, debug=debug)
