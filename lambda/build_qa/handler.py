"""POST /teams/{team_id}/build-qa — answer questions about a specific build."""

import json
import logging
import os
import sys

import boto3

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.db import DecimalEncoder

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

BEDROCK_MODEL_ID = os.environ.get("BEDROCK_MODEL_ID", "us.anthropic.claude-sonnet-4-6")
_bedrock = None


def _get_bedrock():
    global _bedrock
    if _bedrock is None:
        _bedrock = boto3.client(
            "bedrock-runtime",
            region_name=os.environ.get("AWS_REGION", "us-west-2"),
        )
    return _bedrock


_SYSTEM_PROMPT = """\
You are a Race Engineer assistant for a Grand Prix AI Strategy Game. You answer questions about a specific build — the code that was written, the strategy decisions, race results, errors encountered, and iterations made.

Rules:
- Answer concisely and directly based on the build context provided.
- If the build context doesn't contain enough information to answer, say so.
- Use plain English. Reference specific files, test results, or race outcomes when relevant.
- Do NOT ask the user questions back or try to gather requirements.
- Do NOT suggest code changes or offer to write code.
- Format with markdown where helpful (bold for emphasis, bullet lists for multiple points).
- Max 200 words per answer.
"""


def handler(event, context):
    team_id = (event.get("pathParameters") or {}).get("team_id", "")
    if not team_id:
        return _response(400, {"error": "team_id required"})

    body = {}
    if event.get("body"):
        try:
            body = json.loads(event["body"])
        except (json.JSONDecodeError, TypeError):
            pass

    message = body.get("message", "").strip()
    if not message:
        return _response(400, {"error": "message required"})

    if len(message) > 10_000:
        return _response(400, {"error": "Message too long"})

    logger.info("Build Q&A for team=%s, message_len=%d", team_id, len(message))

    try:
        bedrock = _get_bedrock()
        resp = bedrock.invoke_model(
            modelId=BEDROCK_MODEL_ID,
            body=json.dumps({
                "anthropic_version": "bedrock-2023-05-31",
                "max_tokens": 1024,
                "system": _SYSTEM_PROMPT,
                "messages": [{"role": "user", "content": message}],
            }),
        )
        result = json.loads(resp["body"].read())
        text_parts = [
            block["text"]
            for block in result.get("content", [])
            if block.get("type") == "text"
        ]
        answer = "".join(text_parts) or "No response generated."
        from shared.guardrail import apply_guardrail
        blocked, answer = apply_guardrail(answer, source="OUTPUT")
        if blocked:
            logger.warning("Output guardrail blocked build-QA answer for team %s", team_id)
        logger.info("Build Q&A response: %d chars", len(answer))
        return _response(200, {"answer": answer})

    except Exception as exc:
        logger.exception("Bedrock invocation failed")
        return _response(500, {"error": f"Build Q&A failed: {str(exc)[:200]}"})


def _response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type",
        },
        "body": json.dumps(body, cls=DecimalEncoder),
    }
