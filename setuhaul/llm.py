"""Language model access through AWS Bedrock's Converse API (tool use).

Configuration (environment):
  BEDROCK_MODEL_ID   required: a Claude model or inference-profile ID enabled in your account,
                     copied from the Bedrock console (Model catalog / Cross-region inference)
  AWS_REGION         region where that model is enabled, e.g. us-east-1 or ap-south-1
  AWS credentials    the usual boto3 chain: AWS_PROFILE, env keys, or SSO

ScriptedModel stands in for Bedrock in tests: it replays a fixed list of responses.
"""
from __future__ import annotations

import json
import os
from typing import Protocol


class ModelUnavailable(Exception):
    pass


class Model(Protocol):
    def converse(self, *, system: str, messages: list, tool_config: dict) -> dict: ...


class BedrockModel:
    def __init__(self, model_id: str | None = None, region: str | None = None):
        self.model_id = model_id or os.environ.get("BEDROCK_MODEL_ID")
        self.region = region or os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION")
        if not self.model_id:
            raise ModelUnavailable("BEDROCK_MODEL_ID is not set. See README: Configure Bedrock.")
        import boto3
        self._client = boto3.client("bedrock-runtime", region_name=self.region)

    def converse(self, *, system: str, messages: list, tool_config: dict | None) -> dict:
        kwargs = {"modelId": self.model_id, "system": [{"text": system}], "messages": messages,
                  "inferenceConfig": {"maxTokens": 1024, "temperature": 0.2}}
        if tool_config:
            kwargs["toolConfig"] = tool_config
        try:
            return self._client.converse(**kwargs)
        except Exception as e:  # botocore errors: credentials, access denied, throttling
            raise ModelUnavailable(f"Bedrock call failed: {e}") from e


class OpenRouterModel:
    """Calls Claude via OpenRouter's OpenAI-compatible API, translating to/from Bedrock's Converse shapes."""

    def __init__(self, api_key: str | None = None, model: str | None = None):
        self.api_key = api_key or os.environ.get("OPENROUTER_API_KEY")
        self.model_id = model or os.environ.get("OPENROUTER_MODEL", "anthropic/claude-haiku-4.5")
        if not self.api_key:
            raise ModelUnavailable("OPENROUTER_API_KEY is not set.")

    @staticmethod
    def _to_openai_messages(system: str, messages: list) -> list:
        out = [{"role": "system", "content": system}]
        for m in messages:
            role, blocks = m["role"], m["content"]
            tool_calls = [b["toolUse"] for b in blocks if "toolUse" in b]
            texts = [b["text"] for b in blocks if "text" in b]
            tool_results = [b["toolResult"] for b in blocks if "toolResult" in b]
            if tool_calls:
                out.append({"role": "assistant", "content": "\n".join(texts) or None,
                            "tool_calls": [{"id": tc["toolUseId"], "type": "function",
                                            "function": {"name": tc["name"], "arguments": json.dumps(tc.get("input") or {})}}
                                           for tc in tool_calls]})
            elif tool_results:
                for tr in tool_results:
                    content = tr.get("content") or [{}]
                    out.append({"role": "tool", "tool_call_id": tr["toolUseId"],
                                "content": json.dumps(content[0].get("json", content[0]))})
            else:
                out.append({"role": role, "content": "\n".join(texts)})
        return out

    @staticmethod
    def _to_openai_tools(tool_config: dict | None) -> list | None:
        if not tool_config:
            return None
        return [{"type": "function",
                 "function": {"name": t["toolSpec"]["name"], "description": t["toolSpec"]["description"],
                              "parameters": t["toolSpec"]["inputSchema"]["json"]}}
                for t in tool_config["tools"]]

    def converse(self, *, system: str, messages: list, tool_config: dict | None) -> dict:
        import ssl
        import urllib.request
        import certifi
        body = {"model": self.model_id, "messages": self._to_openai_messages(system, messages), "max_tokens": 1024,
                 "temperature": 0.2}
        tools = self._to_openai_tools(tool_config)
        if tools:
            body["tools"] = tools
        req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions",
                                      data=json.dumps(body).encode(),
                                      headers={"Authorization": f"Bearer {self.api_key}",
                                               "Content-Type": "application/json"})
        try:
            ctx = ssl.create_default_context(cafile=certifi.where())
            with urllib.request.urlopen(req, timeout=60, context=ctx) as resp:
                data = json.load(resp)
        except Exception as e:
            raise ModelUnavailable(f"OpenRouter call failed: {e}") from e
        choice = data["choices"][0]
        msg = choice["message"]
        tool_calls = msg.get("tool_calls") or []
        content = []
        if msg.get("content"):
            content.append({"text": msg["content"]})
        for tc in tool_calls:
            content.append({"toolUse": {"toolUseId": tc["id"], "name": tc["function"]["name"],
                                        "input": json.loads(tc["function"]["arguments"] or "{}")}})
        stop_reason = "tool_use" if tool_calls else "end_turn"
        usage = data.get("usage") or {}
        return {"output": {"message": {"role": "assistant", "content": content}}, "stopReason": stop_reason,
                "usage": {"inputTokens": usage.get("prompt_tokens", 0), "outputTokens": usage.get("completion_tokens", 0)}}


class ScriptedModel:
    """Replays responses. Each step is either ('text', str) or ('tool', name, input_dict)."""

    def __init__(self, steps: list[tuple]):
        self.steps = list(steps)
        self.calls: list[list] = []

    def converse(self, *, system: str, messages: list, tool_config: dict) -> dict:
        import copy
        self.calls.append(copy.deepcopy(messages))
        kind, *rest = self.steps.pop(0)
        if kind == "tool":
            name, args = rest
            block = {"toolUse": {"toolUseId": f"tu{len(self.calls)}", "name": name, "input": args}}
            return {"output": {"message": {"role": "assistant", "content": [block]}}, "stopReason": "tool_use"}
        return {"output": {"message": {"role": "assistant", "content": [{"text": rest[0]}]}},
                "stopReason": "end_turn"}


_model: Model | None = None


def get_model() -> Model:
    global _model
    if _model is None:
        _model = OpenRouterModel() if os.environ.get("OPENROUTER_API_KEY") else BedrockModel()
    return _model


def set_model(model: Model | None) -> None:
    global _model
    _model = model


class CountingModel:
    """Wraps a model and adds up calls, tokens and latency, for evals."""

    def __init__(self, inner: Model):
        self.inner = inner
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.seconds = 0.0

    def converse(self, **kw) -> dict:
        import time
        t = time.time()
        resp = self.inner.converse(**kw)
        self.seconds += time.time() - t
        self.calls += 1
        usage = resp.get("usage") or {}
        self.input_tokens += usage.get("inputTokens", 0)
        self.output_tokens += usage.get("outputTokens", 0)
        return resp
