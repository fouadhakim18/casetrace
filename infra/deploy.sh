#!/usr/bin/env bash
# Builds the image, pushes it to ECR and deploys the CasetraceApp stack. Re-run to update.
# Usage: bash infra/deploy.sh   (needs: aws CLI logged in, Docker running, Node.js, Python)
source "$(dirname "$0")/common.sh"
REGISTRY="$CDK_DEFAULT_ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com"
# docker.exe on Windows needs native paths (MSYS_NO_PATHCONV disables Git Bash's conversion).
native() { if command -v cygpath >/dev/null; then cygpath -m "$1"; else echo "$1"; fi; }

echo "==> Account $CDK_DEFAULT_ACCOUNT, Region $AWS_REGION"

# 1. Long-lived, near-free resources kept across destroy/deploy (created once, outside the stack).
if ! aws ecr describe-repositories --repository-names "$REPOSITORY" >/dev/null 2>&1; then
  echo "==> Creating ECR repository $REPOSITORY"
  aws ecr create-repository --repository-name "$REPOSITORY" \
    --image-scanning-configuration scanOnPush=true --encryption-configuration encryptionType=AES256 >/dev/null
fi
# Keep only the 3 most recent images so storage stays at a few cents.
aws ecr put-lifecycle-policy --repository-name "$REPOSITORY" --lifecycle-policy-text \
  '{"rules":[{"rulePriority":1,"description":"keep last 3 images","selection":{"tagStatus":"any","countType":"imageCountMoreThan","countNumber":3},"action":{"type":"expire"}}]}' >/dev/null

if ! SECRET_ARN=$(aws secretsmanager describe-secret --secret-id "$SECRET_NAME" --query ARN --output text 2>/dev/null); then
  KEY=$(grep -E '^CASETRACE_API_KEY=' "$ROOT_DIR/.env" 2>/dev/null | head -1 | cut -d= -f2- | tr -d '\r"' || true)
  if [ -z "$KEY" ]; then echo "Secret $SECRET_NAME missing and no CASETRACE_API_KEY in .env." >&2; exit 1; fi
  echo "==> Creating secret $SECRET_NAME from .env"
  SECRET_ARN=$(aws secretsmanager create-secret --name "$SECRET_NAME" --description "Groq API key for CaseTrace" \
    --secret-string "$KEY" --query ARN --output text)
  unset KEY
fi

# 2. Image. Registry auth goes to a throwaway Docker config: the Windows credential helper
#    rejects ECR tokens ("The stub received bad data").
TAG="$(git -C "$(native "$ROOT_DIR")" rev-parse --short HEAD 2>/dev/null || echo local)-$(date +%Y%m%d%H%M%S)"
echo "==> Building $REPOSITORY:$TAG"
docker build --platform linux/amd64 -t "$REGISTRY/$REPOSITORY:$TAG" "$(native "$ROOT_DIR")"
DOCKER_TMP="$(mktemp -d)"
trap 'rm -rf "$DOCKER_TMP"' EXIT
AUTH=$(printf 'AWS:%s' "$(aws ecr get-login-password)" | base64 | tr -d '\n')
printf '{"auths":{"%s":{"auth":"%s"}}}' "$REGISTRY" "$AUTH" > "$DOCKER_TMP/config.json"
unset AUTH
DOCKER_CONFIG="$(native "$DOCKER_TMP")" docker push "$REGISTRY/$REPOSITORY:$TAG"

# 3. Stack.
if ! aws cloudformation describe-stacks --stack-name CDKToolkit >/dev/null 2>&1; then
  echo "==> Bootstrapping CDK in $AWS_REGION"
  cdk bootstrap "aws://$CDK_DEFAULT_ACCOUNT/$AWS_REGION" -c "imageTag=$TAG" -c "secretArn=$SECRET_ARN"
fi
echo "==> Deploying $STACK"
cdk deploy "$STACK" --require-approval never -c "imageTag=$TAG" -c "secretArn=$SECRET_ARN"

# 4. Smoke test.
ENDPOINT=$(aws cloudformation describe-stacks --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='Endpoint'].OutputValue" --output text)
URL="https://${ENDPOINT#https://}"
echo "==> Waiting for $URL/api/config"
for _ in $(seq 1 40); do
  if [ "$(curl -s -m 10 -o /dev/null -w '%{http_code}' "$URL/api/config")" = 200 ]; then
    echo "==> OK: $URL"
    exit 0
  fi
  sleep 15
done
echo "Service did not answer 200 within 10 minutes. Logs: aws logs tail /ecs/casetrace --since 15m" >&2
exit 1
