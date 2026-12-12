import pytest

from setuhaul import clock, db, llm


@pytest.fixture()
def con(tmp_path, monkeypatch):
    """Fresh working database at the 10:15 as-of time, clock frozen."""
    path = tmp_path / "test.db"
    monkeypatch.setenv("SETUHAUL_DB", str(path))
    # Tests never use settings from a developer's .env: no hosted password, external memory,
    # real email or remote agent runtime unless a test turns one on itself.
    for key in ("UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN", "DEMO_PASSWORD", "RESEND_API_KEY",
                "EMAIL_REDIRECT_TO", "AGENT_RUNTIME", "AGENTCORE_URL", "AGENTCORE_RUNTIME_ARN",
                "AGENT_INTERNAL_TOKEN", "SETUHAUL_API_URL"):
        monkeypatch.delenv(key, raising=False)
    db.reset(path, frozen=True)
    c = db.connect(path)
    yield c
    c.close()
    llm.set_model(None)


@pytest.fixture()
def now(con):
    return clock.now(con)
