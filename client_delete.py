"""Permanently remove one client and everything that belongs to it.

Rows are found the same way for every table, so a table added later is covered without touching this file:
a row belongs to the client when it has org_id = the client, or when it points (by a foreign key) at a row that
belongs to the client. Parents are collected first, children after, and deletion runs the other way round so no
foreign key is ever left dangling. Everything happens in one transaction: if anything fails, nothing is removed.
"""
from sqlalchemy import select, delete

from extensions import db


def plan_rows(org_id):
    """{table name: [primary keys]} of everything that belongs to the client."""
    found = {}
    tables = list(db.metadata.sorted_tables)               # parents before children
    for t in tables:
        if t.name == "organization":
            continue
        pk = list(t.primary_key.columns)
        if len(pk) != 1:
            continue                                       # link tables are handled with their parents below
        conds = []
        if "org_id" in t.c:
            conds.append(t.c.org_id == org_id)
        for fk in t.foreign_keys:
            parent = fk.column.table
            if parent.name == "organization":
                conds.append(fk.parent == org_id)
            elif parent.name in found and found[parent.name] and parent is not t:
                conds.append(fk.parent.in_(found[parent.name]))
        if not conds:
            continue
        ids = [r[0] for r in db.session.execute(select(pk[0]).where(db.or_(*conds))).all()]
        if ids:
            found[t.name] = ids
    return found


def link_tables(found):
    """Tables with no single-column key (e.g. user <-> property) that point at removed rows."""
    out = []
    for t in db.metadata.sorted_tables:
        if t.name in found or t.name == "organization" or len(list(t.primary_key.columns)) == 1:
            continue
        conds = [fk.parent.in_(found[fk.column.table.name]) for fk in t.foreign_keys if fk.column.table.name in found]
        if conds:
            out.append((t, db.or_(*conds)))
    return out


def counts(org_id):
    found = plan_rows(org_id)
    return {k: len(v) for k, v in found.items()}


def delete_client(org_id):
    """Remove the client. Returns {table: rows removed}. The caller commits (or rolls back)."""
    found = plan_rows(org_id)
    removed = {}
    for t, cond in link_tables(found):
        db.session.execute(delete(t).where(cond))
    for t in reversed(list(db.metadata.sorted_tables)):
        ids = found.get(t.name)
        if not ids:
            continue
        pk = list(t.primary_key.columns)[0]
        for i in range(0, len(ids), 500):
            db.session.execute(delete(t).where(pk.in_(ids[i:i + 500])))
        removed[t.name] = len(ids)
    from models import Organization
    db.session.execute(delete(Organization).where(Organization.id == org_id))
    return removed
