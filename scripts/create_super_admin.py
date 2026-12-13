"""Create or update a platform super admin.

Usage:
    SEED_ADMIN_EMAIL=you@company.com python scripts/create_super_admin.py
The password is read from SEED_ADMIN_PASSWORD or prompted (never hardcoded).
Minimum 12 characters.
"""
import os
import sys
from getpass import getpass

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def run(email, password, role="super_admin"):
    from estatecore_backend import create_app
    from extensions import db
    from models import User

    if len(password) < 12:
        raise SystemExit("Password must be at least 12 characters.")
    app = create_app()
    with app.app_context():
        user = User.query.filter_by(email=email).first()
        if not user:
            user = User(name="Administrator", email=email, role=role)
            db.session.add(user)
        user.role = role
        user.set_password(password)
        db.session.commit()
        print(f"Saved {email} ({role})")


if __name__ == "__main__":
    email = os.environ.get("SEED_ADMIN_EMAIL") or input("Admin email: ").strip()
    pw = os.environ.get("SEED_ADMIN_PASSWORD") or getpass("Password (12+ chars): ")
    run(email, pw, os.environ.get("SEED_ADMIN_ROLE", "platform_admin"))
