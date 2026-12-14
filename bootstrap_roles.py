"""Platform admin logins are only ever made explicitly.

A login becomes 'platform_admin' only when its email is listed in PLATFORM_ADMIN_EMAILS (Server settings or .env)
AND it doesn't belong to a client organisation (a client's own login, e.g. one created by self sign-up with that
email, is never promoted). scripts/promote_platform_admin.py does the same by hand. Nothing is promoted just
because it has no organisation. Idempotent, and it signs promoted users out once so their tokens match.
"""
import logging
import os

log = logging.getLogger(__name__)


def heal_platform_admins():
    from extensions import db
    from models import User
    try:
        import platform_config
        wanted = {e.strip().lower() for e in (platform_config.get("PLATFORM_ADMIN_EMAILS") or "").split(",") if e.strip()}
        users = []
        if wanted:
            users = User.query.filter(db.func.lower(User.email).in_(wanted), User.role != "platform_admin",
                                      User.org_id.is_(None), User.is_active.isnot(False)).all()
        seen = set()
        for u in users:
            if u.id in seen:
                continue
            seen.add(u.id)
            u.role = "platform_admin"
            u.token_version = (u.token_version or 0) + 1
            log.warning("Promoted %s to platform_admin", u.email)
        if seen:
            db.session.commit()
    except Exception as exc:          # tables may not exist yet (before the first migration)
        db.session.rollback()
        log.info("platform admin heal skipped: %s", exc)
