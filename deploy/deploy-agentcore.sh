#!/usr/bin/env bash
# Run the agent loop on AWS Bedrock AgentCore Runtime, with the API, database and ops panel on ECS.
#
#   make deploy             # 1. the ECS version first (this script needs its URL)
#   make deploy-agentcore   # 2. this script: build + push the ARM64 agent image, create/update the
#                           #    runtime, then redeploy ECS with AGENT_RUNTIME=agentcore
#
# Undo with `make teardown-agentcore` (ECS goes back to running the agent itself).
# Reads .env for OPENROUTER_API_KEY (or Bedrock settings) and AWS_REGION; writes AGENT_INTERNAL_TOKEN
# to .env if missing. Safe to re-run: the runtime is updated in place.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] && set -a && . ./.env && set +a

say() { printf '\n\033[1;33m==> %s\033[0m\n' "$*"; }
ok()  { printf '    \033[32m✓\033[0m %s\n' "$*"; }
die() { printf '\n\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }

RUNTIME_NAME=${AGENTCORE_RUNTIME_NAME:-setuhaul_agent}   # letters, digits and _ only
REPO_NAME=${AGENTCORE_REPO:-setuhaul-agentcore}
ROLE_NAME=${AGENTCORE_ROLE:-setuhaul-agentcore-runtime}
STATE=deploy/.agentcore-state

say "Checking tools and access"
[ -f deploy/.state ] || die "Deploy the ECS version first (make deploy): the agent needs the API's URL."
AWS_REGION=$(grep '^REGION=' deploy/.state | cut -d= -f2-)
API_URL=$(grep '^URL=' deploy/.state | cut -d= -f2-)
export AWS_REGION AWS_DEFAULT_REGION=$AWS_REGION
ACCOUNT=$(aws sts get-caller-identity --query Account --output text) || die "AWS credentials not working"
docker info >/dev/null 2>&1 || die "Docker is not running"
[ -n "${OPENROUTER_API_KEY:-}${BEDROCK_MODEL_ID:-}" ] || die "Set OPENROUTER_API_KEY (or BEDROCK_MODEL_ID) in .env"
aws bedrock-agentcore-control list-agent-runtimes --max-results 1 >/dev/null 2>&1 \
  || die "This account cannot use Bedrock AgentCore in $AWS_REGION (list-agent-runtimes failed)"
ok "Account $ACCOUNT, region $AWS_REGION, API at $API_URL"

if [ -z "${AGENT_INTERNAL_TOKEN:-}" ]; then
  AGENT_INTERNAL_TOKEN=$(LC_ALL=C tr -dc 'a-zA-Z0-9' </dev/urandom | head -c 40 || true)
  printf '\nAGENT_INTERNAL_TOKEN=%s\n' "$AGENT_INTERNAL_TOKEN" >> .env
  ok "Generated AGENT_INTERNAL_TOKEN and saved it to .env"
fi
export AGENT_INTERNAL_TOKEN

say "Building and pushing the ARM64 agent image to ECR"
REGISTRY="$ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com"
TAG=$(git rev-parse --short HEAD 2>/dev/null || date +%s)
IMAGE="$REGISTRY/$REPO_NAME:$TAG"
aws ecr describe-repositories --repository-names "$REPO_NAME" >/dev/null 2>&1 \
  || aws ecr create-repository --repository-name "$REPO_NAME" >/dev/null
aws ecr get-login-password | docker login --username AWS --password-stdin "$REGISTRY" >/dev/null
docker buildx build --platform linux/arm64 -f agentcore/Dockerfile -t "$IMAGE" --push . >/dev/null
ok "Pushed $IMAGE"

say "Runtime IAM role (skipped if it exists)"
TRUST=$(cat <<JSON
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"bedrock-agentcore.amazonaws.com"},
 "Action":"sts:AssumeRole","Condition":{"StringEquals":{"aws:SourceAccount":"$ACCOUNT"},
 "ArnLike":{"aws:SourceArn":"arn:aws:bedrock-agentcore:$AWS_REGION:$ACCOUNT:*"}}}]}
JSON
)
PERMS=$(cat <<JSON
{"Version":"2012-10-17","Statement":[
 {"Effect":"Allow","Action":["ecr:BatchGetImage","ecr:GetDownloadUrlForLayer"],
  "Resource":"arn:aws:ecr:$AWS_REGION:$ACCOUNT:repository/$REPO_NAME"},
 {"Effect":"Allow","Action":"ecr:GetAuthorizationToken","Resource":"*"},
 {"Effect":"Allow","Action":["logs:CreateLogGroup","logs:CreateLogStream","logs:PutLogEvents",
  "logs:DescribeLogStreams","logs:DescribeLogGroups"],"Resource":"*"},
 {"Effect":"Allow","Action":["bedrock:InvokeModel","bedrock:InvokeModelWithResponseStream"],"Resource":"*"}]}
JSON
)
NEW_ROLE=0
aws iam get-role --role-name "$ROLE_NAME" >/dev/null 2>&1 \
  || { aws iam create-role --role-name "$ROLE_NAME" --assume-role-policy-document "$TRUST" >/dev/null; NEW_ROLE=1; }
aws iam put-role-policy --role-name "$ROLE_NAME" --policy-name runtime --policy-document "$PERMS"
ROLE_ARN=$(aws iam get-role --role-name "$ROLE_NAME" --query Role.Arn --output text)
[ "$NEW_ROLE" = 1 ] && { echo "    New role: waiting 20 s for IAM to spread"; sleep 20; }
ok "$ROLE_ARN"

say "Creating or updating the AgentCore runtime $RUNTIME_NAME"
ENV_JSON=$(python3 - <<PY
import json, os
env = {"SETUHAUL_API_URL": "$API_URL", "AGENT_INTERNAL_TOKEN": os.environ["AGENT_INTERNAL_TOKEN"]}
for k in ("OPENROUTER_API_KEY", "OPENROUTER_MODEL", "BEDROCK_MODEL_ID", "AWS_REGION"):
    if os.environ.get(k):
        env[k] = os.environ[k]
print(json.dumps(env))
PY
)
ARTIFACT="{\"containerConfiguration\":{\"containerUri\":\"$IMAGE\"}}"
NETWORK='{"networkMode":"PUBLIC"}'
RUNTIME_ID=$(aws bedrock-agentcore-control list-agent-runtimes --query \
  "agentRuntimes[?agentRuntimeName=='$RUNTIME_NAME'].agentRuntimeId | [0]" --output text)
if [ -n "$RUNTIME_ID" ] && [ "$RUNTIME_ID" != "None" ]; then
  aws bedrock-agentcore-control update-agent-runtime --agent-runtime-id "$RUNTIME_ID" \
    --agent-runtime-artifact "$ARTIFACT" --role-arn "$ROLE_ARN" --network-configuration "$NETWORK" \
    --environment-variables "$ENV_JSON" >/dev/null
else
  OUT=$(aws bedrock-agentcore-control create-agent-runtime --agent-runtime-name "$RUNTIME_NAME" \
    --agent-runtime-artifact "$ARTIFACT" --role-arn "$ROLE_ARN" --network-configuration "$NETWORK" \
    --environment-variables "$ENV_JSON" --output json 2>&1) \
    || die "create-agent-runtime failed: $OUT
    (A ServiceQuotaExceededException with one or no runtimes means AgentCore is restricted on this
    account; Service Quotas cannot raise it. Ask the account admin or open an AWS Support case.)"
  RUNTIME_ID=$(echo "$OUT" | python3 -c 'import sys,json; print(json.load(sys.stdin)["agentRuntimeId"])')
fi
for _ in $(seq 1 60); do
  STATUS=$(aws bedrock-agentcore-control get-agent-runtime --agent-runtime-id "$RUNTIME_ID" --query status --output text)
  case "$STATUS" in READY) break ;; *FAILED) die "Runtime $RUNTIME_ID is $STATUS" ;; esac
  sleep 5
done
[ "$STATUS" = READY ] || die "Runtime $RUNTIME_ID not READY after 5 minutes (status $STATUS)"
RUNTIME_ARN=$(aws bedrock-agentcore-control get-agent-runtime --agent-runtime-id "$RUNTIME_ID" \
  --query agentRuntimeArn --output text)
printf 'RUNTIME_ID=%s\nRUNTIME_ARN=%s\nREPO=%s\nROLE=%s\nREGION=%s\n' \
  "$RUNTIME_ID" "$RUNTIME_ARN" "$REPO_NAME" "$ROLE_NAME" "$AWS_REGION" > "$STATE"
ok "$RUNTIME_ARN is READY"

say "Pointing the ECS service at the runtime"
AGENT_RUNTIME=agentcore AGENTCORE_RUNTIME_ARN="$RUNTIME_ARN" AGENT_INTERNAL_TOKEN="$AGENT_INTERNAL_TOKEN" \
  ./deploy/deploy.sh
printf '\n\033[1;32mDone.\033[0m Chat turns now run in AgentCore; bookings stay in the ECS database.\n'
