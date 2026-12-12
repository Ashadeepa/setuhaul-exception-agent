"""Web API and the one-page chat + ops panel.

Run:  uvicorn setuhaul.api:app --reload
"""
from __future__ import annotations

import asyncio
import json
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import access, agent, capacity as cap, clock, db, escalation, llm, mailer, memory as mem, tools
from .config import load_env

load_env()

STATIC = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_app):
    if not db.db_path().exists() or os.environ.get("SETUHAUL_RESET_ON_START") == "1":
        db.reset()
    sender = asyncio.create_task(_email_loop())
    try:
        yield
    finally:
        sender.cancel()


def deliver_email_once() -> dict:
    con = db.connect()
    try:
        return mailer.deliver_pending(con, clock.now(con))
    finally:
        con.close()


async def _email_loop():
    """Send queued ops emails after their booking or escalation has committed."""
    interval = float(os.environ.get("EMAIL_POLL_SECONDS", "5"))
    while True:
        try:
            await asyncio.to_thread(deliver_email_once)
        except Exception as e:  # never let email problems stop the app; the rows stay QUEUED
            print(f"email delivery error: {e}")
        await asyncio.sleep(interval)


app = FastAPI(title="SetuHaul exception agent", lifespan=lifespan)
app.add_middleware(access.PasswordGate)


@app.get("/health")
def health():
    """Load balancer health check: the database opens and the clock reads."""
    con = _con()
    try:
        return {"ok": True, "now": clock.now(con)}
    finally:
        con.close()


def _con():
    return db.connect()


class NewThread(BaseModel):
    driver_id: str


class DriverMessage(BaseModel):
    text: str
    external_id: str | None = None


class ClockChange(BaseModel):
    advance_min: float | None = None
    set_to: str | None = None


class Ack(BaseModel):
    note: str = "Acknowledged"


class Race(BaseModel):
    slot_id: str = "SLOT-JAI-006"
    max_drivers: int = 10


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/drivers")
def drivers():
    con = _con()
    try:
        now = clock.now(con)
        out = []
        for d in con.execute("SELECT driver_id, driver_name FROM drivers ORDER BY driver_id"):
            ships = con.execute("""SELECT shipment_id, current_status, destination_facility_id FROM shipments
                                   WHERE driver_id=? ORDER BY original_eta_ts""", (d["driver_id"],)).fetchall()
            out.append({"driver_id": d["driver_id"], "name": d["driver_name"],
                        "shipments": [dict(s) for s in ships]})
        return {"now": now, "drivers": out}
    finally:
        con.close()


@app.post("/api/threads")
def new_thread(body: NewThread):
    con = _con()
    try:
        return {"thread_id": agent.start_thread(con, body.driver_id)}
    except ValueError as e:
        raise HTTPException(404, str(e))
    finally:
        con.close()


@app.get("/api/threads/{thread_id}")
def get_thread(thread_id: str):
    con = _con()
    try:
        msgs = con.execute("""SELECT sender_type, message_text, message_ts, is_duplicate FROM chat_messages
                              WHERE thread_id=? ORDER BY message_ts, rowid""", (thread_id,)).fetchall()
        return {"thread_id": thread_id, "messages": [dict(m) for m in msgs]}
    finally:
        con.close()


@app.post("/api/threads/{thread_id}/messages")
def post_message(thread_id: str, body: DriverMessage, request: Request):
    refused = access.limiter.check(access.client_ip(request))
    if refused:
        return access.limited(refused)
    try:
        return agent.handle_message(thread_id, body.text, external_id=body.external_id)
    except llm.ModelUnavailable as e:
        raise HTTPException(503, str(e))
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.get("/api/ops/board")
def ops_board(facility_id: str = "FAC-JAI-01"):
    con = _con()
    try:
        return cap.board(con, facility_id, clock.now(con))
    finally:
        con.close()


@app.get("/api/ops/replan")
def ops_replan(facility_id: str = "FAC-JAI-01"):
    """Scheduling tool: the globally wait-minimising facility-wide plan. Read-only; books nothing."""
    con = _con()
    try:
        return cap.full_facility_replan(con, facility_id, clock.now(con))
    finally:
        con.close()


@app.post("/api/ops/replan/apply")
def ops_replan_apply(facility_id: str = "FAC-JAI-01"):
    """Execute the current facility replan. Each move goes through the normal hold+confirm path."""
    con = _con()
    try:
        return cap.apply_facility_replan(con, facility_id, clock.now(con))
    finally:
        con.close()


@app.get("/api/ops/state")
def ops_state():
    con = _con()
    try:
        now = clock.now(con)
        holds = con.execute("""SELECT hold_id, shipment_id, slot_ids, expires_at FROM slot_holds
                               WHERE hold_status='ACTIVE' AND expires_at>? ORDER BY expires_at""", (now,)).fetchall()
        escs = con.execute("""SELECT escalation_id, shipment_id, driver_id, reason_code, summary, assigned_to,
                                     delivery_status, created_at, record_json FROM escalations
                              ORDER BY created_at DESC""").fetchall()
        log = con.execute("""SELECT sim_time, actor, action, shipment_id, outcome, detail_json FROM decision_log
                             ORDER BY log_id DESC LIMIT 40""").fetchall()
        emails = con.execute("""SELECT email_id, kind, source_id, to_address, subject, status, attempts, last_error,
                                       created_at, sent_at, sent_to FROM email_outbox
                                ORDER BY created_at DESC, rowid DESC LIMIT 20""").fetchall()
        email_by_source = {r["source_id"]: r["status"] for r in con.execute(
            "SELECT source_id, status FROM email_outbox WHERE kind='escalation'")}
        return {
            "now": now,
            "now_hhmm": clock.hhmm(now),
            "model": os.environ.get("BEDROCK_MODEL_ID") or None,
            "memory": mem.describe(mem.make_memory(db.connect)),
            "email": mailer.describe(),
            "emails": [dict(e) for e in emails],
            "holds": [{**dict(h), "expires_hhmm": clock.hhmm(h["expires_at"])} for h in holds],
            "escalations": [{**{k: e[k] for k in e.keys() if k != "record_json"},
                             "record": json.loads(e["record_json"]),
                             "email_status": email_by_source.get(e["escalation_id"])} for e in escs],
            "decision_log": [{**dict(r), "detail": json.loads(r["detail_json"] or "{}")} for r in log],
        }
    finally:
        con.close()


@app.post("/api/ops/clock")
def ops_clock(body: ClockChange):
    con = _con()
    try:
        if body.set_to:
            clock.set_now(con, body.set_to)
        elif body.advance_min:
            clock.advance(con, body.advance_min)
        return {"now": clock.now(con)}
    finally:
        con.close()


@app.post("/api/ops/reset")
def ops_reset():
    db.reset()
    return {"ok": True}


@app.post("/api/ops/escalations/{escalation_id}/ack")
def ops_ack(escalation_id: str, body: Ack):
    con = _con()
    try:
        escalation.acknowledge(con, escalation_id, body.note, clock.now(con))
        return {"ok": True}
    finally:
        con.close()


@app.post("/api/ops/race")
def ops_race(body: Race):
    """Integrity demo: every shipment that could use this slot tries to hold it at the same instant."""
    con = _con()
    try:
        now = clock.now(con)
        sl = con.execute("SELECT facility_id FROM appointment_slots WHERE slot_id=?", (body.slot_id,)).fetchone()
        if sl is None:
            raise HTTPException(404, "Unknown slot")
        candidates = []
        for s in con.execute("""SELECT shipment_id FROM shipments WHERE destination_facility_id=?
                                ORDER BY shipment_id""", (sl["facility_id"],)):
            try:
                snap, ev = cap.evaluate(con, s["shipment_id"], now, only_first_slot=body.slot_id)
                cap.preconditions(snap)
            except cap.CapacityError:
                continue
            if ev.options:
                candidates.append(s["shipment_id"])
        candidates = candidates[: body.max_drivers]
    finally:
        con.close()
    return run_race(body.slot_id, candidates)


def run_race(slot_id: str, shipment_ids: list[str], *, confirm: bool = True) -> dict:
    barrier = threading.Barrier(len(shipment_ids)) if shipment_ids else None
    results: dict[str, dict] = {}

    def worker(sid: str):
        con = db.connect()
        try:
            barrier.wait()
            now = clock.now(con)
            r = cap.hold_slot(con, sid, slot_id, now, actor=f"race:{sid}")
            if r.get("ok") and confirm:
                r = {"hold": r, "confirm": cap.confirm_booking(con, r["hold_id"], now, actor=f"race:{sid}")}
            results[sid] = r
        finally:
            con.close()

    threads = [threading.Thread(target=worker, args=(s,)) for s in shipment_ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    winners = [s for s, r in results.items() if r.get("ok") or (r.get("confirm") or {}).get("ok")]
    con = db.connect()
    try:
        claims = con.execute("SELECT COUNT(*) FROM slot_claims WHERE slot_id=?", (slot_id,)).fetchone()[0]
        active = con.execute("""SELECT COUNT(*) FROM appointments WHERE slot_id=?
                                AND appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')""",
                             (slot_id,)).fetchone()[0]
    finally:
        con.close()
    return {"slot_id": slot_id, "contenders": shipment_ids, "winners": winners,
            "losers": {s: (r.get("code") or (r.get("confirm") or {}).get("code")) for s, r in results.items()
                       if s not in winners},
            "claims_on_slot": claims, "active_appointments_on_slot": active,
            "double_booked": active > 1 or claims > 1}


# ------------------------------------------------ internal: called by the agent loop in AgentCore

class ToolCall(BaseModel):
    thread_id: str
    driver_id: str
    name: str
    args: dict = {}
    facts: dict = {}


class LogEntry(BaseModel):
    thread_id: str
    driver_id: str
    actor: str
    action: str
    shipment_id: str | None = None
    outcome: str
    detail: dict = {}


class ShipmentNote(BaseModel):
    thread_id: str
    driver_id: str
    shipment_id: str


def _internal(con, authorization: str | None, thread_id: str, driver_id: str):
    """Bearer-token check, then the thread must exist and belong to that driver."""
    import secrets
    token = os.environ.get("AGENT_INTERNAL_TOKEN")
    if not token:
        raise HTTPException(404, "Not found")
    given = (authorization or "").removeprefix("Bearer ").strip()
    if not secrets.compare_digest(given.encode(), token.encode()):
        raise HTTPException(401, "Bad internal token")
    row = con.execute("SELECT driver_id FROM chat_threads WHERE thread_id=?", (thread_id,)).fetchone()
    if row is None or row["driver_id"] != driver_id:
        raise HTTPException(403, "Thread does not belong to this driver")


@app.post("/internal/agent/tool")
def internal_tool(body: ToolCall, authorization: str | None = Header(default=None)):
    """Run one gated tool call for the remote agent; tools stay scoped to the thread's driver."""
    con = _con()
    try:
        _internal(con, authorization, body.thread_id, body.driver_id)
        facts = body.facts
        ctx = tools.ToolContext(con, body.driver_id, body.thread_id, facts, facts.setdefault("transcript", []))
        result, is_error = tools.call(ctx, body.name, body.args)
        return {"result": json.loads(json.dumps(result, default=str)), "is_error": is_error, "facts": facts}
    finally:
        con.close()


@app.post("/internal/agent/log")
def internal_log(body: LogEntry, authorization: str | None = Header(default=None)):
    con = _con()
    try:
        _internal(con, authorization, body.thread_id, body.driver_id)
        cap.log(con, body.actor, body.action, body.shipment_id, body.outcome, body.detail)
        return {"ok": True}
    finally:
        con.close()


@app.post("/internal/agent/note")
def internal_note(body: ShipmentNote, authorization: str | None = Header(default=None)):
    con = _con()
    try:
        _internal(con, authorization, body.thread_id, body.driver_id)
        con.execute("UPDATE chat_threads SET shipment_id=COALESCE(shipment_id, ?) WHERE thread_id=?",
                    (body.shipment_id, body.thread_id))
        return {"ok": True}
    finally:
        con.close()

