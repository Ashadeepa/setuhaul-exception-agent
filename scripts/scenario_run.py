"""Scenario run (deliverable 4): several drivers on ONE shared Jaipur schedule.

    python -m scripts.scenario_run            # scripted agent, no AWS needed; deterministic
    python -m scripts.scenario_run --live     # the real agent on Bedrock (needs BEDROCK_MODEL_ID)

What it shows, in the brief's order:
  1. A driver reports a vague delay and answers a clarifying question       (DRV013)
  2. A driver asks for later options and compares them                       (DRV006)
  3. Several requests run against the same facility schedule                 (DRV013, DRV006, DRV012)
  4. Two requests compete for the same slot                                  (DRV006 vs DRV012, D4 12:00)
  5. An option disappears and the driver sees what happens                   (DRV006's pick is taken)
  6. A case ends in escalation because no safe automatic outcome exists      (DRV015, reefer at 16:30)

Scripted mode replaces only the language model, with a fixed list of tool calls and
replies written from the tool results. Everything else is the real system: tools,
guardrails, capacity layer, database. Live mode sends the same driver messages to
Bedrock and lets the model choose. Output: a markdown transcript plus the brief's measures.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

from setuhaul import agent, capacity as cap, clock, db, escalation, llm, memory as mem
from setuhaul.config import load_env

ROOT = Path(__file__).resolve().parent.parent
MORNING = "2026-08-04T10:15:00+05:30"
EVENING = "2026-08-04T16:30:00+05:30"


# --------------------------------------------------------------------------- scripted stand-in for the model

def T(name, **args):
    return ("tool", name, args)


REPLY = ("reply",)                      # write the reply from this turn's tool results
ASK_TIME = ("text", "Thanks for telling me. What time do you now expect to reach Jaipur DC?")

STEPS = {
    "DRV013-1": [T("get_my_shipments"), ASK_TIME],
    "DRV013-2": [T("record_eta", shipment_id="SHP1013", eta_time="11:40", confidence="MEDIUM",
                   driver_words="Around 11:40, the truck is moving now.", reason_code="TRAFFIC"),
                 T("find_slot_options", shipment_id="SHP1013"), REPLY],
    "DRV006-1": [T("get_my_shipments"), T("find_slot_options", shipment_id="SHP1006", earliest_start="12:00"), REPLY],
    "DRV012-1": [T("record_eta", shipment_id="SHP1012", eta_time="11:10", confidence="HIGH",
                   driver_words="Tyre repaired, I can reach 11:10.", reason_code="BREAKDOWN"),
                 T("find_slot_options", shipment_id="SHP1012"), REPLY],
    "DRV006-2": [T("find_slot_options", shipment_id="SHP1006", earliest_start="14:00"), REPLY],
    "DRV012-2": [T("hold_slot", shipment_id="SHP1012", slot_id="$OPT1"), REPLY],
    "DRV006-3": [T("hold_slot", shipment_id="SHP1006", slot_id="$OPT1"), REPLY],
    "DRV006-4": [T("hold_slot", shipment_id="SHP1006", slot_id="$FRESH1"), REPLY],
    "DRV012-3": [T("confirm_booking", hold_id="$HOLD"), REPLY],
    "DRV006-5": [T("confirm_booking", hold_id="$HOLD"), REPLY],
    "DRV013-3": [T("hold_slot", shipment_id="SHP1013", slot_id="$OPT1"), REPLY],
    "DRV013-4": [T("hold_slot", shipment_id="SHP1013", slot_id="$FRESH1"), REPLY],
    "DRV013-5": [T("confirm_booking", hold_id="$HOLD"), REPLY],
    "DRV015-1": [T("find_slot_options", shipment_id="SHP1015"),
                 T("escalate_to_operations", shipment_id="SHP1015", reason_code="NO_FEASIBLE_SLOT",
                   summary="Reefer load arrives 18:30; the only reefer dock, D5, is under maintenance 18:00-22:00.",
                   driver_needs="Unload tonight, or a decision on where the load waits. Driver is 2 hours out."),
                 REPLY],
}


class ScriptedAgent:
    """Plays one turn's fixed steps. Slot and hold IDs are resolved from live state, never hard-coded."""

    def __init__(self, steps, thread_id, shipment_id):
        self.steps, self.thread_id, self.shipment_id = list(steps), thread_id, shipment_id

    def converse(self, *, system, messages, tool_config):
        step = self.steps.pop(0)
        if step[0] == "tool":
            _, name, args = step
            args = {k: self._resolve(v, messages) for k, v in args.items()}
            block = {"toolUse": {"toolUseId": f"s{len(self.steps)}-{name}", "name": name, "input": args}}
            return {"output": {"message": {"role": "assistant", "content": [block]}}, "stopReason": "tool_use"}
        text = step[1] if step[0] == "text" else compose_reply(_turn_results(messages))
        return {"output": {"message": {"role": "assistant", "content": [{"text": text}]}}, "stopReason": "end_turn"}

    def _resolve(self, v, messages):
        if not isinstance(v, str) or not v.startswith("$"):
            return v
        con = db.connect()
        try:
            if v == "$HOLD":
                row = con.execute("""SELECT hold_id FROM slot_holds WHERE shipment_id=? AND hold_status='ACTIVE'
                                     ORDER BY created_at DESC, rowid DESC LIMIT 1""", (self.shipment_id,)).fetchone()
                return row[0] if row else "none"
            facts = json.loads(con.execute("SELECT messages_json FROM agent_state WHERE thread_id=?",
                                           (self.thread_id,)).fetchone()[0])["facts"]
            if v == "$OPT1":
                return facts["offered_slots"][self.shipment_id][0]
            if v == "$FRESH1":   # first alternative returned with the last refused hold
                state = json.loads(con.execute("SELECT messages_json FROM agent_state WHERE thread_id=?",
                                               (self.thread_id,)).fetchone()[0])
                for name, res in reversed(_results_in(state["messages"])):
                    if name == "hold_slot" and res.get("fresh_options"):
                        return res["fresh_options"][0]["first_slot_id"]
        finally:
            con.close()
        return v


def _results_in(messages):
    names, out = {}, []
    for m in messages:
        for b in m["content"]:
            if "toolUse" in b:
                names[b["toolUse"]["toolUseId"]] = b["toolUse"]["name"]
            if "toolResult" in b:
                out.append((names.get(b["toolResult"]["toolUseId"]), b["toolResult"]["content"][0]["json"]))
    return out


def _turn_results(messages):
    start = max(i for i, m in enumerate(messages)
                if m["role"] == "user" and any("text" in b for b in m["content"]))
    return _results_in(messages[start:])


def _options(opts):
    return "\n".join(f"{i + 1}. Dock {o['dock_code']}, {o['start_hhmm']} to {o['end_hhmm']}" for i, o in enumerate(opts))


def compose_reply(results) -> str:
    """Write the driver-facing reply from the last meaningful tool result only."""
    for name, r in reversed(results):
        if name == "confirm_booking":
            if r.get("ok"):
                return (f"Booked: dock {r['dock']}, {r['start_hhmm']} to {r['end_hhmm']}. "
                        "Your earlier slot is cancelled. Please report to the gate on arrival.")
            return "That hold had run out, so nothing is booked. Shall I look for what's free now?"
        if name == "hold_slot":
            if r.get("ok"):
                o = r["option"]
                return f"I've held dock {o['dock_code']}, {o['start_hhmm']} to {o['end_hhmm']}, for 5 minutes. Shall I book it?"
            fresh = r.get("fresh_options") or []
            why = "another truck has just taken that slot" if r.get("code") == "SLOT_NO_LONGER_AVAILABLE" \
                else "that slot no longer fits your truck"
            return (f"Sorry, {why}. Free right now (not reserved yet):\n{_options(fresh[:3])}\nWhich one would you like?"
                    if fresh else f"Sorry, {why}, and nothing else is free. I'll pass this to operations.")
        if name == "escalate_to_operations":
            return ("No dock that can take your load is free tonight: the only reefer dock is under maintenance "
                    "from 18:00. I've passed this to the shift manager, who will call you. Nothing is booked yet.")
        if name == "find_slot_options":
            if r.get("options"):
                return f"Free right now (not reserved yet):\n{_options(r['options'])}\nWhich one would you like?"
    return "Sorry, could you tell me again what you need?"


# --------------------------------------------------------------------------- the scenario

SCRIPT = [
    ("note", "10:15. Morning on the Jaipur schedule: D3 broken until 13:00, D2 still occupied by an overrunning truck."),
    ("say", "DRV013", "I am late by one hour.", "1: vague delay"),
    ("say", "DRV013", "Around 11:40, the truck is moving now.", "1: answers the clarifying question"),
    ("say", "DRV006", "Jaipur load. Traffic after Shahpura, reaching 11:20. Any slot after 12?", "2, 3: asks for later options"),
    ("say", "DRV012", "Tyre repaired, I can reach 11:10. What slots are free?", "3: second request on the same schedule"),
    ("say", "DRV006", "Anything later in the afternoon, after 14:00?", "2: compares with later options"),
    ("say", "DRV012", "First one please.", "4: picks D4 12:00"),
    ("say", "DRV006", "OK, the 12:00 one then.", "4, 5: picks the same slot a moment later"),
    ("say", "DRV006", "Fine, the first of those.", "5: picks from the fresh options"),
    ("say", "DRV012", "yes", "4: confirms"),
    ("say", "DRV006", "yes, book it", "confirms the alternative"),
    ("say", "DRV013", "The first one please.", "5: its first option has gone too"),
    ("say", "DRV013", "The first one of those.", "picks from fresh options"),
    ("say", "DRV013", "yes", "confirms"),
    ("clock", EVENING, "16:30. Evening."),
    ("say", "DRV015", "Evening traffic. ETA 6:30. Can the reefer unload tonight?", "6: no feasible slot"),
    ("ack", "Shift manager acknowledges the escalation in the ops panel."),
]

SHIP = {"DRV013": "SHP1013", "DRV006": "SHP1006", "DRV012": "SHP1012", "DRV015": "SHP1015"}


def run(live: bool, out: Path) -> dict:
    workdir = Path(tempfile.mkdtemp(prefix="scenario-"))
    path = workdir / "scenario.db"
    os.environ["SETUHAUL_DB"] = str(path)
    db.reset(path, start=MORNING, frozen=True)
    con = db.connect(path)
    memory = mem.SqliteMemory(db.connect)
    baseline = {r["appointment_id"]: (r["shipment_id"], r["appointment_status"]) for r in con.execute(
        "SELECT appointment_id, shipment_id, appointment_status FROM appointments")}
    threads, turns_by_driver, log = {}, {}, []
    model = llm.CountingModel(llm.BedrockModel()) if live else None
    started = time.time()
    for step in SCRIPT:
        if step[0] == "note":
            log.append({"kind": "note", "text": step[1]})
        elif step[0] == "clock":
            clock.set_now(con, step[1], frozen=True)
            log.append({"kind": "note", "text": step[2]})
        elif step[0] == "ack":
            for e in con.execute("SELECT escalation_id FROM escalations WHERE delivery_status='QUEUED'").fetchall():
                escalation.acknowledge(con, e[0], "Shift manager calling the driver", clock.now(con))
            log.append({"kind": "note", "text": step[1]})
        else:
            _, driver, text, point = step
            if driver not in threads:
                threads[driver] = agent.start_thread(con, driver)
            n = turns_by_driver[driver] = turns_by_driver.get(driver, 0) + 1
            m = model or ScriptedAgent(STEPS[f"{driver}-{n}"], threads[driver], SHIP[driver])
            t0 = time.time()
            r = agent.handle_message(threads[driver], text, memory=memory, model=m)
            log.append({"kind": "turn", "time": clock.hhmm(clock.now(con)), "driver": driver, "point": point,
                        "text": text, "reply": r["reply"], "tools": r.get("tool_calls", []),
                        "guardrails": r.get("guardrails", []), "seconds": round(time.time() - t0, 2)})
    measures = measure(con, baseline, log, threads)
    measures["wall_seconds"] = round(time.time() - started, 1)
    if model:
        measures["model"] = {"id": model.inner.model_id, "calls": model.calls, "input_tokens": model.input_tokens,
                             "output_tokens": model.output_tokens, "seconds": round(model.seconds, 1)}
    write(out, log, measures, live)
    con.close()
    return measures


def measure(con, baseline, log, threads) -> dict:
    turns = [t for t in log if t["kind"] == "turn"]
    calls = [c for t in turns for c in t["tools"]]
    outcomes = {}
    for d, sid in SHIP.items():
        a = cap.current_appointment(con, sid)
        esc = con.execute("SELECT 1 FROM escalations WHERE shipment_id=?", (sid,)).fetchone()
        outcomes[d] = "escalated" if esc else ("rebooked" if a and a["booking_source"] == "DRIVER_CHAT" else "open")
    resolved = sum(1 for o in outcomes.values() if o == "rebooked")
    doubles = con.execute("""SELECT COUNT(*) FROM (SELECT slot_id FROM appointments
                             WHERE appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')
                             GROUP BY slot_id HAVING COUNT(*) > 1)""").fetchone()[0]
    others_moved = [aid for aid, (sid, st) in baseline.items() if sid not in SHIP.values()
                    and con.execute("SELECT appointment_status FROM appointments WHERE appointment_id=?",
                                    (aid,)).fetchone()[0] != st]
    waits = []
    for d, sid in SHIP.items():
        a = cap.current_appointment(con, sid)
        if a and a["booking_source"] == "DRIVER_CHAT":
            eta = cap.effective_eta(con, sid, clock.now(con) if sid != "SHP1015" else MORNING)
            ready = clock.add_min(eta["eta"], cap.GATE_TO_DOCK_MIN)
            waits.append(max(0, clock.minutes_between(ready, a["slot_start_ts"])))
    window = con.execute("""SELECT sl.slot_id FROM appointment_slots sl JOIN docks d USING (dock_id)
                            WHERE sl.facility_id='FAC-JAI-01' AND sl.slot_status='OPEN'
                              AND sl.slot_start_ts >= '2026-08-04T11:00:00+05:30'
                              AND sl.slot_start_ts < '2026-08-04T18:00:00+05:30'""").fetchall()
    usable = [s[0] for s in window
              if not cap._event_overlap(con, *con.execute("SELECT dock_id, slot_start_ts, slot_end_ts FROM appointment_slots "
                                                          "WHERE slot_id=?", (s[0],)).fetchone())]
    used = sum(1 for s in usable if con.execute("SELECT 1 FROM slot_claims WHERE slot_id=? AND claim_kind='APPOINTMENT'",
                                                (s,)).fetchone())
    esc = con.execute("SELECT record_json, delivery_status FROM escalations").fetchall()
    complete = sum(1 for e in esc if e["delivery_status"] == "ACKNOWLEDGED" and all(
        json.loads(e["record_json"]).get(k) for k in ("summary", "driver_needs", "context", "transcript_tail")))
    per_driver = {}
    for t in turns:
        p = per_driver.setdefault(t["driver"], {"turns": 0, "questions": 0, "seconds": 0.0})
        p["turns"] += 1
        p["questions"] += "?" in t["reply"]
        p["seconds"] += t["seconds"]
    return {
        "conversations": len(threads), "driver_turns": len(turns), "outcomes": outcomes,
        "share_resolved_without_takeover": f"{resolved}/{len(SHIP)}",
        "conflicting_allocations": doubles,
        "options_found_infeasible_when_picked": sum(1 for c in calls if c["tool"] in ("hold_slot", "confirm_booking")
                                                    and c["result"].get("code") in ("SLOT_NO_LONGER_AVAILABLE",
                                                                                    "SLOT_NOT_FEASIBLE",
                                                                                    "HOLD_NOT_ACTIVE")),
        "no_slot_escalations_complete": f"{complete}/{len(esc)}",
        "avg_planned_wait_min": round(sum(waits) / len(waits), 1) if waits else None,
        "slot_utilisation_11_to_18": f"{used}/{len(usable)} usable Jaipur slots booked",
        "priority_policy_violations": len(others_moved),
        "clarification_questions_per_conversation": round(sum(p["questions"] for p in per_driver.values())
                                                          / len(per_driver), 2),
        "guardrail_events": sum(len(t["guardrails"]) for t in turns),
        "per_driver": per_driver,
    }


def write(out: Path, log, m, live) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    mode = f"live, model `{m['model']['id']}`" if live else "scripted agent (no model), real tools and database"
    lines = [f"# Scenario run: {mode}", "",
             f"Generated {datetime.now(clock.IST).strftime('%d %b %Y %H:%M')} IST by `python -m scripts.scenario_run"
             f"{' --live' if live else ''}`. One shared database; drivers interleaved.", "",
             "## Measures (brief, page 9)", "", "| Measure | Result |", "| --- | --- |",
             f"| Conversations / driver turns | {m['conversations']} / {m['driver_turns']} |",
             f"| Outcomes | {', '.join(f'{d}: {o}' for d, o in m['outcomes'].items())} |",
             f"| Share resolved without manual takeover | {m['share_resolved_without_takeover']} |",
             f"| Conflicting or duplicate allocations | {m['conflicting_allocations']} |",
             f"| Options found infeasible when picked (caught by re-check) | {m['options_found_infeasible_when_picked']} |",
             f"| No-slot escalations handled with a complete, acknowledged record | {m['no_slot_escalations_complete']} |",
             f"| Average planned driver wait after rescheduling (arrival + 15 min to slot start) | {m['avg_planned_wait_min']} min |",
             f"| Warehouse slot utilisation, Jaipur 11:00-18:00 | {m['slot_utilisation_11_to_18']} |",
             f"| Priority-policy violations (other trucks' bookings moved) | {m['priority_policy_violations']} |",
             f"| Clarification questions per conversation | {m['clarification_questions_per_conversation']} |",
             f"| Guardrail interventions | {m['guardrail_events']} |",
             f"| Elapsed (whole run) | {m['wall_seconds']} s |", ""]
    if m.get("model"):
        lines += [f"Model calls: {m['model']['calls']}, tokens in/out {m['model']['input_tokens']}/"
                  f"{m['model']['output_tokens']}, model time {m['model']['seconds']} s.", ""]
    lines += ["## Transcript", ""]
    for e in log:
        if e["kind"] == "note":
            lines += [f"**{e['text']}**", ""]
            continue
        lines.append(f"**{e['time']} {e['driver']}** ({e['point']}): {e['text']}")
        for c in e["tools"]:
            r = c["result"]
            outcome = r.get("status") or r.get("code") or r.get("appointment_id") or r.get("hold_id") or (
                "ok" if r.get("ok", True) else "refused")
            lines.append(f"- `{c['tool']}` → {outcome}")
        for g in e["guardrails"]:
            lines.append(f"- guardrail: {g['code']}")
        lines.append("")
        lines.append("> " + e["reply"].replace("\n", "  \n> "))
        lines.append("")
    out.write_text("\n".join(lines))


def main(argv=None) -> int:
    load_env()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--live", action="store_true", help="use the real agent on Bedrock")
    p.add_argument("--out", help="markdown output path")
    args = p.parse_args(argv)
    out = Path(args.out) if args.out else ROOT / "docs" / ("scenario_run_live.md" if args.live else "scenario_run.md")
    try:
        m = run(args.live, out)
    except llm.ModelUnavailable as e:
        print(e, file=sys.stderr)
        return 2
    print(json.dumps({k: v for k, v in m.items() if k != "per_driver"}, indent=2))
    print(f"Transcript: {out}")
    return 0 if m["conflicting_allocations"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
