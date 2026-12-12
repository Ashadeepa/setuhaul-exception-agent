"""AgentCore split: the agent loop runs in agentcore/app.py, state and decisions stay in the API.

Both apps run in-process; every call between them goes through their real HTTP endpoints.
"""
import pytest
from fastapi.testclient import TestClient

from agentcore.app import app as core_app
from setuhaul import agent, llm, remote
from setuhaul.api import app as api_app

API, CORE, TOKEN = "http://api.test", "http://agentcore.test", "internal-test-token"


@pytest.fixture()
def split(con, monkeypatch):
    """Route API <-> AgentCore traffic to the two in-process apps."""
    api, core = TestClient(api_app), TestClient(core_app)
    calls = []

    def post(url, body, headers):
        calls.append(url)
        client, base = (api, API) if url.startswith(API) else (core, CORE)
        r = client.post(url[len(base):], json=body, headers=headers)
        if r.status_code >= 400:
            raise remote.RemoteError(f"HTTP {r.status_code}: {r.text}")
        return r.json()

    monkeypatch.setattr(remote, "http_post", post)
    monkeypatch.setenv("AGENT_RUNTIME", "agentcore")
    monkeypatch.setenv("AGENTCORE_URL", CORE)
    monkeypatch.delenv("AGENTCORE_RUNTIME_ARN", raising=False)
    monkeypatch.setenv("SETUHAUL_API_URL", API)
    monkeypatch.setenv("AGENT_INTERNAL_TOKEN", TOKEN)
    monkeypatch.delenv("DEMO_PASSWORD", raising=False)
    return calls


def say(tid, text, script):
    llm.set_model(llm.ScriptedModel(script))   # the model used inside the AgentCore app
    return agent.handle_message(tid, text)     # no model passed: the API sends the turn to AgentCore


def test_full_rebooking_runs_through_agentcore(con, split):
    tid = agent.start_thread(con, "DRV006")
    r = say(tid, "Reaching around 11:20. Any slot after 12?",
            [("tool", "get_my_shipments", {}), ("tool", "find_slot_options", {"shipment_id": "SHP1006"}),
             ("text", "1. D4 12:00")])
    assert [c["tool"] for c in r["tool_calls"]] == ["get_my_shipments", "find_slot_options"]
    assert any(u.startswith(CORE + "/invocations") for u in split)
    assert any(u == API + "/internal/agent/tool" for u in split)
    slot = r["tool_calls"][1]["result"]["options"][0]["first_slot_id"]

    hold = say(tid, "first one", [("tool", "hold_slot", {"shipment_id": "SHP1006", "slot_id": slot}),
                                  ("text", "Held")])["tool_calls"][0]["result"]["hold_id"]
    r = say(tid, "yes book it", [("tool", "confirm_booking", {"hold_id": hold}), ("text", "Booked")])
    assert r["tool_calls"][0]["result"]["ok"]

    # The booking, the thread link and the memory all live in the API's database.
    assert con.execute("""SELECT COUNT(*) FROM appointments WHERE shipment_id='SHP1006' AND is_current=1
                          AND appointment_status='CONFIRMED'""").fetchone()[0] == 1
    assert con.execute("SELECT shipment_id FROM chat_threads WHERE thread_id=?", (tid,)).fetchone()[0] == "SHP1006"
    assert con.execute("SELECT COUNT(*) FROM email_outbox WHERE kind='rebooking'").fetchone()[0] == 1


def test_guardrails_still_gate_tools_in_agentcore(con, split):
    tid = agent.start_thread(con, "DRV006")
    r = say(tid, "book it", [("tool", "confirm_booking", {"hold_id": "H-NOTREAL"}), ("text", "Done")])
    assert not r["tool_calls"][0]["ok"]                                       # refused before any DB write
    assert any(e["stage"] == "tool" for e in r["guardrails"])
    logged = con.execute("SELECT action FROM decision_log WHERE actor='guardrail'").fetchall()
    assert any(row["action"] == "gate:confirm_booking" for row in logged)    # logged via /internal/agent/log


def test_tools_stay_scoped_to_the_threads_driver(con, split):
    tid = agent.start_thread(con, "DRV006")
    r = say(tid, "options for SHP1014", [("tool", "find_slot_options", {"shipment_id": "SHP1014"}), ("text", "no")])
    assert not r["tool_calls"][0]["ok"] and "not assigned" in r["tool_calls"][0]["result"]["error"]


def test_internal_endpoints_need_the_token_and_the_right_driver(con, split, monkeypatch):
    tid = agent.start_thread(con, "DRV006")
    api = TestClient(api_app)
    body = {"thread_id": tid, "driver_id": "DRV006", "name": "get_my_shipments", "args": {}, "facts": {}}
    ok = {"Authorization": f"Bearer {TOKEN}"}
    assert api.post("/internal/agent/tool", json=body, headers=ok).status_code == 200
    assert api.post("/internal/agent/tool", json=body).status_code == 401
    assert api.post("/internal/agent/tool", json=body, headers={"Authorization": "Bearer nope"}).status_code == 401
    other = {**body, "driver_id": "DRV004"}                     # someone else's thread
    assert api.post("/internal/agent/tool", json=other, headers=ok).status_code == 403
    monkeypatch.setenv("DEMO_PASSWORD", "pw")                    # the demo password gate does not block it
    assert api.post("/internal/agent/tool", json=body, headers=ok).status_code == 200
    monkeypatch.delenv("AGENT_INTERNAL_TOKEN")                   # no token configured: endpoints are off
    assert api.post("/internal/agent/tool", json=body, headers=ok).status_code == 404


def test_runtime_failure_is_a_retryable_model_outage(con, split, monkeypatch):
    tid = agent.start_thread(con, "DRV006")
    monkeypatch.delenv("SETUHAUL_API_URL")                       # runtime misconfigured
    with pytest.raises(llm.ModelUnavailable):
        say(tid, "late by 20", [("text", "ok")])
    monkeypatch.setenv("SETUHAUL_API_URL", API)
    assert not say(tid, "late by 20", [("text", "ok")])["duplicate"]   # the retry is answered, not deduped


def test_local_mode_is_still_the_default(con, monkeypatch):
    monkeypatch.delenv("AGENT_RUNTIME", raising=False)
    assert remote.agent_runtime() == "local"


def test_session_ids_meet_agentcore_minimum_length():
    assert len(remote.session_id("THR-C0001-abc123")) >= 33
    assert remote.session_id("a") != remote.session_id("b")
