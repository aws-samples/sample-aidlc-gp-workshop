#!/bin/bash
# Start the GP Game frontend dev server.
# Reads API URLs from frontend/.env (written by deploy.sh).
#
# Usage: ./scripts/start-ui.sh [--profile <name>]
#   --profile <name>  AWS CLI profile (default: AWS_PROFILE env var, or default credential chain)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
FRONTEND_DIR="$PROJECT_ROOT/frontend"
ENV_FILE="$FRONTEND_DIR/.env"

AWS_PROFILE_NAME=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --profile) AWS_PROFILE_NAME="$2"; shift 2 ;;
        *)         echo "Unknown arg: $1"; echo "Usage: $0 [--profile <name>]"; exit 1 ;;
    esac
done

if [ -z "$AWS_PROFILE_NAME" ] && [ -n "${AWS_PROFILE:-}" ]; then
    AWS_PROFILE_NAME="$AWS_PROFILE"
fi
if [ -n "$AWS_PROFILE_NAME" ]; then
    export AWS_PROFILE="$AWS_PROFILE_NAME"
fi
unset AWS_DEFAULT_PROFILE 2>/dev/null || true

# If .env doesn't exist, pull URLs from the deployed stack
if [ ! -f "$ENV_FILE" ]; then
    echo "No frontend/.env found — reading from CloudFormation stack outputs..."
    WS_URL=$(aws cloudformation describe-stacks \
        --stack-name GPGameStack \
        --region us-west-2 \
        --query 'Stacks[0].Outputs[?OutputKey==`WsUrl`].OutputValue' \
        --output text 2>/dev/null || true)
    HTTP_URL=$(aws cloudformation describe-stacks \
        --stack-name GPGameStack \
        --region us-west-2 \
        --query 'Stacks[0].Outputs[?OutputKey==`HttpUrl`].OutputValue' \
        --output text 2>/dev/null || true)

    if [ -z "$WS_URL" ] || [ -z "$HTTP_URL" ]; then
        echo "ERROR: Could not read stack outputs. Deploy first: ./scripts/deploy.sh"
        exit 1
    fi

    cat > "$ENV_FILE" <<EOF
VITE_WS_URL=$WS_URL
VITE_API_URL=$HTTP_URL
EOF
    echo "Created $ENV_FILE"
fi

echo "=== GP Game UI ==="
grep "^VITE_" "$ENV_FILE" | sed 's/^/  /'
echo ""

cd "$FRONTEND_DIR"
npm run dev
