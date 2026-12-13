"""The real address of the person making a request.

On the PC the app server (serve-web.js, or cloudflared in front of it) forwards every API call from 127.0.0.1,
so request.remote_addr is the same for everyone and one busy user could use up everybody's rate limit (or lock
out logins). The app server puts the caller's real address in X-Forwarded-For; it is only believed when the
request really comes from this machine, so nobody can fake it by calling the API port directly.
"""
import ipaddress

from flask import has_request_context, request


def _loopback(addr):
    try:
        return ipaddress.ip_address(addr or "").is_loopback
    except ValueError:
        return False


def client_ip():
    if not has_request_context():
        return None
    addr = request.remote_addr or ""
    if _loopback(addr):
        fwd = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        try:
            return str(ipaddress.ip_address(fwd)) if fwd else addr
        except ValueError:
            return addr
    return addr
