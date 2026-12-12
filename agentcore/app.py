"""SetuHaul agent loop as an AWS Bedrock AgentCore Runtime container.

AgentCore's HTTP contract: GET /ping for health, POST /invocations for work, port 8080, one
micro-VM per session (we use one session per chat thread).

Each invocation is one driver turn sent by the API: the system prompt, conversation, memory facts
and the driver's text. This process runs the model and the guardrails (setuhaul/turn.py); every
tool call, decision-log entry and thread update goes back to the API over RemoteBackend, so the
database, and every capacity decision, stays in one place.

Environment (set on the runtime): OPENROUTER_API_KEY (or Bedrock model settings), SETUHAUL_API_URL,
AGENT_INTERNAL_TOKEN.
"""
from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel

from setuhaul import llm, remote, turn
from setuhaul.config import load_env

load_env()

app = FastAPI(title="SetuHaul agent (AgentCore)")


class Turn(BaseModel):
    thread_id: str
    driver_id: str
    system: str
    messages: list
    facts: dict
    turn: int
    driver_text: str


@app.get("/ping")
def ping():
    return {"status": "Healthy"}


@app.post("/invocations")
def invocations(body: Turn):
    try:
        backend = remote.RemoteBackend.from_env(body.thread_id, body.driver_id)
        return turn.run(llm.get_model(), backend, system=body.system, messages=body.messages,
                        facts=body.facts, turn=body.turn, driver_text=body.driver_text)
    except (llm.ModelUnavailable, remote.RemoteError) as e:
        return {"error": str(e)}

