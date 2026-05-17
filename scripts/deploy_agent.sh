#!/usr/bin/env bash
# Deploy AgentCore agents and sync all downstream references.
#
# Wraps the @aws/agentcore Node CLI (npm install -g @aws/agentcore, >=0.13.0)
# which replaces the deprecated bedrock-agentcore-starter-toolkit Python CLI.
# All three agents (design_lead, race_engineer, build_insights) live in a
# single project at agents/.agentcore-project/gpworkshop/ and deploy together —
# the new CLI has no per-agent deploy granularity.
#
# Usage: ./scripts/deploy_agent.sh --profile <name>
#   --profile <name> AWS CLI profile (required — prevents accidental deploys to the wrong account)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AGENTS_DIR="$PROJECT_ROOT/agents"
AC_PROJECT_DIR="$AGENTS_DIR/.agentcore-project/gpworkshop"
AC_CONFIG="$AC_PROJECT_DIR/agentcore/agentcore.json"
AC_TARGETS="$AC_PROJECT_DIR/agentcore/aws-targets.json"
REGION="us-west-2"
TARGET_NAME="default"
_LP="${LAMBDA_PREFIX:-gp-game}"

ALL_AGENTS="design-lead race-engineer build-insights"
LAMBDA_FUNCTIONS="${_LP}-message-process ${_LP}-stream-build"

# Map display names → AgentCore runtime names → env var names
agent_runtime_name() {
    echo "$1" | tr '-' '_'  # design-lead → design_lead
}
arn_env_var() {
    echo "$1" | tr '-' '_' | tr '[:lower:]' '[:upper:]'
    # design-lead → DESIGN_LEAD
}

# Parse args
AWS_PROFILE_NAME=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --profile) AWS_PROFILE_NAME="$2"; shift 2 ;;
        *)         echo "Unknown arg: $1"; echo "Usage: deploy_agent.sh --profile <name>"; exit 1 ;;
    esac
done

# Profile is mandatory — prevents accidental deploys to whichever account
# happens to be the default (or to AWS_DEFAULT_PROFILE, which can silently
# shadow AWS_PROFILE depending on boto3 resolution order).
if [ -z "$AWS_PROFILE_NAME" ]; then
    echo "ERROR: --profile <name> is required." >&2
    echo "Example: $0 --profile gp-test" >&2
    exit 1
fi
export AWS_PROFILE="$AWS_PROFILE_NAME"
export AWS_REGION="$REGION"
unset AWS_DEFAULT_PROFILE 2>/dev/null || true

# ── Preflight ─────────────────────────────────────────────────────────────
# The agentcore CLI is the new @aws/agentcore (Node) package. The older
# Python bedrock-agentcore-starter-toolkit also exposes `agentcore` and is
# deprecated; both cannot coexist.
if ! command -v agentcore >/dev/null 2>&1; then
    echo "ERROR: 'agentcore' command not found." >&2
    echo "  Install: npm install -g @aws/agentcore   (requires Node >= 20)" >&2
    echo "  If the deprecated Python toolkit is installed:" >&2
    echo "    pip uninstall bedrock-agentcore-starter-toolkit" >&2
    exit 1
fi
AC_VERSION=$(agentcore --version 2>/dev/null | tr -d '[:space:]')
AC_MAJOR_MINOR=$(echo "$AC_VERSION" | awk -F. '{ printf "%d.%d\n", $1, $2 }')
# Compare against 0.13 — first @aws/agentcore release line that ships
# the create/add/deploy contract this script targets.
if [ "$(printf '%s\n0.13\n' "$AC_MAJOR_MINOR" | sort -V | head -1)" != "0.13" ]; then
    echo "ERROR: agentcore version $AC_VERSION is too old (need >= 0.13)." >&2
    echo "  Upgrade: npm install -g @aws/agentcore" >&2
    exit 1
fi
for _bin in node npm uv aws; do
    if ! command -v "$_bin" >/dev/null 2>&1; then
        echo "ERROR: required tool '$_bin' not found in PATH." >&2
        exit 1
    fi
done

CURRENT_ACCOUNT=$(aws sts get-caller-identity --query Account --output text)

echo "=========================================="
echo "  AgentCore Agent Deploy"
echo "=========================================="
echo "  CLI:       agentcore $AC_VERSION"
echo "  Profile:   $AWS_PROFILE_NAME"
echo "  Account:   $CURRENT_ACCOUNT"
echo "  Region:    $REGION"
echo "  Project:   $AC_PROJECT_DIR"
echo "  Agents:    $ALL_AGENTS"
echo "=========================================="
echo ""

# Cleanup any agent_shared/ copies left behind if the script exits mid-deploy
# (Ctrl-C, agentcore error, etc). Without this, a subsequent `cp -r
# agent_shared/` would nest agent_shared/agent_shared/.
ARN_FILE=$(mktemp)
cleanup() {
    rm -f "$ARN_FILE"
    for _a in $ALL_AGENTS; do
        rm -rf "${AGENTS_DIR}/${_a}/agent_shared"
    done
}
trap cleanup EXIT INT TERM

# ── 1. Project init (idempotent) ──────────────────────────────────────────
# `agentcore.json` and `aws-targets.json` are committed; first checkout has
# them in place. Only re-scaffold if the config is somehow missing — never on
# normal redeploys (re-running `agentcore create` would fail with "project
# already exists").
if [ ! -f "$AC_CONFIG" ]; then
    echo "==> Project config not found at $AC_CONFIG"
    echo "    Bootstrapping a fresh agentcore project..."
    mkdir -p "$AGENTS_DIR/.agentcore-project"
    (cd "$AGENTS_DIR/.agentcore-project" && \
        agentcore create \
            --project-name gpworkshop \
            --no-agent --defaults --build Container \
            --skip-git --skip-python-setup --skip-install \
            --json >/dev/null)
    for _a in $ALL_AGENTS; do
        _rt=$(agent_runtime_name "$_a")
        (cd "$AC_PROJECT_DIR" && \
            agentcore add agent \
                --name "$_rt" \
                --type byo \
                --build Container \
                --language Python \
                --framework Strands \
                --model-provider Bedrock \
                --protocol HTTP \
                --code-location "../../$_a" \
                --entrypoint main.py \
                --json >/dev/null)
    done
    echo "    Bootstrap complete."
fi

# ── 2. AWS target — written every run, current --profile binds the account ──
# aws-targets.json carries the AWS account ID; we resolve it from the active
# AWS_PROFILE so the same committed project can deploy to gp-test, gp-prod,
# etc., without manual edits.
python3 - <<PY
import json, pathlib
p = pathlib.Path("$AC_TARGETS")
targets = [{
    "name": "$TARGET_NAME",
    "description": "GP workshop deploy target (account derived from --profile)",
    "account": "$CURRENT_ACCOUNT",
    "region": "$REGION",
}]
p.write_text(json.dumps(targets, indent=2) + "\n")
PY

# ── 3. Seed agent_shared/ into each agent dir ─────────────────────────────
# The Dockerfiles `COPY agent_shared/`; the new CLI's CDK build still uses
# the agent's own Dockerfile (build: Container) so this seeding step is
# unchanged from the previous flow.
for _a in $ALL_AGENTS; do
    rm -rf "${AGENTS_DIR}/${_a}/agent_shared"
    cp -r "${AGENTS_DIR}/agent_shared" "${AGENTS_DIR}/${_a}/agent_shared"
done

# ── 3b. Ensure CDK app deps are installed ─────────────────────────────────
# `agentcore create --skip-install` skips this on bootstrap; `agentcore deploy`
# shells out to `npm run build` (tsc) which fails without node_modules.
AC_CDK_DIR="$AC_PROJECT_DIR/agentcore/cdk"
if [ ! -d "$AC_CDK_DIR/node_modules" ]; then
    echo "==> Installing agentcore CDK app deps (one-time)..."
    (cd "$AC_CDK_DIR" && npm install --silent)
fi

# ── 4. Deploy ─────────────────────────────────────────────────────────────
echo "==> agentcore deploy --target $TARGET_NAME"
_deploy_rc=0
(cd "$AC_PROJECT_DIR" && agentcore deploy --target "$TARGET_NAME" --yes --json) \
    || _deploy_rc=$?
# Cleanup agent_shared/ copies regardless of deploy success.
for _a in $ALL_AGENTS; do
    rm -rf "${AGENTS_DIR}/${_a}/agent_shared"
done
if [ "$_deploy_rc" -ne 0 ]; then
    echo "ERROR: agentcore deploy failed (exit $_deploy_rc)" >&2
    exit "$_deploy_rc"
fi

# ── 5. Read ARNs from `agentcore status --json` ───────────────────────────
# The CLI emits a trailing ANSI cursor-show escape (^[[?25h) and possibly
# spinner frames mixed into stdout. Strip ANSI sequences and isolate the
# JSON object before parsing.
echo "==> Reading runtime ARNs from agentcore status"
STATUS_RAW=$(cd "$AC_PROJECT_DIR" && agentcore status --type agent --json)
STATUS_JSON=$(printf '%s' "$STATUS_RAW" | python3 -c "
import re, sys
raw = sys.stdin.read()
# Strip ANSI escape sequences
clean = re.sub(r'\x1b\[[0-9;?]*[a-zA-Z]', '', raw)
# Extract first balanced JSON object
start = clean.find('{')
if start < 0:
    sys.exit('no JSON object found in agentcore status output')
depth = 0
for i, ch in enumerate(clean[start:], start=start):
    if ch == '{':
        depth += 1
    elif ch == '}':
        depth -= 1
        if depth == 0:
            sys.stdout.write(clean[start:i+1])
            break
")
python3 - <<PY > "$ARN_FILE"
import json, sys
status = json.loads('''$STATUS_JSON''')
expected = {
    "design_lead":    "DESIGN_LEAD",
    "race_engineer":  "RACE_ENGINEER",
    "build_insights": "BUILD_INSIGHTS",
}
resources = status.get("resources") or status.get("agents") or []
seen = {}
for r in resources:
    name = r.get("name") or r.get("runtimeName")
    arn = (
        r.get("agentRuntimeArn")
        or r.get("runtimeArn")
        or r.get("arn")
        or r.get("identifier")
        or (r.get("runtime") or {}).get("arn")
    )
    if name in expected and arn:
        seen[expected[name]] = arn
missing = sorted(set(expected.values()) - set(seen))
if missing:
    sys.stderr.write(
        f"ERROR: missing runtime ARNs after deploy for: {missing}\n"
        f"agentcore status payload:\n{json.dumps(status, indent=2)}\n"
    )
    sys.exit(1)
for prefix, arn in seen.items():
    print(f"{prefix}_RUNTIME_ARN={arn}")
PY
while IFS='=' read -r key val; do
    echo "    $key: $val"
done < "$ARN_FILE"

# ── 6. Sync Lambda env vars + IAM (unchanged from previous flow) ──────────
# On a fresh install the Lambdas don't exist yet (CDK runs after this script
# in deploy_all.sh). That's fine — CDK will pick up the ARNs from the env
# vars exported by deploy_all.sh when it deploys. Skip missing Lambdas
# instead of hard-failing.
echo ""
echo "==> Syncing Lambda env vars and IAM policies..."
SYNCED_ROLES=""
for LAMBDA_FUNCTION in $LAMBDA_FUNCTIONS; do
    echo "    --- $LAMBDA_FUNCTION ---"

    _get_rc=0
    CURRENT_ENV=$(aws lambda get-function-configuration \
        --function-name "$LAMBDA_FUNCTION" \
        --region "$REGION" \
        --query "Environment.Variables" \
        --output json 2>/dev/null) || _get_rc=$?
    if [ "$_get_rc" -ne 0 ]; then
        echo "    Lambda not deployed yet — skipping (CDK will pick up ARNs from env)."
        continue
    fi

    UPDATED_ENV=$(python3 -c "
import json, sys
env = json.loads('''$CURRENT_ENV''')
arns = {}
with open('$ARN_FILE') as f:
    for line in f:
        k, v = line.strip().split('=', 1)
        arns[k] = v
changed = False
for k, v in arns.items():
    if env.get(k, '') != v:
        env[k] = v
        changed = True
print(json.dumps({'changed': changed, 'env': env}))
")

    CHANGED=$(echo "$UPDATED_ENV" | python3 -c "import json,sys; print(json.load(sys.stdin)['changed'])")
    if [ "$CHANGED" = "True" ]; then
        NEW_ENV=$(echo "$UPDATED_ENV" | python3 -c "import json,sys; print(json.dumps(json.load(sys.stdin)['env']))")
        aws lambda update-function-configuration \
            --function-name "$LAMBDA_FUNCTION" \
            --region "$REGION" \
            --environment "{\"Variables\": $NEW_ENV}" \
            --output text --query "FunctionName" > /dev/null
        echo "    Env vars updated."
    else
        echo "    Env vars already correct."
    fi

    # IAM inline policy — scope bedrock-agentcore:InvokeAgentRuntime to the
    # three runtime ARNs only (no Resource: "*").
    ROLE_ARN=$(aws lambda get-function-configuration \
        --function-name "$LAMBDA_FUNCTION" \
        --region "$REGION" \
        --query "Role" \
        --output text)
    ROLE_NAME="${ROLE_ARN##*/}"

    if echo "$SYNCED_ROLES" | grep -qw "$ROLE_NAME"; then
        echo "    IAM already synced for $ROLE_NAME (shared role)."
    else
        RESOURCES=$(python3 -c "
import json
arns = []
with open('$ARN_FILE') as f:
    for line in f:
        k, v = line.strip().split('=', 1)
        arns.append(v)
        arns.append(v + '/*')
print(json.dumps(arns))
")
        aws iam put-role-policy \
            --role-name "$ROLE_NAME" \
            --policy-name "AgentCoreInvokeAgents" \
            --policy-document "{
                \"Version\": \"2012-10-17\",
                \"Statement\": [{
                    \"Effect\": \"Allow\",
                    \"Action\": \"bedrock-agentcore:InvokeAgentRuntime\",
                    \"Resource\": $RESOURCES
                }]
            }"
        echo "    IAM policy synced for $ROLE_NAME"
        SYNCED_ROLES="$SYNCED_ROLES $ROLE_NAME"
    fi
done

echo ""
echo "==> Agent deploy complete."
while IFS='=' read -r key val; do
    echo "    $key: $val"
done < "$ARN_FILE"
echo "    Lambdas: $LAMBDA_FUNCTIONS -> synced"
