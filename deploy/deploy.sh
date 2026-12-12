#!/usr/bin/env bash
# One-command deploy to AWS ECS Express Mode. Run from the repo root on your Mac:  make deploy
#
# Reads .env for BEDROCK_MODEL_ID, AWS_REGION, DEMO_PASSWORD and (optional) Upstash keys.
# Safe to re-run: existing resources are reused and the service is updated to the new image.
# Writes deploy/.state (service ARN and URL; git-ignored). Tear down with: make teardown
set -euo pipefail
cd "$(dirname "$0")/.."

say()  { printf '\n\033[1;33m==> %s\033[0m\n' "$*"; }
ok()   { printf '    \033[32m✓\033[0m %s\n' "$*"; }
die()  { printf '\n\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------- settings
[ -f .env ] && set -a && . ./.env && set +a
APP=${APP:-setuhaul-demo}
AWS_REGION=${AWS_REGION:-$(aws configure get region 2>/dev/null || true)}
AWS_REGION=${AWS_REGION:-ap-south-1}
export AWS_REGION AWS_DEFAULT_REGION=$AWS_REGION
STATE=deploy/.state

say "Checking tools and access (region $AWS_REGION)"
command -v aws >/dev/null || die "AWS CLI not found. Install: brew install awscli"
command -v docker >/dev/null || die "Docker not found. Install Docker Desktop and start it."
docker info >/dev/null 2>&1 || die "Docker is not running. Start Docker Desktop and try again."
aws ecs create-express-gateway-service help >/dev/null 2>&1 \
  || die "Your AWS CLI is too old for ECS Express Mode. Run: brew upgrade awscli"
ACCOUNT=$(aws sts get-caller-identity --query Account --output text 2>/dev/null) \
  || die "AWS credentials not working. Run 'aws configure' or 'aws sso login' first."
ok "AWS account $ACCOUNT, Docker running, CLI supports Express Mode"

if [ -n "${OPENROUTER_API_KEY:-}" ]; then
  OPENROUTER_MODEL=${OPENROUTER_MODEL:-anthropic/claude-haiku-4.5}
  CODE=$(curl -s -o /tmp/setuhaul-openrouter.err -w '%{http_code}' https://openrouter.ai/api/v1/chat/completions \
    -H "Authorization: Bearer $OPENROUTER_API_KEY" -H "Content-Type: application/json" \
    -d "{\"model\":\"$OPENROUTER_MODEL\",\"messages\":[{\"role\":\"user\",\"content\":\"Reply with the word OK.\"}],\"max_tokens\":5}")
  [ "$CODE" = "200" ] || die "OpenRouter call failed for $OPENROUTER_MODEL: $(cat /tmp/setuhaul-openrouter.err)"
  ok "OpenRouter answers with $OPENROUTER_MODEL"
elif [ -z "${BEDROCK_MODEL_ID:-}" ]; then
  echo "    Neither OPENROUTER_API_KEY nor BEDROCK_MODEL_ID is set in .env. Claude models/profiles visible in $AWS_REGION:"
  aws bedrock list-inference-profiles --query "inferenceProfileSummaries[?contains(inferenceProfileId,'claude')].inferenceProfileId" \
    --output text 2>/dev/null | tr '\t' '\n' | sed 's/^/      /' || true
  aws bedrock list-foundation-models --by-provider anthropic --query "modelSummaries[].modelId" --output text 2>/dev/null \
    | tr '\t' '\n' | sed 's/^/      /' || true
  die "Put one of these in .env as BEDROCK_MODEL_ID=... (or set OPENROUTER_API_KEY) and run again."
else
  aws bedrock-runtime converse --model-id "$BEDROCK_MODEL_ID" \
    --messages '[{"role":"user","content":[{"text":"Reply with the word OK."}]}]' \
    --inference-config '{"maxTokens":5}' >/dev/null 2>/tmp/setuhaul-bedrock.err \
    || die "Bedrock call failed for $BEDROCK_MODEL_ID in $AWS_REGION: $(cat /tmp/setuhaul-bedrock.err). Enable the model in the Bedrock console or pick another ID."
  ok "Bedrock answers with $BEDROCK_MODEL_ID"
fi

if [ -z "${DEMO_PASSWORD:-}" ]; then
  DEMO_PASSWORD=$(LC_ALL=C tr -dc 'a-zA-Z0-9' </dev/urandom | head -c 14 || true)
  printf '\nDEMO_PASSWORD=%s\n' "$DEMO_PASSWORD" >> .env
  ok "Generated a demo password and saved it to .env"
fi

# ---------------------------------------------------------------- image
DOCKERHUB_USER=${DOCKERHUB_USER:?Set DOCKERHUB_USER in .env (your Docker Hub username)}
REPO="$DOCKERHUB_USER/$APP"
TAG=$(git rev-parse --short HEAD 2>/dev/null || date +%s)
say "Building and pushing image $APP:$TAG (amd64) to Docker Hub"
docker build --platform linux/amd64 -t "$REPO:$TAG" . >/dev/null
docker push "$REPO:$TAG" >/dev/null
ok "Pushed $REPO:$TAG"

# ---------------------------------------------------------------- secrets
# Secrets Manager is blocked by an org SCP on this account, so pass these as plain
# container env vars instead (fine for a graded demo; not a hardened production setup).
say "Passing secrets as container environment variables (Secrets Manager blocked by org policy)"
SECRET_ENV="{\"name\":\"DEMO_PASSWORD\",\"value\":\"$DEMO_PASSWORD\"}"
if [ -n "${OPENROUTER_API_KEY:-}" ]; then
  SECRET_ENV="$SECRET_ENV,{\"name\":\"OPENROUTER_API_KEY\",\"value\":\"$OPENROUTER_API_KEY\"}"
  ok "OpenRouter key set"
fi
if [ -n "${UPSTASH_REDIS_REST_URL:-}" ] && [ -n "${UPSTASH_REDIS_REST_TOKEN:-}" ]; then
  SECRET_ENV="$SECRET_ENV,{\"name\":\"UPSTASH_REDIS_REST_URL\",\"value\":\"$UPSTASH_REDIS_REST_URL\"},{\"name\":\"UPSTASH_REDIS_REST_TOKEN\",\"value\":\"$UPSTASH_REDIS_REST_TOKEN\"}"
  ok "Password and Upstash keys set"
else
  ok "Password set (memory will use SQLite: no Upstash keys in .env)"
fi
if [ -n "${RESEND_API_KEY:-}" ]; then
  SECRET_ENV="$SECRET_ENV,{\"name\":\"RESEND_API_KEY\",\"value\":\"$RESEND_API_KEY\"}"
  ok "Resend key set (ops emails on)"
else
  ok "No RESEND_API_KEY: ops emails are recorded but not sent"
fi

# ---------------------------------------------------------------- IAM
say "Creating IAM roles (skipped if they exist)"
TASKS_TRUST='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ecs-tasks.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
INFRA_TRUST='{"Version":"2012-10-17","Statement":[{"Sid":"AllowAccessInfrastructureForECSExpressServices","Effect":"Allow","Principal":{"Service":"ecs.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
ensure_role() {  # name trust
  aws iam get-role --role-name "$1" >/dev/null 2>&1 \
    || { aws iam create-role --role-name "$1" --assume-role-policy-document "$2" >/dev/null; NEW_ROLE=1; }
}
NEW_ROLE=0
ensure_role ecsTaskExecutionRole "$TASKS_TRUST"
aws iam attach-role-policy --role-name ecsTaskExecutionRole \
  --policy-arn arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy
ensure_role ecsInfrastructureRoleForExpressServices "$INFRA_TRUST"
aws iam attach-role-policy --role-name ecsInfrastructureRoleForExpressServices \
  --policy-arn arn:aws:iam::aws:policy/service-role/AmazonECSInfrastructureRoleforExpressGatewayServices
ensure_role "${APP}TaskRole" "$TASKS_TRUST"
aws iam put-role-policy --role-name "${APP}TaskRole" --policy-name bedrock-invoke \
  --policy-document file://deploy/task-role-policy.json
ok "Roles ready"
if [ "$NEW_ROLE" = 1 ]; then echo "    New roles: waiting 20 s for IAM to spread"; sleep 20; fi

# ---------------------------------------------------------------- service
ENV_VARS="{\"name\":\"AWS_REGION\",\"value\":\"$AWS_REGION\"},{\"name\":\"SETUHAUL_RESET_ON_START\",\"value\":\"1\"},"
ENV_VARS="$ENV_VARS{\"name\":\"CHAT_LIMIT_PER_IP\",\"value\":\"${CHAT_LIMIT_PER_IP:-30}\"},"
ENV_VARS="$ENV_VARS{\"name\":\"CHAT_LIMIT_PER_DAY\",\"value\":\"${CHAT_LIMIT_PER_DAY:-600}\"}"
[ -n "${BEDROCK_MODEL_ID:-}" ] && ENV_VARS="$ENV_VARS,{\"name\":\"BEDROCK_MODEL_ID\",\"value\":\"$BEDROCK_MODEL_ID\"}"
[ -n "${OPENROUTER_API_KEY:-}" ] && ENV_VARS="$ENV_VARS,{\"name\":\"OPENROUTER_MODEL\",\"value\":\"${OPENROUTER_MODEL:-anthropic/claude-haiku-4.5}\"}"
[ -n "${EMAIL_FROM:-}" ] && ENV_VARS="$ENV_VARS,{\"name\":\"EMAIL_FROM\",\"value\":\"$EMAIL_FROM\"}"
# Agent loop placement: "local" (default, in this container) or "agentcore" (deploy/deploy-agentcore.sh).
AGENT_RUNTIME=${AGENT_RUNTIME:-local}
if [ "$AGENT_RUNTIME" = agentcore ]; then
  [ -z "${AGENTCORE_RUNTIME_ARN:-}" ] && [ -f deploy/.agentcore-state ] \
    && AGENTCORE_RUNTIME_ARN=$(grep '^RUNTIME_ARN=' deploy/.agentcore-state | cut -d= -f2-)
  [ -n "${AGENTCORE_RUNTIME_ARN:-}" ] && [ -n "${AGENT_INTERNAL_TOKEN:-}" ] \
    || die "AGENT_RUNTIME=agentcore needs AGENTCORE_RUNTIME_ARN and AGENT_INTERNAL_TOKEN (run make deploy-agentcore)"
  ENV_VARS="$ENV_VARS,{\"name\":\"AGENT_RUNTIME\",\"value\":\"agentcore\"},{\"name\":\"AGENTCORE_RUNTIME_ARN\",\"value\":\"$AGENTCORE_RUNTIME_ARN\"}"
  SECRET_ENV="$SECRET_ENV,{\"name\":\"AGENT_INTERNAL_TOKEN\",\"value\":\"$AGENT_INTERNAL_TOKEN\"}"
  ok "Agent loop: AgentCore runtime $AGENTCORE_RUNTIME_ARN"
else
  ok "Agent loop: in this container"
fi
[ -n "${EMAIL_REDIRECT_TO:-}" ] && ENV_VARS="$ENV_VARS,{\"name\":\"EMAIL_REDIRECT_TO\",\"value\":\"$EMAIL_REDIRECT_TO\"}"
CONTAINER=$(cat <<JSON
{"image":"$REPO:$TAG","containerPort":8080,
 "environment":[$ENV_VARS,$SECRET_ENV]}
JSON
)
SERVICE_ARN=""
[ -f "$STATE" ] && SERVICE_ARN=$(grep '^SERVICE_ARN=' "$STATE" | cut -d= -f2- || true)

if [ -n "$SERVICE_ARN" ] && aws ecs describe-express-gateway-service --service-arn "$SERVICE_ARN" >/dev/null 2>&1; then
  say "Updating the existing service to $TAG"
  aws ecs update-express-gateway-service --service-arn "$SERVICE_ARN" --primary-container "$CONTAINER" \
    > deploy/.last-output.json
else
  say "Creating the Express Mode service (fixed at one task)"
  for attempt in 1 2 3 4 5; do
    if aws ecs create-express-gateway-service \
        --service-name "$APP" \
        --execution-role-arn "arn:aws:iam::$ACCOUNT:role/ecsTaskExecutionRole" \
        --infrastructure-role-arn "arn:aws:iam::$ACCOUNT:role/ecsInfrastructureRoleForExpressServices" \
        --task-role-arn "arn:aws:iam::$ACCOUNT:role/${APP}TaskRole" \
        --primary-container "$CONTAINER" \
        --health-check-path /health \
        --scaling-target '{"minTaskCount":1,"maxTaskCount":1}' \
        > deploy/.last-output.json 2>/tmp/setuhaul-create.err; then
      break
    fi
    if grep -q "Unable to assume" /tmp/setuhaul-create.err && [ "$attempt" -lt 5 ]; then
      echo "    IAM roles not visible yet; retrying in 30 s ($attempt/5)"; sleep 30
    else
      die "Create failed: $(cat /tmp/setuhaul-create.err)"
    fi
  done
  SERVICE_ARN=$(grep -oE 'arn:aws:ecs:[a-z0-9-]+:[0-9]+:service/[A-Za-z0-9/_-]+' deploy/.last-output.json | head -1)
  [ -n "$SERVICE_ARN" ] || die "Service created but its ARN was not found in deploy/.last-output.json. Send me that file."
fi

URL=""
for _ in $(seq 1 60); do
  aws ecs describe-express-gateway-service --service-arn "$SERVICE_ARN" > deploy/.describe.json 2>/dev/null || true
  URL=$(grep -oE 'https?://[A-Za-z0-9.-]+\.on\.aws/?' deploy/.describe.json deploy/.last-output.json 2>/dev/null | head -1 | sed 's/^[^:]*://' || true)
  [ -z "$URL" ] && URL=$(grep -oE '[A-Za-z0-9-]+\.ecs\.[a-z0-9-]+\.on\.aws' deploy/.describe.json 2>/dev/null | head -1 || true)
  [ -n "$URL" ] && break
  sleep 10
done
[ -n "$URL" ] || die "No URL yet. Check the service in the ECS console, then run 'make deploy' again."
case "$URL" in http*) ;; *) URL="https://$URL" ;; esac
URL=${URL%/}
printf 'SERVICE_ARN=%s\nURL=%s\nREGION=%s\n' "$SERVICE_ARN" "$URL" "$AWS_REGION" > "$STATE"
ok "Service: $SERVICE_ARN"

say "Waiting for the app to answer at $URL/health (can take 3-6 minutes the first time)"
for _ in $(seq 1 60); do
  if curl -fsS --max-time 5 "$URL/health" >/dev/null 2>&1; then
    ok "Healthy"
    printf '\n\033[1;32mLive demo:\033[0m %s\n' "$URL"
    printf 'Password:  %s  (any user name)\n' "$DEMO_PASSWORD"
    printf 'Tear down after grading: make teardown\n\n'
    exit 0
  fi
  sleep 10
done
die "Not healthy after 10 minutes. Logs: ECS console > $APP > Logs. Or send me deploy/.describe.json."
