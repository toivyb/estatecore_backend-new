#!/usr/bin/env python3
"""
Create the first super_admin user.

Usage:
    python scripts/seed_admin.py

Or with custom values:
    ADMIN_EMAIL=you@domain.com ADMIN_PASSWORD=strongpass python scripts/seed_admin.py

Run this ONCE after your first deployment to create your login.
"""
import os
import sys

# Allow running from project root
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from dotenv import load_dotenv
load_dotenv()

from estatecore_backend import create_app
from extensions import db
from models import User

app = create_app()

with app.app_context():
    email = os.environ.get("ADMIN_EMAIL", "admin@estatecore.com")
    password = os.environ.get("ADMIN_PASSWORD", "")
    name = os.environ.get("ADMIN_NAME", "EstateCore Admin")

    if not password:
        import getpass
        print(f"\n📋 Creating super_admin: {email}")
        password = getpass.getpass("Password: ")
        confirm = getpass.getpass("Confirm password: ")
        if password != confirm:
            print("❌ Passwords do not match.")
            sys.exit(1)

    existing = User.query.filter_by(email=email).first()
    if existing:
        print(f"⚠️  User {email} already exists (role: {existing.role}). Skipping.")
        sys.exit(0)

    user = User(name=name, email=email, role="super_admin")
    user.set_password(password)
    db.session.add(user)
    db.session.commit()

    print(f"\n✅ super_admin created!")
    print(f"   Email:    {email}")
    print(f"   Name:     {name}")
    print(f"   User ID:  {user.id}")
    print(f"\n🔐 Login at: POST /auth/login")
    print(f'   Body: {{"email": "{email}", "password": "your_password"}}')
