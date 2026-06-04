#!/usr/bin/env bash
set -euo pipefail

# Load-test parallel builds — validate the deployed instance can support a target
# number of simultaneous builds. Spreads N builds evenly over a 60-second window
# across the seeded teams (max 2 per team), then reports per-build status, success
# rate, and latency (p50/p95/max) with a PASS/FAIL verdict.
#
# This only touches normal build state and never auto-resets. Restore a clean
# slate afterwards with ./scripts/reset_game.sh.
#
# Usage: ./scripts/load_test.sh <N> [--timeout <s>] [--success-threshold <pct>]
#          [--max-per-team <n>] [--profile <name>]
#   <N>                  Number of parallel builds (required)
#   --timeout <s>        Per-build timeout in seconds (default: 600)
#   --success-threshold  Required success rate %% (default: 100)
#   --max-per-team <n>   Max concurrent builds per team (default: 2)
#   --profile <name>     AWS CLI profile (default: AWS_PROFILE env var, or default chain)

AWS_PROFILE_NAME=""
PASSTHROUGH_ARGS=()
while [[ $# -gt 0 ]]; do
    case "$1" in
        --profile) AWS_PROFILE_NAME="$2"; shift 2 ;;
        *)         PASSTHROUGH_ARGS+=("$1"); shift ;;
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

# Preflight: the script needs boto3 on the active python3 (same requirement as
# seed_teams.py). Fail with a clear message rather than a deep import traceback.
if ! python3 -c "import boto3" 2>/dev/null; then
    echo "ERROR: boto3 is not available to '$(command -v python3)'." >&2
    echo "Install it (e.g. 'python3 -m pip install boto3') or run with a python3 that has it." >&2
    exit 1
fi

exec python3 "$(dirname "$0")/load_test.py" "${PASSTHROUGH_ARGS[@]}"
