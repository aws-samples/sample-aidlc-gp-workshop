"""Shared agent configuration — constants used across all agent runtimes."""

import os

BEDROCK_MODEL_ID = os.environ.get(
    "BEDROCK_MODEL_ID", "us.anthropic.claude-sonnet-4-6"
)
HAIKU_MODEL_ID = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
AWS_REGION = os.environ.get("AWS_DEFAULT_REGION", "us-west-2")
