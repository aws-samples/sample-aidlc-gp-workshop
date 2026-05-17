#!/usr/bin/env bash
set -euo pipefail

# Reset all application data (teams, messages, builds, progress, all-time records) via Lambda.
# Run from your laptop — requires AWS CLI with valid credentials.
#
# Usage: ./scripts/reset_game.sh [--profile <name>] [--stack <variant>]
#   --profile <name>   AWS CLI profile (default: AWS_PROFILE env var, or default credential chain)
#   --stack <variant>  Stack variant (e.g. "v4"). Targets gp-game-<variant>-reset-game Lambda.

AWS_PROFILE_NAME=""
STACK_VARIANT=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --profile) AWS_PROFILE_NAME="$2"; shift 2 ;;
        --stack)   STACK_VARIANT="$2"; shift 2 ;;
        *)         echo "Unknown arg: $1"; echo "Usage: $0 [--profile <name>] [--stack <variant>]"; exit 1 ;;
    esac
done

# Profile resolution: --profile > AWS_PROFILE env var > default credential chain
if [ -z "$AWS_PROFILE_NAME" ] && [ -n "${AWS_PROFILE:-}" ]; then
    AWS_PROFILE_NAME="$AWS_PROFILE"
fi
if [ -n "$AWS_PROFILE_NAME" ]; then
    export AWS_PROFILE="$AWS_PROFILE_NAME"
fi
unset AWS_DEFAULT_PROFILE 2>/dev/null || true

if [ -n "$STACK_VARIANT" ]; then
    LAMBDA_PREFIX="gp-game-${STACK_VARIANT}"
else
    LAMBDA_PREFIX="${LAMBDA_PREFIX:-gp-game}"
fi
FUNCTION_NAME="${LAMBDA_PREFIX}-reset-game"
REGION="us-west-2"

echo "=== GP Game — Reset Application Data ==="
echo "Profile:  ${AWS_PROFILE_NAME:-<default credential chain>}"
echo "Function: $FUNCTION_NAME"
echo "This will clear ALL teams, messages, builds, progress, and all-time records."
echo ""
read -p "Are you sure? Type 'yes' to confirm: " confirm
if [[ "$confirm" != "yes" ]]; then
  echo "Aborted."
  exit 0
fi

echo "Invoking ${FUNCTION_NAME}..."
response=$(aws lambda invoke \
  --function-name "$FUNCTION_NAME" \
  --region "$REGION" \
  --cli-read-timeout 120 \
  --payload '{}' \
  /dev/stdout 2>/dev/null)

echo "$response" | python3 -c "
import sys, json
raw = sys.stdin.read()
try:
    body = json.loads(raw.split('{\"StatusCode\"')[0])
    payload = json.loads(body.get('body', '{}'))
    print(f\"Reset complete: {payload.get('teams_reset', 0)} teams reset, {payload.get('alltime_deleted', 0)} all-time records deleted.\")
except Exception:
    print(raw)
"

echo "=== Done ==="
