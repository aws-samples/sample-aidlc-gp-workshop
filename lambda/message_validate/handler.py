"""WebSocket 'sendMessage' action — validate lock, store message, async-invoke process."""

import json
import logging
import os
import sys

import boto3

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.db import get_connection_info, get_lock, put_message

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

PROCESS_FUNCTION_NAME = os.environ.get("PROCESS_FUNCTION_NAME", "")
GUARDRAIL_ID = os.environ.get("GUARDRAIL_ID", "")
GUARDRAIL_VERSION = os.environ.get("GUARDRAIL_VERSION", "")

_lambda_client = None
_bedrock_runtime_client = None


def _get_lambda_client():
    global _lambda_client
    if _lambda_client is None:
        _lambda_client = boto3.client("lambda", region_name=os.environ.get("AWS_REGION", "us-west-2"))
    return _lambda_client


def _get_bedrock_runtime_client():
    global _bedrock_runtime_client
    if _bedrock_runtime_client is None:
        _bedrock_runtime_client = boto3.client("bedrock-runtime", region_name=os.environ.get("AWS_REGION", "us-west-2"))
    return _bedrock_runtime_client


def handler(event, context):
    connection_id = event["requestContext"]["connectionId"]
    body = json.loads(event.get("body", "{}"))
    message = body.get("message", "").strip()

    if not message:
        return {"statusCode": 400, "body": json.dumps({"error": "Empty message"})}

    if len(message) > 10000:
        return {"statusCode": 400, "body": json.dumps({"error": "Message too long (max 10000 chars)"})}

    conn_info = get_connection_info(connection_id)
    if not conn_info:
        return {"statusCode": 400, "body": json.dumps({"error": "Not joined to a team. Send 'join' first."})}

    team_id = conn_info["team_id"]
    nickname = conn_info["nickname"]

    lock = get_lock(team_id)
    if not lock or lock.get("nickname") != nickname:
        return {"statusCode": 403, "body": json.dumps({"error": "You don't hold the floor. Raise your hand first."})}

    if GUARDRAIL_ID and GUARDRAIL_VERSION:
        try:
            gr_response = _get_bedrock_runtime_client().apply_guardrail(
                guardrailIdentifier=GUARDRAIL_ID,
                guardrailVersion=GUARDRAIL_VERSION,
                source="INPUT",
                content=[{"text": {"text": message}}],
            )
            if gr_response.get("action") == "GUARDRAIL_INTERVENED":
                blocked_msg = gr_response.get("outputs", [{}])[0].get("text", "Message blocked by content policy.")
                logger.warning("Guardrail blocked message from %s in team %s", nickname, team_id)
                return {"statusCode": 400, "body": json.dumps({"error": blocked_msg})}
        except Exception:
            logger.exception("Guardrail check failed — rejecting message (fail-closed)")
            return {"statusCode": 503, "body": json.dumps({"error": "Content check temporarily unavailable. Please try again."})}

    put_message(team_id, "user", message, sender_nickname=nickname)

    if PROCESS_FUNCTION_NAME:
        _get_lambda_client().invoke(
            FunctionName=PROCESS_FUNCTION_NAME,
            InvocationType="Event",
            Payload=json.dumps({
                "team_id": team_id,
                "message": message,
                "nickname": nickname,
            }),
        )

    return {"statusCode": 200, "body": json.dumps({"status": "sent"})}
