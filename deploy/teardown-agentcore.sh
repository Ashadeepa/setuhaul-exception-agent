#!/usr/bin/env bash
# Remove the AgentCore runtime, its image repository and role, and switch ECS back to running the
# agent itself (if ECS is still deployed). `make teardown` removes the ECS side.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] && set -a && . ./.env && set +a
STATE=deploy/.agentcore-state
[ -f "$STATE" ] || { echo "No deploy/.agentcore-state: no AgentCore runtime deployed from this folder."; exit 0; }
get() { grep "^$1=" "$STATE" | cut -d= -f2-; }
export AWS_REGION=$(get REGION) AWS_DEFAULT_REGION=$(get REGION)

if [ -f deploy/.state ]; then
  echo "Switching ECS back to the in-process agent first..."
  AGENT_RUNTIME=local ./deploy/deploy.sh
fi
echo "Deleting runtime $(get RUNTIME_ID)..."
aws bedrock-agentcore-control delete-agent-runtime --agent-runtime-id "$(get RUNTIME_ID)" >/dev/null \
  || echo "  (runtime already gone)"
echo "Deleting image repository $(get REPO)..."
aws ecr delete-repository --repository-name "$(get REPO)" --force >/dev/null 2>&1 || echo "  (repository already gone)"
echo "Deleting role $(get ROLE)..."
aws iam delete-role-policy --role-name "$(get ROLE)" --policy-name runtime >/dev/null 2>&1 || true
aws iam delete-role --role-name "$(get ROLE)" >/dev/null 2>&1 || echo "  (role already gone)"
mv "$STATE" "$STATE.removed"
echo "Done."
