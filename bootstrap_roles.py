"""Self-healing for the platform operator's login.

After the owner/platform split, a legacy 'super_admin' with no organisation (the operator) would see empty lists.
On every start we make sure such logins become 'platform_admin', and anything listed in PLATFORM_ADMIN_EMAILS
(comma separated, in .env) is platform_admin too. Idempotent, and it signs those users out once so tokens match.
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
        users = User.query.filter(User.role == "super_admin", User.org_id.is_(None)).all()
        if wanted:
            users += User.query.filter(db.func.lower(User.email).in_(wanted), User.role != "platform_admin").all()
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
