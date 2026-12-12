# Deploy to AWS: ECS Express Mode

This gives you a private, password-protected HTTPS link like `https://<name>.ecs.<region>.on.aws/` that you
can share with reviewers. Bedrock is called through an IAM role, so no AWS keys go into the app.

**Quickest path:** `make deploy` runs every step below for you: it checks Docker, your AWS login and
Bedrock access, builds and pushes the image, creates the secrets, roles and service, waits until the app
is healthy and prints the URL and password. Re-running it updates the service. `make teardown` removes it.
The manual steps below are the same thing, spelled out.

Run everything from the repository root on your Mac. Total time: about 20 minutes, most of it waiting.

> **Optional: agent loop on AWS Bedrock AgentCore.** After `make deploy`, `make deploy-agentcore`
> (`deploy/deploy-agentcore.sh`) pushes the ARM64 agent image to ECR, creates the runtime and its role,
> and redeploys ECS with `AGENT_RUNTIME=agentcore`; `make teardown-agentcore` reverses it. The database
> stays in the ECS container either way. See "Two deployments" in the README. Not yet run against AWS:
> AgentCore Runtime is restricted on this project's account.

> **Run one copy only.** The prototype keeps bookings in SQLite inside the container. Two copies would
> each have their own database and disagree. The scaling target below fixes the task count at 1.
> Each restart or redeploy resets the data to the 4 August snapshot, which is what a demo wants.

## 0. Before you start

- AWS CLI v2, recent enough to have `aws ecs create-express-gateway-service` (`aws --version`; upgrade with
  `brew upgrade awscli` if the command is missing).
- Docker Desktop running.
- In the Bedrock console for your region, a Claude model enabled for your account. Copy its model ID or
  inference profile ID.

```bash
export AWS_REGION=ap-south-1                 # a region where your Claude model is enabled
export ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
export BEDROCK_MODEL_ID='<your model or inference profile ID>'
export APP=setuhaul-demo
export REPO=$ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com/$APP
export TAG=$(git rev-parse --short HEAD)
```

## 1. Build and push the image

The service runs on ARM64 (Graviton), which matches Apple Silicon, so the build is native.

```bash
aws ecr create-repository --repository-name $APP --region $AWS_REGION
aws ecr get-login-password --region $AWS_REGION | docker login --username AWS --password-stdin $ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com
docker build --platform linux/arm64 -t $REPO:$TAG .
docker push $REPO:$TAG
```

## 2. Store the demo password (and Upstash keys, if you use them)

```bash
export PASSWORD_ARN=$(aws secretsmanager create-secret --name $APP/demo-password \
  --secret-string '<choose a password>' --query ARN --output text)

# Optional: conversation memory in Upstash instead of SQLite
export UPSTASH_URL_ARN=$(aws secretsmanager create-secret --name $APP/upstash-url \
  --secret-string '<UPSTASH_REDIS_REST_URL>' --query ARN --output text)
export UPSTASH_TOKEN_ARN=$(aws secretsmanager create-secret --name $APP/upstash-token \
  --secret-string '<UPSTASH_REDIS_REST_TOKEN>' --query ARN --output text)
```

## 3. Create the three IAM roles

| Role | Used by | Allows |
| --- | --- | --- |
| `ecsTaskExecutionRole` | ECS, to start the container | Pull the image, write logs, read the secrets |
| `ecsInfrastructureRoleForExpressServices` | Express Mode | Create the load balancer, scaling and networking |
| `setuhaulTaskRole` | The app's own code | Call Bedrock, nothing else |

```bash
cat > /tmp/ecs-tasks-trust.json <<'JSON'
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ecs-tasks.amazonaws.com"},"Action":"sts:AssumeRole"}]}
JSON
cat > /tmp/ecs-trust.json <<'JSON'
{"Version":"2012-10-17","Statement":[{"Sid":"AllowAccessInfrastructureForECSExpressServices","Effect":"Allow","Principal":{"Service":"ecs.amazonaws.com"},"Action":"sts:AssumeRole"}]}
JSON

# Execution role (skip create-role if you already have ecsTaskExecutionRole)
aws iam create-role --role-name ecsTaskExecutionRole --assume-role-policy-document file:///tmp/ecs-tasks-trust.json
aws iam attach-role-policy --role-name ecsTaskExecutionRole \
  --policy-arn arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy
aws iam put-role-policy --role-name ecsTaskExecutionRole --policy-name read-setuhaul-secrets \
  --policy-document "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Action\":\"secretsmanager:GetSecretValue\",\"Resource\":\"arn:aws:secretsmanager:$AWS_REGION:$ACCOUNT:secret:$APP/*\"}]}"

# Infrastructure role for Express Mode
aws iam create-role --role-name ecsInfrastructureRoleForExpressServices --assume-role-policy-document file:///tmp/ecs-trust.json
aws iam attach-role-policy --role-name ecsInfrastructureRoleForExpressServices \
  --policy-arn arn:aws:iam::aws:policy/service-role/AmazonECSInfrastructureRoleforExpressGatewayServices

# Task role: Bedrock only
aws iam create-role --role-name setuhaulTaskRole --assume-role-policy-document file:///tmp/ecs-tasks-trust.json
aws iam put-role-policy --role-name setuhaulTaskRole --policy-name bedrock-invoke \
  --policy-document file://deploy/task-role-policy.json
```

`deploy/task-role-policy.json` allows `bedrock:InvokeModel` on any model so a first deploy works with
either a model ID or a cross-region inference profile. Once it runs, narrow `Resource` to your
model's ARNs.

IAM changes take a minute to spread. If step 4 fails with `Unable to assume the service linked role`,
wait a minute and run it again.

## 4. Create the service

Without Upstash, drop the two Upstash entries from `secrets`.

```bash
aws ecs create-express-gateway-service \
  --service-name $APP \
  --execution-role-arn arn:aws:iam::$ACCOUNT:role/ecsTaskExecutionRole \
  --infrastructure-role-arn arn:aws:iam::$ACCOUNT:role/ecsInfrastructureRoleForExpressServices \
  --task-role-arn arn:aws:iam::$ACCOUNT:role/setuhaulTaskRole \
  --primary-container "{
    \"image\": \"$REPO:$TAG\",
    \"containerPort\": 8080,
    \"environment\": [
      {\"name\": \"BEDROCK_MODEL_ID\", \"value\": \"$BEDROCK_MODEL_ID\"},
      {\"name\": \"AWS_REGION\", \"value\": \"$AWS_REGION\"},
      {\"name\": \"SETUHAUL_RESET_ON_START\", \"value\": \"1\"},
      {\"name\": \"CHAT_LIMIT_PER_IP\", \"value\": \"30\"},
      {\"name\": \"CHAT_LIMIT_PER_DAY\", \"value\": \"600\"}
    ],
    \"secrets\": [
      {\"name\": \"DEMO_PASSWORD\", \"valueFrom\": \"$PASSWORD_ARN\"},
      {\"name\": \"UPSTASH_REDIS_REST_URL\", \"valueFrom\": \"$UPSTASH_URL_ARN\"},
      {\"name\": \"UPSTASH_REDIS_REST_TOKEN\", \"valueFrom\": \"$UPSTASH_TOKEN_ARN\"}
    ]
  }" \
  --cpu-architecture ARM64 \
  --health-check-path /health \
  --scaling-target '{"minTaskCount":1,"maxTaskCount":1}' \
  --monitor-resources
```

When it finishes, open the URL it reports (`https://<name>.ecs.<region>.on.aws/`; also shown on the
service page in the ECS console). The browser asks for a password: any user name, and the password
from step 2.

Save the service ARN for later:

```bash
export SERVICE_ARN=<service ARN printed by the create command>
```

## 5. Deploy a new version

```bash
export TAG=$(git rev-parse --short HEAD)
docker build --platform linux/arm64 -t $REPO:$TAG . && docker push $REPO:$TAG
aws ecs update-express-gateway-service --service-arn $SERVICE_ARN \
  --primary-container "<the same JSON as in step 4, with the new image tag>" --monitor-resources
```

## 6. Check it

```bash
curl https://<your-url>/health                       # {"ok": true, ...} without a password
aws ecs describe-express-gateway-service --service-arn $SERVICE_ARN
```

Logs are in CloudWatch Logs; the ECS console's service page links to them.

## 7. Take it down after grading

The load balancer costs money even when nobody uses the demo.

```bash
aws ecs delete-express-gateway-service --service-arn $SERVICE_ARN --monitor-resources
aws ecr delete-repository --repository-name $APP --force
aws secretsmanager delete-secret --secret-id $APP/demo-password --force-delete-without-recovery
# and the Upstash secrets, if you created them
```

## What protects the demo

| Risk | Protection |
| --- | --- |
| Anyone with the link uses it | `DEMO_PASSWORD`: HTTP Basic auth on every page and API call except `/health` |
| A leaked link runs up the Bedrock bill | 30 chat messages per visitor per 10 minutes, 600 per day in total (`CHAT_LIMIT_*`) |
| A visitor presses "Reset data" mid-demo | Same password; share it only with reviewers |
| AWS keys leak | There are none: Bedrock is reached through the task role |
| Two copies disagree about bookings | Task count fixed at 1 |
