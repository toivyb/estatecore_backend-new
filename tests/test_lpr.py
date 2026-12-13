import importlib
import sys

import pytest


def _load(monkeypatch, key=None, **env):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.delenv("LPR_API_KEY", raising=False)
    for k in ("LPR_ALLOW_INSECURE", "LPR_ALLOW_QUERY_KEY"):
        monkeypatch.delenv(k, raising=False)
    if key:
        monkeypatch.setenv("LPR_API_KEY", key)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    sys.modules.pop("main", None)
    return importlib.import_module("main").app.test_client()


def test_unset_key_fails_closed(monkeypatch):
    c = _load(monkeypatch)
    assert c.get("/api/lpr_events").status_code == 401
    assert c.get("/api/lpr_events/csv").status_code == 401
    assert c.post("/api/lpr_events", json={"plate": "ABC123"}).status_code == 401
    assert c.get("/health").status_code == 200


def test_insecure_flag_requires_development(monkeypatch):
    c = _load(monkeypatch, LPR_ALLOW_INSECURE="1", FLASK_ENV="production")
    assert c.get("/api/lpr_events").status_code == 401


def test_key_required_header_only_by_default(monkeypatch):
    c = _load(monkeypatch, key="s3cret-key")
    assert c.get("/api/lpr_events").status_code == 401
    assert c.get("/api/lpr_events", headers={"X-LPR-Key": "wrong"}).status_code == 401
    assert c.get("/api/lpr_events?api_key=s3cret-key").status_code == 401       # query key off by default
    assert c.get("/api/lpr_events", headers={"X-LPR-Key": "s3cret-key"}).status_code == 200
    r = c.post("/api/lpr_events", json={"plate": "abc 123"}, headers={"X-LPR-Key": "s3cret-key"})
    assert r.status_code == 201


def test_query_key_opt_in(monkeypatch):
    c = _load(monkeypatch, key="s3cret-key", LPR_ALLOW_QUERY_KEY="1")
    assert c.get("/api/lpr_events?api_key=s3cret-key").status_code == 200
    assert c.get("/api/lpr_events?api_key=nope").status_code == 401
