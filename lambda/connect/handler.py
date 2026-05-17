"""$connect route handler — log and allow connection."""

import logging

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def handler(event, context):
    connection_id = event["requestContext"]["connectionId"]
    logger.info("WebSocket connected: %s", connection_id)
    return {"statusCode": 200, "body": "Connected"}
