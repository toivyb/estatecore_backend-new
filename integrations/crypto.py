"""Encrypt stored integration credentials (Fernet). Key: INTEGRATION_ENC_KEY (a Fernet key), else derived
from SECRET_KEY so credentials are never stored in plain text even on a minimal setup."""
import base64
import hashlib
import json
import os

from cryptography.fernet import Fernet
from flask import current_app


def _fernet():
    key = os.environ.get("INTEGRATION_ENC_KEY")
    if not key:
        key = base64.urlsafe_b64encode(hashlib.sha256(("integrations|" + current_app.config["SECRET_KEY"]).encode()).digest())
    return Fernet(key)


def encrypt_config(cfg):
    return _fernet().encrypt(json.dumps(cfg).encode()).decode()


def decrypt_config(blob):
    return json.loads(_fernet().decrypt(blob.encode()).decode()) if blob else {}
