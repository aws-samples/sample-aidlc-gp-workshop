#!/usr/bin/env bash
# Teardown everything: empty S3 + delete distribution, destroy CDK stacks,
# destroy AgentCore runtimes + ECR repos.
#
# This is the reverse of deploy_all.sh. It deletes AWS resources and will
# result in data loss — all teams, messages, builds, and records go away.
#
# Usage: ./scripts/teardown.sh --profile <name> [--skip-agents] [--skip-cdk] [--stack <variant>] [--force]
#   --profile <name>  AWS CLI profile (required — prevents accidental teardown of the wrong account)
#   --skip-agents     Skip AgentCore runtime destroy (keep runtimes + ECR repos)
#   --skip-cdk        Skip CDK destroy (keep infra, only tear down agents)
#   --stack <variant> Stack variant (e.g. "v4"). Targets GPGameV4Stack / gp-game-v4-* resources.
#   --force           Skip the interactive confirmation prompt.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AGENTS_DIR="$PROJECT_ROOT/agents"

AWS_PROFILE_NAME=""
SKIP_AGENTS=false
SKIP_CDK=false
STACK_VARIANT=""
FORCE=false
while [[ $# -gt 0 ]]; do
    case "$1" in
        --profile)      AWS_PROFILE_NAME="$2"; shift 2 ;;
        --skip-agents)  SKIP_AGENTS=true; shift ;;
        --skip-cdk)     SKIP_CDK=true; shift ;;
        --stack)        STACK_VARIANT="$2"; shift 2 ;;
        --force)        FORCE=true; shift ;;
        *)              echo "Unknown arg: $1"; exit 1 ;;
    esac
done

# Derive stack, WAF, and Lambda-prefix names from variant
if [ -n "$STACK_VARIANT" ]; then
    _UPPER=$(echo "$STACK_VARIANT" | tr '[:lower:]' '[:upper:]')
    STACK_NAME="GPGame${_UPPER}Stack"
    WAF_STACK_NAME="GPGame${_UPPER}WafStack"
    LAMBDA_PREFIX="gp-game-${STACK_VARIANT}"
else
    STACK_NAME="GPGameStack"
    WAF_STACK_NAME="GPGameWafStack"
    LAMBDA_PREFIX="gp-game"
fi
export STACK_VARIANT  # CDK app.py reads this

# Profile is mandatory — prevents accidental teardown of whichever account
# happens to be the default (or to AWS_DEFAULT_PROFILE, which can silently
# shadow AWS_PROFILE depending on boto3 resolution order).
if [ -z "$AWS_PROFILE_NAME" ]; then
    echo "ERROR: --profile <name> is required." >&2
    echo "Example: $0 --profile gp-test" >&2
    exit 1
fi
export AWS_PROFILE="$AWS_PROFILE_NAME"
unset AWS_DEFAULT_PROFILE 2>/dev/null || true

REGION="us-west-2"
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)

echo "=========================================="
echo "  GP Game — Teardown"
echo "=========================================="
echo "  Profile:  ${AWS_PROFILE_NAME:-<default credential chain>}"
echo "  Account:  $ACCOUNT_ID"
echo "  Region:   $REGION"
echo "  Stack:    $STACK_NAME (+ $WAF_STACK_NAME in us-east-1)"
echo "  Agents:   $( $SKIP_AGENTS && echo 'SKIP' || echo 'destroy' )"
echo "  CDK:      $( $SKIP_CDK && echo 'SKIP' || echo 'destroy' )"
echo "=========================================="
echo ""
echo "This will DELETE all resources and data for this deployment."
echo "All teams, messages, builds, leaderboard records, and admin users will be lost."
echo ""

if ! $FORCE; then
    read -p "Type 'teardown' to confirm: " confirm
    if [[ "$confirm" != "teardown" ]]; then
        echo "Aborted."
        exit 0
    fi
fi

START_TIME=$SECONDS

# Helper: empty every S3 bucket in the stack. CDK appends a hash suffix to
# logical IDs (e.g. LogBucketCC3B17E8), so enumerate all buckets rather than
# look them up by a fixed name. Covers FrontendBucket (assets) and LogBucket
# (CloudFront + S3 access logs, which CloudFormation cannot delete while
# CloudFront is still writing to it).
empty_stack_buckets() {
    local _buckets _b
    _buckets=$(aws cloudformation list-stack-resources \
        --stack-name "$STACK_NAME" --region "$REGION" \
        --query "StackResourceSummaries[?ResourceType=='AWS::S3::Bucket' && ResourceStatus!='DELETE_COMPLETE'].PhysicalResourceId" \
        --output text 2>/dev/null || echo "")
    for _b in $_buckets; do
        if [ -n "$_b" ] && [ "$_b" != "None" ]; then
            echo "  Emptying s3://$_b ..."
            aws s3 rm "s3://$_b" --recursive --region "$REGION" >/dev/null 2>&1 || \
                echo "    (already empty or inaccessible)"
        fi
    done
}

# ── 1. Empty S3 buckets before CDK destroy ─────────────────────────────────
# CloudFormation fails to delete non-empty buckets even with autoDeleteObjects
# when CloudFront is still writing access logs — emptying first avoids the race.
# Must cover both FrontendBucket (assets) and LogBucket (CloudFront + S3 access logs).
if ! $SKIP_CDK; then
    echo "Step 1: Emptying S3 buckets..."
    if aws cloudformation describe-stacks --stack-name "$STACK_NAME" \
            --region "$REGION" >/dev/null 2>&1; then
        empty_stack_buckets
    else
        echo "  (stack not found — skipping)"
    fi
    echo ""
fi

# ── 2. Destroy CDK stacks ──────────────────────────────────────────────────
if $SKIP_CDK; then
    echo "Step 2: Skipping CDK destroy (--skip-cdk)"
else
    # Skip cdk destroy if neither stack exists — re-runs after a successful
    # teardown would otherwise fail when CDK can't find anything to delete.
    _main_exists=false
    _waf_exists=false
    aws cloudformation describe-stacks --stack-name "$STACK_NAME" \
        --region "$REGION" >/dev/null 2>&1 && _main_exists=true
    aws cloudformation describe-stacks --stack-name "$WAF_STACK_NAME" \
        --region us-east-1 >/dev/null 2>&1 && _waf_exists=true

    if ! $_main_exists && ! $_waf_exists; then
        echo "Step 2: No CDK stacks found — skipping destroy"
    else
        echo "Step 2: Destroying CDK stacks..."
        cd "$PROJECT_ROOT/infra"
        if [ -d ".venv" ]; then
            source .venv/bin/activate
        fi
        # --all destroys both the main stack (us-west-2) and the WAF stack (us-east-1).
        # We allow the first attempt to fail: CloudFront keeps writing access logs
        # into LogBucket up until the distribution itself is gone, and any objects
        # written between Step 1 and the bucket-delete will block the bucket delete.
        # If that happens, re-empty the buckets and retry once.
        if ! cdk destroy --all --force; then
            echo "  cdk destroy failed — re-emptying buckets and retrying..."
            cd "$PROJECT_ROOT"
            if aws cloudformation describe-stacks --stack-name "$STACK_NAME" \
                    --region "$REGION" >/dev/null 2>&1; then
                empty_stack_buckets
            fi
            cd "$PROJECT_ROOT/infra"
            cdk destroy --all --force
        fi
    fi
fi
echo ""

# ── 3. Destroy AgentCore runtimes + ECR repos ──────────────────────────────
# The new @aws/agentcore CLI deploys runtimes via a CDK app it scaffolds
# under agentcore/cdk/. There is no `agentcore destroy` subcommand — the
# matching teardown is to delete the CloudFormation stack the CLI created
# (named `AgentCore-<project>-<target>`). CDK destroy from the scaffolded
# app would also work, but a direct CFN delete is simpler and doesn't
# depend on the cdk app's node_modules being present.
AC_PROJECT_DIR="$PROJECT_ROOT/agents/.agentcore-project/gpworkshop"
AC_STACK_NAME="AgentCore-gpworkshop-default"
if $SKIP_AGENTS; then
    echo "Step 3: Skipping AgentCore destroy (--skip-agents)"
elif [ ! -f "$AC_PROJECT_DIR/agentcore/agentcore.json" ]; then
    echo "Step 3: No agentcore project found — skipping destroy"
else
    echo "Step 3: Destroying AgentCore CFN stack ($AC_STACK_NAME)..."
    # The AWS::BedrockAgentCore::Runtime CFN handler sometimes times out
    # reporting completion (NotStabilized), even when the runtime itself
    # deletes fine. Retry once on DELETE_FAILED — the second pass picks up
    # where the first one left off and usually succeeds.
    _ac_attempts=0
    while [ $_ac_attempts -lt 2 ]; do
        if ! aws cloudformation describe-stacks --stack-name "$AC_STACK_NAME" \
                --region "$REGION" >/dev/null 2>&1; then
            if [ $_ac_attempts -eq 0 ]; then
                echo "  $AC_STACK_NAME not present — already destroyed or never deployed"
            else
                echo "  $AC_STACK_NAME deleted."
            fi
            break
        fi
        if [ $_ac_attempts -gt 0 ]; then
            echo "  Stack still present — retrying delete..."
        fi
        aws cloudformation delete-stack --stack-name "$AC_STACK_NAME" --region "$REGION"
        echo "  Waiting for delete to complete (this can take a few minutes)..."
        if aws cloudformation wait stack-delete-complete \
                --stack-name "$AC_STACK_NAME" --region "$REGION" 2>/dev/null; then
            echo "  $AC_STACK_NAME deleted."
            break
        fi
        _ac_attempts=$((_ac_attempts + 1))
        if [ $_ac_attempts -ge 2 ]; then
            echo "  WARN: wait failed after retry — check the stack manually"
            break
        fi
    done
    # Reset deployed-state.json so the next deploy starts from a clean slate.
    DS_FILE="$AC_PROJECT_DIR/agentcore/.cli/deployed-state.json"
    if [ -f "$DS_FILE" ]; then
        echo '{"targets": {}}' > "$DS_FILE"
    fi
    # Clean up any stray agent_shared/ copies left behind by a killed deploy.
    for _dir in design-lead race-engineer build-insights; do
        rm -rf "$AGENTS_DIR/$_dir/agent_shared"
    done

    # Delete any stray legacy starter-toolkit SDK runtime roles. New @aws/agentcore
    # deploys via CDK and uses different role naming, so this matters only on
    # accounts that previously deployed via the deprecated Python toolkit.
    # Match is narrow: role name prefix + exact region suffix, AND an inline
    # policy named after one of this repo's agents.
    echo "  Checking for stale SDK runtime roles (legacy starter-toolkit)..."
    _our_agents="design_lead race_engineer build_insights"
    _sdk_roles=$(aws iam list-roles \
        --query "Roles[?starts_with(RoleName, 'AmazonBedrockAgentCoreSDKRuntime-${REGION}-')].RoleName" \
        --output text 2>/dev/null || echo "")
    for _role in $_sdk_roles; do
        _policies=$(aws iam list-role-policies --role-name "$_role" \
            --query 'PolicyNames' --output text 2>/dev/null || echo "")
        _owned=false
        for _agent in $_our_agents; do
            if echo " $_policies " | grep -q " BedrockAgentCoreRuntimeExecutionPolicy-${_agent} "; then
                _owned=true
                break
            fi
        done
        if $_owned; then
            echo "    Deleting $_role"
            for _p in $_policies; do
                aws iam delete-role-policy --role-name "$_role" --policy-name "$_p" \
                    >/dev/null 2>&1 || true
            done
            aws iam delete-role --role-name "$_role" >/dev/null 2>&1 || \
                echo "      (delete-role failed — role may still have attached policies)"
        fi
    done
fi
echo ""

# ── 4. CloudWatch log groups + CodeBuild sources bucket ───────────────────
# These are implicitly created by AWS services (Lambda, AgentCore runtime,
# CodeBuild) on first invocation and survive the delete of the owning
# resource. CDK and the agentcore-starter-toolkit don't track or reap them,
# so every teardown leaves behind a growing log-group graveyard.
#
# The matches are narrow — this repo's Lambda prefix and the three agent
# names. No wildcards beyond that, to protect unrelated workloads.
echo "Step 4: Cleaning CloudWatch log groups..."
_our_agents="design_lead race_engineer build_insights"

# Lambda log groups (owned by the CDK stack)
if ! $SKIP_CDK; then
    for _lg in $(aws logs describe-log-groups --region "$REGION" \
            --log-group-name-prefix "/aws/lambda/${LAMBDA_PREFIX}-" \
            --query 'logGroups[].logGroupName' --output text 2>/dev/null); do
        aws logs delete-log-group --region "$REGION" --log-group-name "$_lg" \
            >/dev/null 2>&1 && echo "  deleted: $_lg"
    done
fi

# AgentCore runtime + CodeBuild log groups (owned by the agents)
if ! $SKIP_AGENTS; then
    for _agent in $_our_agents; do
        for _lg in $(aws logs describe-log-groups --region "$REGION" \
                --log-group-name-prefix "/aws/bedrock-agentcore/runtimes/${_agent}-" \
                --query 'logGroups[].logGroupName' --output text 2>/dev/null); do
            aws logs delete-log-group --region "$REGION" --log-group-name "$_lg" \
                >/dev/null 2>&1 && echo "  deleted: $_lg"
        done
        _cb_lg="/aws/codebuild/bedrock-agentcore-${_agent}-builder"
        aws logs delete-log-group --region "$REGION" --log-group-name "$_cb_lg" \
            >/dev/null 2>&1 && echo "  deleted: $_cb_lg" || true
    done
fi
echo ""

# ── 5. AgentCore CodeBuild sources S3 bucket ──────────────────────────────
# The starter-toolkit creates one account-wide S3 bucket to stage CodeBuild
# source zips (bedrock-agentcore-codebuild-sources-<account>-<region>). It
# is shared across all AgentCore workloads in the account, so we always
# empty only our three agents' prefixes, and only delete the bucket itself
# when no other AgentCore runtimes remain — protecting unrelated workloads.
if ! $SKIP_AGENTS; then
    _cb_bucket="bedrock-agentcore-codebuild-sources-${ACCOUNT_ID}-${REGION}"
    if aws s3api head-bucket --bucket "$_cb_bucket" --region "$REGION" >/dev/null 2>&1; then
        echo "Step 5: Cleaning CodeBuild sources bucket (s3://$_cb_bucket)..."
        for _agent in $_our_agents; do
            aws s3 rm "s3://$_cb_bucket/${_agent}/" --recursive --region "$REGION" \
                >/dev/null 2>&1 || true
        done
        _remaining=$(aws bedrock-agentcore-control list-agent-runtimes \
            --region "$REGION" --query 'agentRuntimes[].agentRuntimeName' \
            --output text 2>/dev/null || echo "")
        if [ -z "$_remaining" ]; then
            # Account has no AgentCore runtimes left — safe to delete the bucket.
            # Empty anything that may still be there from other past workloads
            # (at this point we're the only owner).
            aws s3 rm "s3://$_cb_bucket" --recursive --region "$REGION" \
                >/dev/null 2>&1 || true
            aws s3api delete-bucket --bucket "$_cb_bucket" --region "$REGION" \
                >/dev/null 2>&1 && echo "  bucket deleted (no AgentCore runtimes remain)" || \
                echo "  (bucket delete failed — may still have contents)"
        else
            echo "  Other AgentCore runtimes remain — keeping bucket:"
            echo "$_remaining" | tr '\t' '\n' | sed 's/^/    /'
        fi
    fi
fi
echo ""

# ── Done ───────────────────────────────────────────────────────────────────
ELAPSED=$(( SECONDS - START_TIME ))
MINS=$(( ELAPSED / 60 ))
SECS=$(( ELAPSED % 60 ))

echo "=========================================="
echo "  Teardown complete (${MINS}m ${SECS}s)"
echo "=========================================="
echo "  Account: $ACCOUNT_ID"
echo ""
echo "Manual cleanup (if anything remains):"
echo "  - CDK bootstrap stack (CDKToolkit) — only destroy if no other CDK apps use it"
echo "=========================================="
