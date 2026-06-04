#!/usr/bin/env bash
# Deploy everything: AgentCore agent + CDK infra + Lambda code + Frontend + CloudFront invalidation.
#
# Usage: ./scripts/deploy_all.sh --profile <name> [--seed] [--num-teams <N>] [--skip-agent] [--skip-cdk] [--skip-frontend] [--stack <variant>] [--new-cf-distribution] [--create-admin <password>]
#   --profile <name>          AWS CLI profile (required — prevents accidental deploys to the wrong account)
#   --seed                    Re-seed teams into DynamoDB
#   --num-teams <N>           Number of teams to seed (1-50, default 10). Only used with --seed.
#   --skip-agent              Skip AgentCore agent deploy (use existing runtime)
#   --skip-cdk                Skip CDK deploy (only update Lambda code + frontend)
#   --skip-frontend           Skip frontend build + S3 sync + CloudFront invalidation
#   --stack <variant>         Stack variant (e.g. "v4"). Creates GPGameV4Stack with gp-game-v4-* resources.
#   --new-cf-distribution     Force a new CloudFront distribution (new URL). Old URL stops working.
#   --create-admin <password> Create admin user in Cognito User Pool with permanent password.
#                             IMPORTANT: wrap the password in SINGLE quotes if it contains
#                             '$', '`', '!', or '\'. Double quotes let the shell expand
#                             these (e.g. "Pa$$word" becomes "Pa<pid>word") before the
#                             script ever sees them.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

AWS_PROFILE_NAME=""
SEED=false
NUM_TEAMS=10
SKIP_AGENT=false
SKIP_CDK=false
SKIP_FRONTEND=false
STACK_VARIANT=""
NEW_CF_DIST=false
CREATE_ADMIN_PW=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --profile)               AWS_PROFILE_NAME="$2"; shift 2 ;;
        --seed)                  SEED=true; shift ;;
        --num-teams)             NUM_TEAMS="$2"; shift 2 ;;
        --skip-agent)            SKIP_AGENT=true; shift ;;
        --skip-cdk)              SKIP_CDK=true; shift ;;
        --skip-frontend)         SKIP_FRONTEND=true; shift ;;
        --stack)                 STACK_VARIANT="$2"; shift 2 ;;
        --new-cf-distribution)   NEW_CF_DIST=true; shift ;;
        --create-admin)          CREATE_ADMIN_PW="$2"; shift 2 ;;
        *)                       echo "Unknown arg: $1"; exit 1 ;;
    esac
done

# Derive stack name and Lambda prefix from variant
if [ -n "$STACK_VARIANT" ]; then
    _UPPER=$(echo "$STACK_VARIANT" | tr '[:lower:]' '[:upper:]')
    STACK_NAME="GPGame${_UPPER}Stack"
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

# Validate team count up front (before any AWS calls) so a bad value fails fast
# instead of part-way through a deploy. Only relevant when seeding.
if $SEED; then
    if ! [[ "$NUM_TEAMS" =~ ^[0-9]+$ ]] || (( NUM_TEAMS < 1 || NUM_TEAMS > 50 )); then
        echo "ERROR: --num-teams must be an integer between 1 and 50 (got: $NUM_TEAMS)." >&2
        exit 1
    fi
fi

REGION="us-west-2"
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)

echo "=========================================="
echo "  GP Game — Full Deploy"
echo "=========================================="
echo "  Profile: ${AWS_PROFILE_NAME:-<default credential chain>}"
echo "  Account: $ACCOUNT_ID"
echo "  Region:  $REGION"
echo "  Stack:   $STACK_NAME (prefix: $LAMBDA_PREFIX)"
echo ""
echo "  Agent:    $( $SKIP_AGENT && echo 'SKIP' || echo 'deploy' )"
echo "  CDK:      $( $SKIP_CDK && echo 'SKIP' || echo 'deploy' )"
echo "  Lambdas:  deploy"
echo "  Frontend: $( $SKIP_FRONTEND && echo 'SKIP' || echo 'build + deploy' )"
echo "  Seed:     $( $SEED && echo "yes (${NUM_TEAMS} teams)" || echo 'no' )"
echo "  Admin:    $( [ -n \"$CREATE_ADMIN_PW\" ] && echo 'create' || echo 'no' )"
echo "  New CF:   $( $NEW_CF_DIST && echo 'YES — new URL' || echo 'no' )"
echo "=========================================="
echo ""

START_TIME=$SECONDS

# ── 0. New CloudFront distribution — generate suffix and persist in cdk.json.
if $NEW_CF_DIST; then
    CF_SUFFIX=$(date +%Y%m%d%H%M%S)
    echo "Generating new CloudFront distribution (suffix: $CF_SUFFIX)"
    echo "WARNING: Old CloudFront URL will stop working after deploy."
    python3 -c "
import json, pathlib
p = pathlib.Path('$PROJECT_ROOT/infra/cdk.json')
cfg = json.loads(p.read_text())
cfg.setdefault('context', {})['cf_distribution_suffix'] = '$CF_SUFFIX'
p.write_text(json.dumps(cfg, indent=2) + '\n')
print(f'  Updated {p} with cf_distribution_suffix=\"$CF_SUFFIX\"')
"
    echo ""
fi

# ── 1. AgentCore Agents ─────────────────────────────────────────────────────
# The new @aws/agentcore CLI deploys all three agents from a single project;
# there is no per-agent selectivity.
if $SKIP_AGENT; then
    echo "Step 1: Skipping AgentCore agent deploy (--skip-agent)"
else
    echo "Step 1: Deploying all AgentCore agents..."
    "$SCRIPT_DIR/deploy_agent.sh" --profile "$AWS_PROFILE_NAME"
fi
echo ""

# ── 2. CDK Deploy ───────────────────────────────────────────────────────────
# Resolve per-agent runtime ARNs. Prefers `agentcore status --json` and
# falls back to `bedrock-agentcore-control:list-agent-runtimes` when the
# local CLI state reports `local-only` but the runtime is live in AWS.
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

if $SKIP_CDK; then
    echo "Step 2: Skipping CDK deploy (--skip-cdk)"
else
    echo "Step 2: CDK deploy..."
    # Run CDK inside a subshell so its venv activation doesn't leak into
    # later steps (seed_teams.py needs system Python with boto3).
    (
        cd "$PROJECT_ROOT/infra"
        if [ ! -d ".venv" ]; then
            echo "  Creating CDK venv..."
            python3 -m venv .venv
            source .venv/bin/activate
            pip install -q -r requirements.txt
        else
            source .venv/bin/activate
        fi
        # Bootstrap CDK in both regions if not already bootstrapped.
        # Main stack lives in us-west-2, WAF stack in us-east-1.
        for _boot_region in us-west-2 us-east-1; do
            if ! aws cloudformation describe-stacks --stack-name CDKToolkit \
                    --region "$_boot_region" >/dev/null 2>&1; then
                echo "  Bootstrapping CDK in $_boot_region..."
                cdk bootstrap "aws://$ACCOUNT_ID/$_boot_region"
            fi
        done
        cdk deploy --all --require-approval never
    )
fi
echo ""

# ── 3. Read Stack Outputs ───────────────────────────────────────────────────
echo "Step 3: Reading stack outputs..."
WS_URL=$(aws cloudformation describe-stacks \
    --stack-name $STACK_NAME --region "$REGION" \
    --query 'Stacks[0].Outputs[?OutputKey==`WsUrl`].OutputValue' --output text)
HTTP_URL=$(aws cloudformation describe-stacks \
    --stack-name $STACK_NAME --region "$REGION" \
    --query 'Stacks[0].Outputs[?OutputKey==`HttpUrl`].OutputValue' --output text)
FRONTEND_URL=$(aws cloudformation describe-stacks \
    --stack-name $STACK_NAME --region "$REGION" \
    --query 'Stacks[0].Outputs[?OutputKey==`FrontendUrl`].OutputValue' --output text)
BUCKET_NAME=$(aws cloudformation describe-stacks \
    --stack-name $STACK_NAME --region "$REGION" \
    --query 'Stacks[0].Outputs[?OutputKey==`FrontendBucketName`].OutputValue' --output text)
DISTRIBUTION_ID=$(aws cloudformation describe-stacks \
    --stack-name $STACK_NAME --region "$REGION" \
    --query 'Stacks[0].Outputs[?OutputKey==`DistributionId`].OutputValue' --output text)
STREAM_BUILD_URL=$(aws cloudformation describe-stacks \
    --stack-name $STACK_NAME --region "$REGION" \
    --query 'Stacks[0].Outputs[?OutputKey==`StreamBuildUrl`].OutputValue' --output text)
IDENTITY_POOL_ID=$(aws cloudformation describe-stacks \
    --stack-name $STACK_NAME --region "$REGION" \
    --query 'Stacks[0].Outputs[?OutputKey==`IdentityPoolId`].OutputValue' --output text)
USER_POOL_ID=$(aws cloudformation describe-stacks \
    --stack-name $STACK_NAME --region "$REGION" \
    --query 'Stacks[0].Outputs[?OutputKey==`UserPoolId`].OutputValue' --output text)
USER_POOL_CLIENT_ID=$(aws cloudformation describe-stacks \
    --stack-name $STACK_NAME --region "$REGION" \
    --query 'Stacks[0].Outputs[?OutputKey==`UserPoolClientId`].OutputValue' --output text)
echo ""

# ── 4. Update Lambda Code ──────────────────────────────────────────────────
echo "Step 4: Updating Lambda code..."
LAMBDA_DIR="$PROJECT_ROOT/lambda"
cd "$LAMBDA_DIR"

# 4a. Python Lambdas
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

# 4b. Node.js stream_build Lambda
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
echo ""

# ── 5. Frontend ─────────────────────────────────────────────────────────────
# Always write .env (needed even if skipping build, for local dev)
echo "Step 5: Writing frontend/.env..."
cat > "$PROJECT_ROOT/frontend/.env" <<EOF
VITE_WS_URL=$WS_URL
VITE_API_URL=${HTTP_URL%/}
VITE_STREAM_BUILD_URL=$STREAM_BUILD_URL
VITE_IDENTITY_POOL_ID=$IDENTITY_POOL_ID
VITE_USER_POOL_ID=$USER_POOL_ID
VITE_USER_POOL_CLIENT_ID=$USER_POOL_CLIENT_ID
VITE_AWS_REGION=$REGION
EOF

if $SKIP_FRONTEND; then
    echo "  Skipping frontend build + deploy (--skip-frontend)"
else
    echo "  Building frontend..."
    cd "$PROJECT_ROOT/frontend"
    npm ci
    npm run build

    echo "  Syncing to S3..."
    aws s3 sync "$PROJECT_ROOT/frontend/dist/" "s3://$BUCKET_NAME/" --delete --region "$REGION"
    aws s3 cp "s3://$BUCKET_NAME/index.html" "s3://$BUCKET_NAME/index.html" \
        --metadata-directive REPLACE \
        --cache-control "no-cache, no-store, must-revalidate" \
        --content-type "text/html" \
        --region "$REGION"

    echo "  Invalidating CloudFront cache..."
    aws cloudfront create-invalidation \
        --distribution-id "$DISTRIBUTION_ID" \
        --paths "/*" \
        --query 'Invalidation.Id' \
        --output text
fi
echo ""

# ── 6. Seed Teams ──────────────────────────────────────────────────────────
if $SEED; then
    echo "Step 6: Seeding ${NUM_TEAMS} teams..."
    cd "$PROJECT_ROOT"
    python3 scripts/seed_teams.py --num-teams "$NUM_TEAMS"
    echo ""
fi

# ── 7. Create Admin User (optional) ───────────────────────────────────────
if [ -n "$CREATE_ADMIN_PW" ]; then
    # Guard against shell expansion of unquoted/double-quoted special chars.
    # If the password contains a long run of digits (≥4) it likely came from
    # `$$` (process ID) expanding inside double quotes — e.g. "Pa$$word" →
    # "Pa48273word". Real passwords rarely have 4+ consecutive digits.
    if [[ "$CREATE_ADMIN_PW" =~ [0-9]{4,} ]]; then
        echo "" >&2
        echo "WARNING: --create-admin password contains 4+ consecutive digits." >&2
        echo "  Password received: $CREATE_ADMIN_PW" >&2
        echo "  If you used double quotes around a password with \$, \`, !, or \\," >&2
        echo "  the shell expanded those before the script saw them." >&2
        echo "  Fix: re-run with SINGLE quotes, e.g. --create-admin 'Pa\$\$word13Toto'" >&2
        echo "" >&2
        read -r -p "  Continue with the password shown above? [y/N] " _confirm
        if [[ "${_confirm:-N}" != "y" && "${_confirm:-N}" != "Y" ]]; then
            echo "  Aborting per user request." >&2
            exit 1
        fi
    fi
    echo "Step 7: Creating admin user in Cognito..."
    _get_rc=0
    EXISTING=$(aws cognito-idp admin-get-user \
        --user-pool-id "$USER_POOL_ID" \
        --username admin \
        --region "$REGION" 2>&1) || _get_rc=$?
    if [ "$_get_rc" -ne 0 ]; then
        if echo "$EXISTING" | grep -q "UserNotFoundException"; then
            aws cognito-idp admin-create-user \
                --user-pool-id "$USER_POOL_ID" \
                --username admin \
                --temporary-password 'TempPass123!' \
                --region "$REGION" \
                --query 'User.Username' --output text
            echo "  Created admin user"
        else
            echo "  ERROR: admin-get-user failed:" >&2
            echo "$EXISTING" >&2
            exit 1
        fi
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

# ── Done ────────────────────────────────────────────────────────────────────
ELAPSED=$(( SECONDS - START_TIME ))
MINS=$(( ELAPSED / 60 ))
SECS=$(( ELAPSED % 60 ))

echo "=========================================="
echo "  Deploy complete (${MINS}m ${SECS}s)"
echo "=========================================="
echo "  Profile:   ${AWS_PROFILE_NAME:-<default credential chain>} ($ACCOUNT_ID)"
echo "  Frontend:  $FRONTEND_URL"
echo "  WebSocket: $WS_URL"
echo "  HTTP API:  $HTTP_URL"
echo "  Stream:    $STREAM_BUILD_URL"
echo "=========================================="
