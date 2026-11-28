#!/usr/bin/env bash
# Remove the demo: the Express Mode service (and its load balancer), the image repository and the secrets.
# IAM roles are kept: they cost nothing and other services may use ecsTaskExecutionRole.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] && set -a && . ./.env && set +a
APP=${APP:-setuhaul-demo}
STATE=deploy/.state
[ -f "$STATE" ] || { echo "No deploy/.state: nothing deployed from this folder."; exit 0; }
SERVICE_ARN=$(grep '^SERVICE_ARN=' "$STATE" | cut -d= -f2-)
AWS_REGION=$(grep '^REGION=' "$STATE" | cut -d= -f2-)
export AWS_REGION AWS_DEFAULT_REGION=$AWS_REGION

echo "Deleting service $SERVICE_ARN (load balancer included)..."
aws ecs delete-express-gateway-service --service-arn "$SERVICE_ARN" >/dev/null || echo "  (service already gone)"
echo "Deleting image repository $APP..."
aws ecr delete-repository --repository-name "$APP" --force >/dev/null 2>&1 || echo "  (repository already gone)"
for s in demo-password upstash-url upstash-token; do
  aws secretsmanager delete-secret --secret-id "$APP/$s" --force-delete-without-recovery >/dev/null 2>&1 || true
done
echo "Secrets deleted."
mv "$STATE" "$STATE.removed"
echo "Done. The service may take a few minutes to disappear from the ECS console."
