#!/usr/bin/env python3
"""
Create a rent invoice for a tenant.

Usage:
    python scripts/create_invoice.py

Or:
    TENANT_EMAIL=tenant@example.com AMOUNT=1500 PROPERTY_ID=1 DUE_DATE=2026-01-01 \
    python scripts/create_invoice.py
"""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from dotenv import load_dotenv
load_dotenv()

from estatecore_backend import create_app
from extensions import db
from models import User, RentInvoice

app = create_app()

with app.app_context():
    tenant_email = os.environ.get("TENANT_EMAIL") or input("Tenant email: ")
    tenant = User.query.filter_by(email=tenant_email).first()
    if not tenant:
        print(f"❌ No user found with email {tenant_email}")
        sys.exit(1)

    property_id = int(os.environ.get("PROPERTY_ID") or input("Property ID: "))
    amount = float(os.environ.get("AMOUNT") or input("Amount due ($): "))
    due_str = os.environ.get("DUE_DATE") or input("Due date (YYYY-MM-DD): ")
    due_date = date.fromisoformat(due_str)

    invoice = RentInvoice(
        tenant_id=tenant.id,
        property_id=property_id,
        amount_due=amount,
        due_date=due_date,
    )
    db.session.add(invoice)
    db.session.commit()

    print(f"\n✅ Invoice created!")
    print(f"   Invoice ID: {invoice.id}")
    print(f"   Tenant:     {tenant.name} ({tenant.email})")
    print(f"   Amount:     ${amount:.2f}")
    print(f"   Due:        {due_date}")
