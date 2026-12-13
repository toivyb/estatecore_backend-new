"""backfill org_id for legacy rows

Revision ID: 0003_backfill_org_id
Revises: 0002_payment_record_status
Create Date: 2026-12-06

All rows inserted before multi-tenancy was added have org_id = NULL.
The auth guards short-circuit with 403/empty when org_id is NULL, so
legacy data is completely invisible through the API.

This migration:
  1. Creates a "Default" organization if none exists.
  2. Assigns every User, Property, Lease, and RentInvoice with org_id = NULL
     to that default org.

After running this migration, verify data looks correct, then optionally
create additional Organization rows and re-assign rows to the right org via
the admin API or a follow-up data migration.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.sql import text

revision = "0003_backfill_org_id"
down_revision = "0002_payment_record_status"
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()

    # Fresh install: nothing to backfill, and no stray "Default" organisation should be created.
    orphans = 0
    for table in ("user", "property", "lease", "rent_invoice"):
        qt = '"user"' if table == "user" else table
        orphans += conn.execute(text(f"SELECT COUNT(*) FROM {qt} WHERE org_id IS NULL")).scalar() or 0
    if orphans == 0:
        return

    # 1. Ensure at least one Organization row exists and get its id.
    result = conn.execute(text("SELECT id FROM organization ORDER BY id LIMIT 1"))
    row = result.fetchone()

    if row:
        default_org_id = row[0]
    else:
        # Insert a default organization and get the new id.
        conn.execute(text("INSERT INTO organization (name, created_at) VALUES ('Default', CURRENT_TIMESTAMP)"))
        default_org_id = conn.execute(text("SELECT id FROM organization WHERE name = 'Default' ORDER BY id DESC LIMIT 1")).fetchone()[0]

    # 2. Backfill every table that carries org_id.
    for table in ("user", "property", "lease", "rent_invoice"):
        qt = '"user"' if table == "user" else table   # reserved word in PostgreSQL
        conn.execute(
            text(f"UPDATE {qt} SET org_id = :oid WHERE org_id IS NULL"),
            {"oid": default_org_id},
        )

    # Emit counts so the operator can confirm in the migration log.
    for table in ("user", "property", "lease", "rent_invoice"):
        quoted = '"user"' if table == "user" else table          # (no backslash inside the f-string: Python 3.11)
        result = conn.execute(text(f"SELECT COUNT(*) FROM {quoted} WHERE org_id = :oid"), {"oid": default_org_id})
        count = result.fetchone()[0]
        print(f"  {table}: {count} rows assigned to org {default_org_id} ('{('Default' if not row else 'existing')}')")


def downgrade():
    # Intentionally a no-op: we cannot know which rows were NULL before the backfill.
    # If you need to revert, set org_id = NULL manually for the rows you want to unassign.
    pass
