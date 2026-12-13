"""Switch this computer's EstateCore to production mode (run by switch-to-production.bat).

Changes only these lines in .env (everything else, including your secrets, is kept as it is and never printed):
  FLASK_ENV=production                 real error handling, background jobs, the production web server
  CORS_ORIGINS=<your app address>      only your own app may call the API from a browser
  ALLOW_MEMORY_RATE_LIMITS=1           one server process, so in-memory login limits are fine
  BACKEND_HOST=127.0.0.1               the API only answers this computer (the app server and tunnel forward to it)
The app address comes from the command line, else the Cloudflare tunnel's config, else what is already in .env.
A dated copy of the old .env is kept next to it.
"""
import datetime
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ENV = os.path.join(ROOT, ".env")


def _tunnel_hosts():
    hosts = []
    for path in (r"C:\ProgramData\cloudflared\config.yml", os.path.expanduser(r"~\.cloudflared\config.yml")):
        try:
            with open(path, encoding="utf-8") as f:
                hosts += re.findall(r"hostname:\s*([A-Za-z0-9.\-]+)", f.read())
        except OSError:
            pass
    return hosts


def main():
    if not os.path.exists(ENV):
        print("No .env file here: run setup-autostart first.")
        return 1
    with open(ENV, encoding="utf-8") as f:
        lines = f.read().splitlines()
    cur = {}
    for ln in lines:
        m = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$", ln)
        if m:
            cur[m.group(1)] = m.group(2).strip()
    missing = [k for k in ("SECRET_KEY", "JWT_SECRET_KEY", "DATABASE_URL") if not cur.get(k)]
    if missing:
        print("Can't switch: .env is missing " + ", ".join(missing))
        return 1
    origins = [a.rstrip("/") for a in sys.argv[1:] if a.startswith(("https://", "http://"))]
    origins += [f"https://{h}" for h in _tunnel_hosts()]
    origins += [o.strip() for o in cur.get("CORS_ORIGINS", "").split(",") if o.strip() and o.strip() != "*"]
    origins += ["http://localhost:19006", "http://127.0.0.1:19006"]
    seen, clean = set(), []
    for o in origins:
        if re.fullmatch(r"https?://[A-Za-z0-9.\-]+(:[0-9]{2,5})?", o) and o not in seen:
            seen.add(o)
            clean.append(o)
    want = {"FLASK_ENV": "production", "CORS_ORIGINS": ",".join(clean), "ALLOW_MEMORY_RATE_LIMITS": "1",
            "BACKEND_HOST": cur.get("BACKEND_HOST") or "127.0.0.1"}
    backup = ENV + ".bak-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    shutil.copy2(ENV, backup)
    out, done = [], set()
    for ln in lines:
        m = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*=", ln)
        if m and m.group(1) in want:
            if m.group(1) not in done:
                out.append(f"{m.group(1)}={want[m.group(1)]}")
                done.add(m.group(1))
            continue
        out.append(ln)
    out += [f"{k}={v}" for k, v in want.items() if k not in done]
    with open(ENV, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out) + "\n")
    print("Production mode set. Allowed app addresses: " + ", ".join(clean))
    print("Old settings kept in " + os.path.basename(backup))
    return 0


if __name__ == "__main__":
    sys.exit(main())
