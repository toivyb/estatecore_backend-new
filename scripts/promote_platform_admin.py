"""Make an existing login the PLATFORM admin (sees every customer organisation).

Usage:  python scripts/promote_platform_admin.py you@company.com
Customers' own account owners are role 'super_admin' and only ever see their own organisation.
Only run this for the operator of the whole platform.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    from estatecore_backend import create_app
    from extensions import db
    from models import User
    app = create_app()
    with app.app_context():
        u = User.query.filter(db.func.lower(User.email) == sys.argv[1].strip().lower()).first()
        if not u:
            raise SystemExit("No such user")
        u.role = "platform_admin"
        u.token_version = (u.token_version or 0) + 1          # signs out their current sessions
        db.session.commit()
        print(f"{u.email} is now platform_admin. Log in again.")
