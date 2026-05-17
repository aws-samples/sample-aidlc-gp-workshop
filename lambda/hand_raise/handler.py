"""WebSocket 'raiseHand' / 'releaseHand' actions — floor control with takeover."""

import json
import logging
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.db import (
    get_connection_info,
    force_acquire_lock,
    release_lock,
    get_lock,
)

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def handler(event, context):
    connection_id = event["requestContext"]["connectionId"]
    route_key = event["requestContext"]["routeKey"]
    json.loads(event.get("body", "{}"))

    conn_info = get_connection_info(connection_id)
    if not conn_info:
        return {"statusCode": 400, "body": json.dumps({"error": "Not joined to a team"})}

    team_id = conn_info["team_id"]
    nickname = conn_info["nickname"]

    if route_key == "raiseHand":
        return _raise_hand(team_id, nickname)
    elif route_key == "releaseHand":
        return _release_hand(team_id, nickname)
    else:
        return {"statusCode": 400, "body": json.dumps({"error": f"Unknown route: {route_key}"})}


def _raise_hand(team_id: str, nickname: str) -> dict:
    lock = get_lock(team_id)
    if lock and lock.get("nickname") == nickname:
        return {"statusCode": 200, "body": json.dumps({"status": "already_holding"})}

    previous = lock.get("nickname") if lock else None
    force_acquire_lock(team_id, nickname)
    if previous:
        logger.info("%s took over floor from %s in team %s", nickname, previous, team_id)
    else:
        logger.info("%s acquired floor for team %s", nickname, team_id)
    return {"statusCode": 200, "body": json.dumps({"status": "lock_acquired"})}


def _release_hand(team_id: str, nickname: str) -> dict:
    lock = get_lock(team_id)
    if lock and lock.get("nickname") == nickname:
        release_lock(team_id, nickname)
        logger.info("%s released floor for team %s", nickname, team_id)
        return {"statusCode": 200, "body": json.dumps({"status": "released"})}

    return {"statusCode": 200, "body": json.dumps({"status": "not_holding"})}
