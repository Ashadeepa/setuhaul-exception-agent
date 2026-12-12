"""One agent turn: the model loop, tool gates and reply check, with no database of its own.

Everything that touches state goes through a TurnBackend, so the same loop runs in two places:
  LocalBackend   (agent.py)  inside the API process, on the SQLite connection: the default
  RemoteBackend  (remote.py) inside AWS Bedrock AgentCore, calling the API's internal endpoints

The guardrails are the same in both. Capacity decisions never leave the API: a tool call is
executed there, inside its database transaction, and only the result comes back here.
"""
from __future__ import annotations

import json
from typing import Protocol

from . import guardrails as gr, tools

MAX_TOOL_ROUNDS = 8
HISTORY_LIMIT = 40


class TurnBackend(Protocol):
    def call_tool(self, name: str, args: dict, facts: dict) -> tuple[dict, bool]:
        """Run a tool for this driver; may update `facts` in place. Returns (result, is_error)."""

    def log(self, actor: str, action: str, shipment_id: str | None, outcome: str, detail: dict) -> None: ...

    def note_shipment(self, shipment_id: str) -> None:
        """Remember which shipment this thread is about, once a tool succeeds for it."""


def trim(messages: list) -> list:
    """Keep recent history, cutting only at a plain driver message so tool calls stay paired."""
    if len(messages) <= HISTORY_LIMIT:
        return messages
    for i in range(len(messages) - HISTORY_LIMIT, len(messages)):
        m = messages[i]
        if m["role"] == "user" and any("text" in b for b in m["content"]):
            return messages[i:]
    return messages[-HISTORY_LIMIT:]


def run(model, backend: TurnBackend, *, system: str, messages: list, facts: dict, turn: int,
        driver_text: str) -> dict:
    """Run the model/tool loop for one driver message. `messages` already ends with that message."""
    tool_config = tools.bedrock_tool_config()
    tool_log: list[dict] = []
    events: list[dict] = []
    reply = ""
    for _ in range(MAX_TOOL_ROUNDS):
        resp = model.converse(system=system, messages=trim(messages), tool_config=tool_config)
        out = resp["output"]["message"]
        messages.append(out)
        uses = [b["toolUse"] for b in out["content"] if "toolUse" in b]
        if resp.get("stopReason") != "tool_use" or not uses:
            reply = "\n".join(b["text"] for b in out["content"] if "text" in b).strip()
            break
        results = []
        for u in uses:
            args = u.get("input") or {}
            try:
                gr.gate_tool(u["name"], args, facts, turn=turn, driver_text=driver_text)
                result, is_error = backend.call_tool(u["name"], args, facts)
            except gr.GateRefusal as g:
                result, is_error = {"ok": False, "code": g.code, "message": g.message}, True
                events.append({"stage": "tool", "code": g.code, "tool": u["name"]})
                backend.log("guardrail", f"gate:{u['name']}", args.get("shipment_id"), g.code, args)
            gr.record_tool_result(u["name"], args, result, not is_error, facts, turn=turn)
            sid = args.get("shipment_id")
            if sid and not is_error:
                backend.note_shipment(sid)
            tool_log.append({"tool": u["name"], "input": args, "ok": not is_error, "result": result})
            results.append({"toolResult": {"toolUseId": u["toolUseId"],
                                           "content": [{"json": json.loads(json.dumps(result, default=str))}],
                                           "status": "error" if is_error else "success"}})
        messages.append({"role": "user", "content": results})
    else:
        reply = ""
        events.append({"stage": "output", "code": "TOOL_LOOP_LIMIT"})

    reply, out_events = validate_reply(backend, model, system, tool_config, messages, reply, facts, tool_log)
    events += out_events
    if messages and messages[-1]["role"] == "assistant":
        messages[-1] = {"role": "assistant", "content": [{"text": reply}]}
    else:
        messages.append({"role": "assistant", "content": [{"text": reply}]})
    return {"reply": reply, "messages": messages, "facts": facts, "tool_calls": tool_log, "guardrails": events}


def validate_reply(backend: TurnBackend, model, system, tool_config, messages, reply, facts, tool_log):
    """Check the reply against tool results; one repair attempt, then a template reply."""
    events = []
    problems = gr.check_reply(reply, facts, tool_log) if reply else ["EMPTY_REPLY"]
    if not problems:
        return reply, events
    events.append({"stage": "output", "code": "REPLY_BLOCKED", "problems": problems})
    backend.log("guardrail", "check_reply", None, "BLOCKED", {"problems": problems, "reply": reply})
    attempt = list(messages)
    if attempt and attempt[-1]["role"] != "assistant":
        attempt.append({"role": "assistant", "content": [{"text": reply or "(no reply)"}]})
    attempt.append({"role": "user", "content": [{"text": gr.repair_prompt(problems)}]})
    try:
        resp = model.converse(system=system, messages=trim(attempt), tool_config=tool_config)
        fixed = "\n".join(b["text"] for b in resp["output"]["message"]["content"] if "text" in b).strip()
    except (IndexError, KeyError):
        fixed = ""
    if fixed and resp.get("stopReason") != "tool_use" and not gr.check_reply(fixed, facts, tool_log):
        events.append({"stage": "output", "code": "REPLY_REPAIRED"})
        backend.log("guardrail", "check_reply", None, "REPAIRED", {"reply": fixed})
        return fixed, events
    safe = gr.fallback_reply(tool_log)
    events.append({"stage": "output", "code": "FALLBACK_REPLY"})
    backend.log("guardrail", "check_reply", None, "FALLBACK", {"reply": safe})
    return safe, events
