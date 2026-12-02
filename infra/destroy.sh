#!/usr/bin/env bash
# Deletes everything that costs money: the CasetraceApp stack (Express service and its load
# balancer, cluster, roles, logs). Keeps the ECR repository and the Groq secret (a few cents
# a month) so the next deploy.sh is quick.
# Usage: bash infra/destroy.sh          stack only
#        bash infra/destroy.sh --all    also delete the ECR repository and the secret
source "$(dirname "$0")/common.sh"
ALL="${1:-}"

if aws cloudformation describe-stacks --stack-name "$STACK" >/dev/null 2>&1; then
  echo "==> Destroying $STACK"
  cdk destroy "$STACK" --force -c imageTag=unused \
    -c "secretArn=arn:aws:secretsmanager:$AWS_REGION:$CDK_DEFAULT_ACCOUNT:secret:unused-AbCdEf"
fi

# Same-named resources created by hand before this stack existed. No-ops otherwise.
SVC="arn:aws:ecs:$AWS_REGION:$CDK_DEFAULT_ACCOUNT:service/casetrace/casetrace"
STATUS=$(aws ecs describe-services --cluster casetrace --services casetrace --query 'services[0].status' --output text 2>/dev/null || true)
if [ "$STATUS" = ACTIVE ]; then
  echo "==> Deleting leftover Express service (load balancer included, takes a few minutes)"
  aws ecs delete-express-gateway-service --service-arn "$SVC" >/dev/null
  aws ecs wait services-inactive --cluster casetrace --services casetrace
fi
STATUS=$(aws ecs describe-clusters --clusters casetrace --query 'clusters[0].status' --output text 2>/dev/null || true)
if [ "$STATUS" = ACTIVE ]; then
  echo "==> Deleting leftover cluster"
  aws ecs delete-cluster --cluster casetrace >/dev/null
fi
for role in casetraceTaskExecutionRole casetraceEcsInfrastructureRole; do
  aws iam get-role --role-name "$role" >/dev/null 2>&1 || continue
  echo "==> Deleting leftover role $role"
  for p in $(aws iam list-attached-role-policies --role-name "$role" --query 'AttachedPolicies[].PolicyArn' --output text); do
    aws iam detach-role-policy --role-name "$role" --policy-arn "$p"
  done
  for p in $(aws iam list-role-policies --role-name "$role" --query 'PolicyNames' --output text); do
    aws iam delete-role-policy --role-name "$role" --policy-name "$p"
  done
  aws iam delete-role --role-name "$role"
done
if [ "$(aws logs describe-log-groups --log-group-name-prefix /ecs/casetrace --query 'length(logGroups)' --output text)" != 0 ]; then
  echo "==> Deleting leftover log group"
  aws logs delete-log-group --log-group-name /ecs/casetrace
fi

if [ "$ALL" = "--all" ]; then
  echo "==> Deleting ECR repository and Groq secret"
  aws ecr delete-repository --repository-name "$REPOSITORY" --force >/dev/null 2>&1 || true
  aws secretsmanager delete-secret --secret-id "$SECRET_NAME" --force-delete-without-recovery >/dev/null 2>&1 || true
  echo "==> Done. Kept: CDK bootstrap stack (CDKToolkit)."
else
  echo "==> Done. Kept: ECR repository '$REPOSITORY', secret '$SECRET_NAME', CDK bootstrap stack (CDKToolkit)."
fi
