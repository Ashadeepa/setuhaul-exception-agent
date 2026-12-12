"""The AgentCore split: the agent loop runs in AWS Bedrock AgentCore Runtime, state stays in the API.

    API (ECS)  --- one turn: system, messages, facts --->  AgentCore Runtime  (agentcore/app.py)
       ^                                                         |
       +---- POST /internal/agent/tool | log | note  <-----------+  RemoteBackend, bearer token

Selected by AGENT_RUNTIME=agentcore (default "local": everything in the API process, as before).

API side (AgentCoreClient):
  AGENTCORE_RUNTIME_ARN   invoke the deployed runtime with boto3 (bedrock-agentcore InvokeAgentRuntime)
  AGENTCORE_URL           or call an AgentCore-compatible container directly, e.g. http://localhost:8081
                          for local runs (same /invocations contract and session header)
AgentCore side (RemoteBackend):
  SETUHAUL_API_URL        where the API's internal endpoints are; read from the runtime's own
                          environment, never from the request, so a forged payload cannot redirect calls
Both sides:
  AGENT_INTERNAL_TOKEN    shared bearer token for /internal/agent/*; those endpoints are off without it
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Callable

from . import llm

SESSION_HEADER = "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id"
TIMEOUT = float(os.environ.get("AGENTCORE_TIMEOUT_SECONDS", "90"))

# post(url, body, headers) -> parsed JSON. Looked up at call time, so tests can replace http_post.
Post = Callable[[str, dict, dict], dict]


class RemoteError(Exception):
    pass


def agent_runtime() -> str:
    return os.environ.get("AGENT_RUNTIME", "local").strip().lower() or "local"


def http_post(url: str, body: dict, headers: dict) -> dict:
    data = json.dumps(body, default=str).encode()
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        raise RemoteError(f"{url} -> HTTP {e.code}: {e.read().decode(errors='replace')[:300]}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise RemoteError(f"{url} unreachable: {e}") from e


def session_id(thread_id: str) -> str:
    """AgentCore session ids must be at least 33 characters; one session per chat thread."""
    sid = f"setuhaul-thread-{thread_id}"
    return sid + "-" + "0" * max(0, 33 - len(sid) - 1) if len(sid) < 33 else sid


# ------------------------------------------------------------------ AgentCore side

class RemoteBackend:
    """Turn backend used inside AgentCore: every state change is an authenticated call to the API."""

    def __init__(self, base_url: str, token: str, thread_id: str, driver_id: str, post: Post | None = None):
        self.base, self.token, self.thread_id, self.driver_id, self.post = (
            base_url.rstrip("/"), token, thread_id, driver_id, post)

    @classmethod
    def from_env(cls, thread_id: str, driver_id: str, post: Post | None = None) -> "RemoteBackend":
        base, token = os.environ.get("SETUHAUL_API_URL"), os.environ.get("AGENT_INTERNAL_TOKEN")
        if not base or not token:
            raise RemoteError("SETUHAUL_API_URL and AGENT_INTERNAL_TOKEN must be set in the runtime")
        return cls(base, token, thread_id, driver_id, post)

    def _call(self, path: str, body: dict) -> dict:
        return (self.post or http_post)(f"{self.base}/internal/agent/{path}",
                         {"thread_id": self.thread_id, "driver_id": self.driver_id, **body},
                         {"Authorization": f"Bearer {self.token}"})

    def call_tool(self, name: str, args: dict, facts: dict) -> tuple[dict, bool]:
        r = self._call("tool", {"name": name, "args": args, "facts": facts})
        facts.clear()
        facts.update(r["facts"])  # tools may record constraints or the options they showed
        return r["result"], bool(r["is_error"])

    def log(self, actor, action, shipment_id, outcome, detail) -> None:
        self._call("log", {"actor": actor, "action": action, "shipment_id": shipment_id, "outcome": outcome,
                           "detail": detail})

    def note_shipment(self, shipment_id: str) -> None:
        self._call("note", {"shipment_id": shipment_id})


# ------------------------------------------------------------------ API side

class AgentCoreClient:
    """Sends one turn to the agent runtime and returns its result (same shape as turn.run)."""

    def __init__(self, *, runtime_arn: str | None = None, url: str | None = None, post: Post | None = None):
        if not runtime_arn and not url:
            raise RemoteError("AGENT_RUNTIME=agentcore needs AGENTCORE_RUNTIME_ARN or AGENTCORE_URL")
        self.runtime_arn, self.url, self.post = runtime_arn, (url or "").rstrip("/"), post

    @classmethod
    def from_env(cls) -> "AgentCoreClient":
        return cls(runtime_arn=os.environ.get("AGENTCORE_RUNTIME_ARN"), url=os.environ.get("AGENTCORE_URL"))

    def run_turn(self, *, thread_id: str, driver_id: str, system: str, messages: list, facts: dict, turn: int,
                 driver_text: str) -> dict:
        payload = {"thread_id": thread_id, "driver_id": driver_id, "system": system, "messages": messages,
                   "facts": facts, "turn": turn, "driver_text": driver_text}
        sid = session_id(thread_id)
        try:
            out = self._invoke_aws(sid, payload) if self.runtime_arn else (self.post or http_post)(
                f"{self.url}/invocations", payload, {SESSION_HEADER: sid})
        except RemoteError as e:
            raise llm.ModelUnavailable(f"Agent runtime unavailable: {e}") from e
        if "error" in out:
            raise llm.ModelUnavailable(f"Agent runtime error: {out['error']}")
        return out

    def _invoke_aws(self, sid: str, payload: dict) -> dict:
        import boto3
        from botocore.exceptions import BotoCoreError, ClientError
        region = self.runtime_arn.split(":")[3]
        client = boto3.client("bedrock-agentcore", region_name=region)
        try:
            resp = client.invoke_agent_runtime(agentRuntimeArn=self.runtime_arn, runtimeSessionId=sid,
                                               contentType="application/json", accept="application/json",
                                               payload=json.dumps(payload, default=str).encode())
            return json.loads(resp["response"].read())
        except (BotoCoreError, ClientError, KeyError, ValueError) as e:
            raise RemoteError(str(e)) from e
