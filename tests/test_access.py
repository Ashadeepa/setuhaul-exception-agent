"""Hosted-demo protection: password gate, open health check, chat message caps."""
from fastapi.testclient import TestClient

from setuhaul import access
from setuhaul.api import app


def test_no_password_configured_means_open(con, monkeypatch):
    monkeypatch.delenv("DEMO_PASSWORD", raising=False)
    with TestClient(app) as c:
        assert c.get("/").status_code == 200


def test_password_gate(con, monkeypatch):
    monkeypatch.setenv("DEMO_PASSWORD", "s3cret")
    with TestClient(app) as c:
        assert c.get("/health").json()["ok"]                      # load balancer needs no password
        assert c.get("/").status_code == 401
        assert c.get("/api/ops/state", auth=("x", "wrong")).status_code == 401
        assert c.post("/api/ops/reset").status_code == 401         # nobody can wipe a live demo
        assert c.get("/api/ops/state", auth=("anyone", "s3cret")).status_code == 200


def test_chat_caps(monkeypatch):
    monkeypatch.setenv("CHAT_LIMIT_PER_IP", "2")
    monkeypatch.setenv("CHAT_LIMIT_PER_DAY", "3")
    lim = access.ChatLimiter()
    assert lim.check("a") is None and lim.check("a") is None
    assert "10 minutes" in lim.check("a")                          # per visitor
    assert lim.check("b") is None
    assert "today" in lim.check("c")                               # whole demo, all visitors
