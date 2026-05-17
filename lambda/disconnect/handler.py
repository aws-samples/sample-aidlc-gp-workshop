"""$disconnect route handler — clean up member, lock, and connection items."""

import logging
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.db import (
    get_connection_info,
    remove_member,
    get_lock,
    release_lock,
    lower_hand,
    grant_next_in_queue,
)

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def handler(event, context):
    connection_id = event["requestContext"]["connectionId"]
    logger.info("WebSocket disconnected: %s", connection_id)

    conn_info = get_connection_info(connection_id)
    if not conn_info:
        return {"statusCode": 200, "body": "OK"}

    team_id = conn_info["team_id"]
    nickname = conn_info["nickname"]

    lock = get_lock(team_id)
    if lock and lock.get("nickname") == nickname:
        release_lock(team_id, nickname)
        grant_next_in_queue(team_id)

    lower_hand(team_id, nickname)
    remove_member(team_id, nickname)

    logger.info("Cleaned up member %s from team %s", nickname, team_id)
    return {"statusCode": 200, "body": "Disconnected"}
