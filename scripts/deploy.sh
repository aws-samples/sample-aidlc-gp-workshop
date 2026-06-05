#!/bin/bash
# Deploy the GP Game infrastructure stack and update Lambda code.
# Usage: ./scripts/deploy.sh --profile <name> [--seed] [--num-teams <N>] [--skip-frontend] [--stack <variant>] [--new-cf-distribution] [--create-admin <password>]
#   --profile <name>          AWS CLI profile (required — prevents accidental deploys to the wrong account)
#   --seed                    Re-seed teams into DynamoDB (only needed on first deploy or reset)
#   --num-teams <N>           Number of teams to seed (1-50, default 10). Only used with --seed.
#   --skip-frontend           Skip frontend build + deploy (use when dist/ is pre-built)
#   --stack <variant>         Stack variant (e.g. "v4"). Creates GPGameV4Stack with gp-game-v4-* resources.
#   --new-cf-distribution     Force a new CloudFront distribution (new URL). Old URL stops working.
#   --create-admin <password> Create admin user in Cognito User Pool with permanent password.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
INFRA_DIR="$PROJECT_ROOT/infra"
LAMBDA_DIR="$PROJECT_ROOT/lambda"

# Parse args
AWS_PROFILE_NAME=""
SEED=false
NUM_TEAMS=10
SKIP_FRONTEND=false
STACK_VARIANT=""
NEW_CF_DIST=false
CREATE_ADMIN_PW=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --profile)               AWS_PROFILE_NAME="$2"; shift 2 ;;
        --seed)                  SEED=true; shift ;;
        --num-teams)             NUM_TEAMS="$2"; shift 2 ;;
        --skip-frontend)         SKIP_FRONTEND=true; shift ;;
        --stack)                 STACK_VARIANT="$2"; shift 2 ;;
        --new-cf-distribution)   NEW_CF_DIST=true; shift ;;
        --create-admin)          CREATE_ADMIN_PW="$2"; shift 2 ;;
        *)                       echo "Unknown arg: $1"; exit 1 ;;
    esac
done

# Derive stack name and Lambda prefix from variant
if [ -n "$STACK_VARIANT" ]; then
    STACK_NAME="GPGame${STACK_VARIANT^^}Stack"
    LAMBDA_PREFIX="gp-game-${STACK_VARIANT}"
else
    STACK_NAME="GPGameStack"
    LAMBDA_PREFIX="gp-game"
fi
export STACK_VARIANT  # CDK app.py reads this

# Profile is mandatory — prevents accidental deploys to whichever account
# happens to be the default (or to AWS_DEFAULT_PROFILE, which can silently
# shadow AWS_PROFILE depending on boto3 resolution order).
if [ -z "$AWS_PROFILE_NAME" ]; then
    echo "ERROR: --profile <name> is required." >&2
    echo "Example: $0 --profile gp-test" >&2
    exit 1
fi
export AWS_PROFILE="$AWS_PROFILE_NAME"
unset AWS_DEFAULT_PROFILE 2>/dev/null || true

# Validate team count up front (before any AWS calls). Only relevant when seeding.
if $SEED; then
    if ! [[ "$NUM_TEAMS" =~ ^[0-9]+$ ]] || (( NUM_TEAMS < 1 || NUM_TEAMS > 50 )); then
        echo "ERROR: --num-teams must be an integer between 1 and 50 (got: $NUM_TEAMS)." >&2
        exit 1
    fi
fi

REGION="us-west-2"
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)

echo "=== GP Game — Deploy ==="
echo "  Profile: ${AWS_PROFILE_NAME:-<default credential chain>}"
echo "  Account: $ACCOUNT_ID"
echo "  Region:  $REGION"
echo "  Stack:   $STACK_NAME (prefix: $LAMBDA_PREFIX)"
echo ""

# 0. Resolve per-agent runtime ARNs.
# Prefers `agentcore status --json` (the new @aws/agentcore CLI's local
# state) and falls back to `bedrock-agentcore-control:list-agent-runtimes`
# when the local state reports `local-only` but the runtime is live in
# AWS — which happens after a fresh checkout or when deploy_agent.sh
# was last run from a different machine.
AC_PROJECT_DIR="$PROJECT_ROOT/agents/.agentcore-project/gpworkshop"
if [ -z "${DESIGN_LEAD_RUNTIME_ARN:-}" ] || \
   [ -z "${RACE_ENGINEER_RUNTIME_ARN:-}" ] || \
   [ -z "${BUILD_INSIGHTS_RUNTIME_ARN:-}" ]; then
    echo "Resolving AgentCore runtime ARNs..."
    if [ -f "$AC_PROJECT_DIR/agentcore/agentcore.json" ]; then
        STATUS_RAW=$(cd "$AC_PROJECT_DIR" && agentcore status --type agent --json 2>/dev/null || echo "")
    else
        STATUS_RAW=""
    fi
    eval "$(printf '%s' "$STATUS_RAW" | python3 "$SCRIPT_DIR/_resolve_agent_arns.py")"
    for _v in DESIGN_LEAD_RUNTIME_ARN RACE_ENGINEER_RUNTIME_ARN BUILD_INSIGHTS_RUNTIME_ARN; do
        if [ -n "${!_v:-}" ]; then
            echo "  $_v=${!_v}"
        else
            echo "  WARNING: $_v not set (run deploy_agent.sh first)"
        fi
    done
fi

# 0b. New CloudFront distribution — generate suffix and persist in cdk.json.
if $NEW_CF_DIST; then
    CF_SUFFIX=$(date +%Y%m%d%H%M%S)
    echo "  Generating new CloudFront distribution (suffix: $CF_SUFFIX)"
    echo "  WARNING: Old CloudFront URL will stop working after deploy."
    python3 -c "
import json, pathlib
p = pathlib.Path('$INFRA_DIR/cdk.json')
cfg = json.loads(p.read_text())
cfg.setdefault('context', {})['cf_distribution_suffix'] = '$CF_SUFFIX'
p.write_text(json.dumps(cfg, indent=2) + '\n')
print(f'  Updated {p} with cf_distribution_suffix={chr(34)}$CF_SUFFIX{chr(34)}')
"
fi

# 1. CDK deploy (both stacks: WAF in us-east-1, main in us-west-2)
echo "Step 1: CDK deploy..."
# Run CDK inside a subshell so its venv activation doesn't leak into
# later steps (seed_teams.py needs system Python with boto3).
(
    cd "$INFRA_DIR"
    if [ ! -d ".venv" ]; then
        echo "  Creating CDK venv..."
        python3 -m venv .venv
        source .venv/bin/activate
        pip install -q -r requirements.txt
    else
        source .venv/bin/activate
    fi
    # Bootstrap CDK in both regions if not already bootstrapped.
    for _boot_region in us-west-2 us-east-1; do
        if ! aws cloudformation describe-stacks --stack-name CDKToolkit \
                --region "$_boot_region" >/dev/null 2>&1; then
            echo "  Bootstrapping CDK in $_boot_region..."
            cdk bootstrap "aws://$ACCOUNT_ID/$_boot_region"
        fi
    done
    cdk deploy --all --require-approval never
)

# 2. Capture stack outputs
echo "Step 2: Reading stack outputs..."
WS_URL=$(aws cloudformation describe-stacks \
    --stack-name $STACK_NAME \
    --region "$REGION" \
    --query 'Stacks[0].Outputs[?OutputKey==`WsUrl`].OutputValue' \
    --output text)
HTTP_URL=$(aws cloudformation describe-stacks \
    --stack-name $STACK_NAME \
    --region "$REGION" \
    --query 'Stacks[0].Outputs[?OutputKey==`HttpUrl`].OutputValue' \
    --output text)
FRONTEND_URL=$(aws cloudformation describe-stacks \
    --stack-name $STACK_NAME \
    --region "$REGION" \
    --query 'Stacks[0].Outputs[?OutputKey==`FrontendUrl`].OutputValue' \
    --output text)
BUCKET_NAME=$(aws cloudformation describe-stacks \
    --stack-name $STACK_NAME \
    --region "$REGION" \
    --query 'Stacks[0].Outputs[?OutputKey==`FrontendBucketName`].OutputValue' \
    --output text)
DISTRIBUTION_ID=$(aws cloudformation describe-stacks \
    --stack-name $STACK_NAME \
    --region "$REGION" \
    --query 'Stacks[0].Outputs[?OutputKey==`DistributionId`].OutputValue' \
    --output text)
STREAM_BUILD_URL=$(aws cloudformation describe-stacks \
    --stack-name $STACK_NAME \
    --region "$REGION" \
    --query 'Stacks[0].Outputs[?OutputKey==`StreamBuildUrl`].OutputValue' \
    --output text)
IDENTITY_POOL_ID=$(aws cloudformation describe-stacks \
    --stack-name $STACK_NAME \
    --region "$REGION" \
    --query 'Stacks[0].Outputs[?OutputKey==`IdentityPoolId`].OutputValue' \
    --output text)
USER_POOL_ID=$(aws cloudformation describe-stacks \
    --stack-name $STACK_NAME \
    --region "$REGION" \
    --query 'Stacks[0].Outputs[?OutputKey==`UserPoolId`].OutputValue' \
    --output text)
USER_POOL_CLIENT_ID=$(aws cloudformation describe-stacks \
    --stack-name $STACK_NAME \
    --region "$REGION" \
    --query 'Stacks[0].Outputs[?OutputKey==`UserPoolClientId`].OutputValue' \
    --output text)

echo "  WS_URL:              $WS_URL"
echo "  HTTP_URL:            $HTTP_URL"
echo "  FRONTEND_URL:        $FRONTEND_URL"
echo "  BUCKET_NAME:         $BUCKET_NAME"
echo "  DISTRIBUTION_ID:     $DISTRIBUTION_ID"
echo "  STREAM_BUILD_URL:    $STREAM_BUILD_URL"
echo "  IDENTITY_POOL_ID:    $IDENTITY_POOL_ID"
echo "  USER_POOL_ID:        $USER_POOL_ID"
echo "  USER_POOL_CLIENT_ID: $USER_POOL_CLIENT_ID"

# 3. Update Lambda code (CDK asset hashing may not detect code-only changes)
echo "Step 3: Updating Lambda code..."
cd "$LAMBDA_DIR"

# 3a. Python Lambdas — zip everything except stream_build (Node.js)
ZIP_FILE="/tmp/gp-lambda-$$.zip"
rm -f "$ZIP_FILE"
zip -qr "$ZIP_FILE" . -x "__pycache__/*" "*/__pycache__/*" "stream_build/*" "transcribe_url/*"
for fn in ${LAMBDA_PREFIX}-connect ${LAMBDA_PREFIX}-disconnect ${LAMBDA_PREFIX}-join \
          ${LAMBDA_PREFIX}-message-validate ${LAMBDA_PREFIX}-message-process \
          ${LAMBDA_PREFIX}-poll ${LAMBDA_PREFIX}-hand-raise ${LAMBDA_PREFIX}-teams ${LAMBDA_PREFIX}-reset \
          ${LAMBDA_PREFIX}-generate ${LAMBDA_PREFIX}-lock-prd ${LAMBDA_PREFIX}-buy-tokens \
          ${LAMBDA_PREFIX}-quick-build \
          ${LAMBDA_PREFIX}-build-summary ${LAMBDA_PREFIX}-build-qa ${LAMBDA_PREFIX}-reset-game \
          ${LAMBDA_PREFIX}-admin-game; do
    aws lambda update-function-code \
        --function-name "$fn" \
        --zip-file "fileb://$ZIP_FILE" \
        --region "$REGION" \
        --query 'FunctionName' \
        --output text
done
rm -f "$ZIP_FILE"

# 3b. Node.js stream_build Lambda
echo "  Updating stream-build Lambda..."
cd "$LAMBDA_DIR/stream_build"
if [ ! -d "node_modules" ]; then
    npm ci --omit=dev
fi
STREAM_ZIP="/tmp/gp-stream-build-$$.zip"
rm -f "$STREAM_ZIP"
zip -qr "$STREAM_ZIP" .
aws lambda update-function-code \
    --function-name "${LAMBDA_PREFIX}-stream-build" \
    --zip-file "fileb://$STREAM_ZIP" \
    --region "$REGION" \
    --query 'FunctionName' \
    --output text
rm -f "$STREAM_ZIP"
cd "$LAMBDA_DIR"

# 4. Write frontend .env
echo "Step 4: Writing frontend/.env..."
cat > "$PROJECT_ROOT/frontend/.env" <<EOF
VITE_WS_URL=$WS_URL
VITE_API_URL=${HTTP_URL%/}
VITE_STREAM_BUILD_URL=$STREAM_BUILD_URL
VITE_IDENTITY_POOL_ID=$IDENTITY_POOL_ID
VITE_USER_POOL_ID=$USER_POOL_ID
VITE_USER_POOL_CLIENT_ID=$USER_POOL_CLIENT_ID
VITE_AWS_REGION=$REGION
EOF
echo "  frontend/.env updated"

if $SKIP_FRONTEND; then
    echo "Step 5: Skipping frontend build (--skip-frontend)"
else
    # 5. Build and deploy frontend to S3
    echo "Step 5: Building frontend..."
    cd "$PROJECT_ROOT/frontend"
    npm ci
    npm run build
fi

echo "Step 6: Syncing frontend to S3..."
aws s3 sync "$PROJECT_ROOT/frontend/dist/" "s3://$BUCKET_NAME/" --delete --region "$REGION"
# Prevent browser caching of index.html so deploys take effect immediately
aws s3 cp "s3://$BUCKET_NAME/index.html" "s3://$BUCKET_NAME/index.html" \
  --metadata-directive REPLACE \
  --cache-control "no-cache, no-store, must-revalidate" \
  --content-type "text/html" \
  --region "$REGION"

echo "Step 7: Invalidating CloudFront cache..."
aws cloudfront create-invalidation \
    --distribution-id "$DISTRIBUTION_ID" \
    --paths "/*" \
    --query 'Invalidation.Id' \
    --output text

# 8. Seed teams (optional)
if $SEED; then
    echo "Step 8: Seeding ${NUM_TEAMS} teams..."
    cd "$PROJECT_ROOT"
    python3 scripts/seed_teams.py --num-teams "$NUM_TEAMS"
fi

# 9. Create admin user (optional)
if [ -n "$CREATE_ADMIN_PW" ]; then
    echo "Step 9: Creating admin user in Cognito..."
    EXISTING=$(aws cognito-idp admin-get-user \
        --user-pool-id "$USER_POOL_ID" \
        --username admin \
        --region "$REGION" 2>&1 || true)
    if echo "$EXISTING" | grep -q "UserNotFoundException"; then
        aws cognito-idp admin-create-user \
            --user-pool-id "$USER_POOL_ID" \
            --username admin \
            --temporary-password 'TempPass123!' \
            --region "$REGION" \
            --query 'User.Username' --output text
        echo "  Created admin user"
    else
        echo "  Admin user already exists — updating password"
    fi
    aws cognito-idp admin-set-user-password \
        --user-pool-id "$USER_POOL_ID" \
        --username admin \
        --password "$CREATE_ADMIN_PW" \
        --permanent \
        --region "$REGION"
    echo "  Admin password set (permanent)"
fi

echo ""
echo "=== Deploy complete ==="
echo "  Profile:   ${AWS_PROFILE_NAME:-<default credential chain>} ($ACCOUNT_ID)"
echo "  Frontend:  $FRONTEND_URL"
echo "  WebSocket: $WS_URL"
echo "  HTTP API:  $HTTP_URL"
