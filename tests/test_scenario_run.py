"""The scripted scenario run covers the brief's six points and never double-books."""
from scripts.scenario_run import run


def test_scenario_run(tmp_path, monkeypatch):
    monkeypatch.delenv("UPSTASH_REDIS_REST_URL", raising=False)
    out = tmp_path / "run.md"
    m = run(live=False, out=out)
    assert m["outcomes"] == {"DRV013": "rebooked", "DRV006": "rebooked", "DRV012": "rebooked", "DRV015": "escalated"}
    assert m["conflicting_allocations"] == 0 and m["priority_policy_violations"] == 0
    assert m["options_found_infeasible_when_picked"] == 2          # both stale picks were caught
    assert m["no_slot_escalations_complete"] == "1/1"
    assert m["guardrail_events"] == 0
    text = out.read_text()
    assert "another truck has just taken that slot" in text and "shift manager" in text
