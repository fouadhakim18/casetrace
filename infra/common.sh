# Shared settings for deploy.sh / destroy.sh. Sourced, not run.
set -euo pipefail
export MSYS_NO_PATHCONV=1            # Git Bash on Windows: keep "/api/config", "/ecs/..." as-is
INFRA_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$INFRA_DIR")"
STACK=CasetraceApp
REPOSITORY=casetrace
SECRET_NAME=casetrace/groq-api-key
CDK_VERSION=2.1149.0

export AWS_REGION="${AWS_REGION:-$(aws configure get region || true)}"
export AWS_DEFAULT_REGION="$AWS_REGION"
if [ -z "$AWS_REGION" ]; then echo "No AWS Region configured (aws configure get region)." >&2; exit 1; fi
if ! aws sts get-caller-identity >/dev/null 2>&1; then
  echo "AWS session missing or expired: run 'aws login' first." >&2; exit 1
fi
CDK_DEFAULT_ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
export CDK_DEFAULT_ACCOUNT CDK_DEFAULT_REGION="$AWS_REGION"

# Python virtualenv with the pinned CDK library (cdk.json runs "python app.py").
[ -d "$INFRA_DIR/.venv" ] || python -m venv "$INFRA_DIR/.venv"
for d in Scripts bin; do
  if [ -d "$INFRA_DIR/.venv/$d" ]; then export PATH="$INFRA_DIR/.venv/$d:$PATH"; fi
done
python -c "import aws_cdk" 2>/dev/null || python -m pip install -q -r "$INFRA_DIR/requirements.txt"

# Force the HTTPS registry: a global npm config pointing to http:// would fetch the CLI unencrypted.
cdk() { (cd "$INFRA_DIR" && npm_config_registry=https://registry.npmjs.org/ npx --yes "aws-cdk@$CDK_VERSION" "$@"); }
