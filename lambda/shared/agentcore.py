"""AgentCore invocation and SSE stream parsing for Lambda."""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Callable

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

AWS_REGION = os.environ.get("AWS_REGION", "us-west-2")

# Per-agent runtime ARNs
_DESIGN_LEAD_ARN = os.environ.get("DESIGN_LEAD_RUNTIME_ARN", "")
_RACE_ENGINEER_ARN = os.environ.get("RACE_ENGINEER_RUNTIME_ARN", "")
_BUILD_INSIGHTS_ARN = os.environ.get("BUILD_INSIGHTS_RUNTIME_ARN", "")

_RUNTIME_ARNS = {
    "design-lead": _DESIGN_LEAD_ARN,
    "race-engineer": _RACE_ENGINEER_ARN,
    "build-insights": _BUILD_INSIGHTS_ARN,
    "build-qa": _BUILD_INSIGHTS_ARN,  # same runtime as build-insights
}

if not any([_DESIGN_LEAD_ARN, _RACE_ENGINEER_ARN, _BUILD_INSIGHTS_ARN]):
    logger.warning("No runtime ARN env vars set — AgentCore calls will fail")

_client = None

# AgentCore streams SSE — the agent may take minutes before the first chunk
# (cold start + Claude SDK init + code interpreter setup).
_AGENTCORE_CONFIG = Config(
    read_timeout=600,
    retries={"max_attempts": 0},
)

# Retry settings for throttle errors (InvokeAgentRuntime 25 req/min/agent quota)
_MAX_RETRIES = 3
_RETRY_BASE_DELAY_S = 5  # 5s, 10s, 20s exponential backoff
_RETRYABLE_ERROR_CODES = {"ThrottlingException", "TooManyRequestsException", "ServiceUnavailableException"}


def _get_runtime_arn(agent_type: str) -> str:
    """Get the runtime ARN for the given agent_type.

    Raises RuntimeError if no ARN is configured.
    """
    arn = _RUNTIME_ARNS.get(agent_type, "")
    if not arn:
        raise RuntimeError(f"No runtime ARN configured for agent_type={agent_type}")
    return arn


def _get_client():
    global _client
    if _client is None:
        _client = boto3.client("bedrock-agentcore", region_name=AWS_REGION, config=_AGENTCORE_CONFIG)
    return _client


def _process_sse_line(line: str, full_text: str, on_build_event: Callable | None) -> str:
    """Process a single SSE data line. Returns updated full_text."""
    line = line.strip()
    if not line.startswith("data: "):
        return full_text
    try:
        event = json.loads(line[6:])
    except json.JSONDecodeError:
        return full_text

    etype = event.get("type", "")
    if etype == "response_delta":
        chunk = event.get("content", "")
        if chunk:
            full_text += chunk
    elif etype == "response":
        content = event.get("content", "")
        if content:
            full_text = content
    elif etype == "build_event":
        logger.info("SSE build_event: %s", json.dumps(event)[:200])
        if on_build_event:
            on_build_event(event)
    elif "error" in event:
        err = event.get("error", "Unknown agent error")
        raise RuntimeError(f"AgentCore error: {err}")

    # Log non-delta event types for debugging
    if etype and etype not in ("response_delta", "response_complete"):
        logger.info("SSE event type=%s", etype)

    return full_text


def invoke_agent(
    message: str,
    team_name: str,
    session_id: str,
    agent_type: str = "design-lead",
    on_build_event: Callable | None = None,
    locale: str = "en",
) -> tuple[str, int]:
    """Invoke AgentCore and return (full_text, tokens_used).

    Parses the SSE stream, collecting response_delta and response events.
    Token count is estimated from response length if not available from metadata.

    If on_build_event is provided, it will be called for each build_event SSE.
    """
    client = _get_client()
    runtime_arn = _get_runtime_arn(agent_type)

    payload = json.dumps({
        "message": message,
        "team_name": team_name,
        "agent_type": agent_type,
        "locale": locale,
    })

    logger.info("Invoking AgentCore: session=%s agent_type=%s message=%s", session_id[:30], agent_type, message[:80])

    for attempt in range(_MAX_RETRIES + 1):
        try:
            response = client.invoke_agent_runtime(
                agentRuntimeArn=runtime_arn,
                payload=payload,
                qualifier="DEFAULT",
                runtimeSessionId=session_id,
            )
            break
        except ClientError as exc:
            error_code = exc.response.get("Error", {}).get("Code", "")
            if error_code in _RETRYABLE_ERROR_CODES and attempt < _MAX_RETRIES:
                delay = _RETRY_BASE_DELAY_S * (2 ** attempt)
                logger.warning(
                    "AgentCore throttled (attempt %d/%d, code=%s) — retrying in %ds",
                    attempt + 1, _MAX_RETRIES + 1, error_code, delay,
                )
                time.sleep(delay)
                continue
            raise

    body = response.get("response")
    full_text = ""
    buffer = ""
    byte_buffer = b""

    chunk_count = 0
    for raw_chunk in body.iter_chunks(chunk_size=4096):
        chunk_count += 1
        if chunk_count <= 5:
            preview = raw_chunk[:200] if isinstance(raw_chunk, bytes) else str(raw_chunk)[:200]
            logger.info("SSE chunk #%d (%d bytes): %s", chunk_count, len(raw_chunk), preview)
        if isinstance(raw_chunk, bytes):
            byte_buffer += raw_chunk
            text = byte_buffer.decode("utf-8", errors="ignore")
            try:
                byte_buffer.decode("utf-8")
                byte_buffer = b""
            except UnicodeDecodeError:
                for i in range(1, 4):
                    try:
                        text = byte_buffer[:-i].decode("utf-8")
                        byte_buffer = byte_buffer[-i:]
                        break
                    except UnicodeDecodeError:
                        continue
                else:
                    byte_buffer = b""
        else:
            text = raw_chunk
        buffer += text

        while "\n" in buffer:
            line, buffer = buffer.split("\n", 1)
            full_text = _process_sse_line(line, full_text, on_build_event)

    # Process remaining buffer
    for line in buffer.strip().splitlines():
        full_text = _process_sse_line(line, full_text, on_build_event)

    # Estimate tokens from response text — this path doesn't have access to
    # system prompt or tool I/O sizes, so use a conservative multiplier.
    # The agent runtime now yields estimated_tokens in the response event;
    # the streaming path (stream_build) uses that. This async path is a fallback.
    tokens_used = int(len(full_text) / 3.5) + 1_000

    # Try to read usage from response metadata if available
    usage = response.get("ResponseMetadata", {}).get("usage", {})
    if usage.get("totalTokens"):
        tokens_used = usage["totalTokens"]

    logger.info("AgentCore response: %d chars, ~%d tokens", len(full_text), tokens_used)
    return full_text, tokens_used
