#!/usr/bin/env bash
# Run the AgentCore split on this machine: the agent loop in its ARM64 AgentCore container on :8081,
# the API + ops panel on http://localhost:${PORT:-8000} sending each chat turn to it. Ctrl+C stops both.
# Same HTTP contract as AWS Bedrock AgentCore Runtime (GET /ping, POST /invocations, session header).
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] && set -a && . ./.env && set +a
[ -n "${OPENROUTER_API_KEY:-}" ] || { echo "Set OPENROUTER_API_KEY in .env: the agent container calls the model."; exit 1; }
TOKEN=$(LC_ALL=C tr -dc 'a-zA-Z0-9' </dev/urandom | head -c 32 || true)
NAME=setuhaul-agentcore-local
PORT=${PORT:-8000}

echo "Building the agent image (linux/arm64)..."
docker buildx build --platform linux/arm64 -f agentcore/Dockerfile -t "$NAME" --load . >/dev/null
docker rm -f "$NAME" >/dev/null 2>&1 || true
docker run -d --name "$NAME" -p 8081:8080 -e OPENROUTER_API_KEY -e OPENROUTER_MODEL \
  -e SETUHAUL_API_URL=http://host.docker.internal:$PORT -e AGENT_INTERNAL_TOKEN="$TOKEN" "$NAME" >/dev/null
trap 'docker rm -f "$NAME" >/dev/null 2>&1 || true' EXIT
for _ in $(seq 1 30); do curl -sf localhost:8081/ping >/dev/null && break; sleep 1; done
echo "Agent container healthy on :8081. Starting the API on http://localhost:$PORT (agent runs in the container)."
# The API process gets no model key, so every reply provably comes from the container.
OPENROUTER_API_KEY= DEMO_PASSWORD= AGENT_RUNTIME=agentcore AGENTCORE_URL=http://localhost:8081 \
  AGENT_INTERNAL_TOKEN="$TOKEN" .venv/bin/uvicorn setuhaul.api:app --host 0.0.0.0 --port "$PORT"
