"""WebSocket 'join' action — validate team exists, nickname available, create member."""

import json
import logging
import sys
import os

import boto3

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.strings import t
from shared.db import get_team_meta, add_member, get_team_members, acquire_lock, get_lock, get_game_config

_cw = boto3.client("cloudwatch", region_name=os.environ.get("AWS_REGION", "us-west-2"))

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def _deduplicate_nickname(team_id: str, nickname: str, connection_id: str) -> str:
    """If nickname is already taken by a different active connection, append a number."""
    members = get_team_members(team_id)
    taken = {m["sk"].replace("MEMBER#", "") for m in members if m.get("connection_id") != connection_id}
    if nickname not in taken:
        return nickname
    for i in range(2, 100):
        candidate = f"{nickname}{i}"
        if candidate not in taken:
            return candidate
    return f"{nickname}{connection_id[:4]}"


def handler(event, context):
    connection_id = event["requestContext"]["connectionId"]
    body = json.loads(event.get("body", "{}"))

    team_id = body.get("team_id", "").strip().lower()
    nickname = body.get("nickname", "").strip()
    locale = body.get("locale", "en")

    # Admin gate: block joins when game is locked
    config = get_game_config()
    if config.get("game_locked"):
        return {"statusCode": 403, "body": json.dumps({"error": "game_locked", "message": t("game_locked", locale)})}

    if not team_id or not nickname:
        return {"statusCode": 400, "body": json.dumps({"error": t("nickname_required", locale)})}

    if len(nickname) > 30:
        return {"statusCode": 400, "body": json.dumps({"error": t("nickname_too_long", locale)})}

    meta = get_team_meta(team_id)
    if not meta:
        return {"statusCode": 400, "body": json.dumps({"error": t("team_not_found", locale, team_id=team_id)})}

    # Deduplicate nicknames: if another *active* connection holds this name,
    # append a number suffix (e.g. "test" → "test2", "test3").
    nickname = _deduplicate_nickname(team_id, nickname, connection_id)

    add_member(team_id, nickname, connection_id)

    # Auto-grant floor if this is the only member
    members = get_team_members(team_id)
    if len(members) == 1 and not get_lock(team_id):
        acquire_lock(team_id, nickname)
        logger.info("Auto-granted floor to solo member '%s' in team '%s'", nickname, team_id)

    logger.info("Member '%s' joined team '%s' (conn=%s)", nickname, team_id, connection_id)

    # Push the (possibly deduped) nickname back to the client
    domain = event["requestContext"]["domainName"]
    stage = event["requestContext"]["stage"]
    apigw = boto3.client(
        "apigatewaymanagementapi",
        endpoint_url=f"https://{domain}/{stage}",
        region_name=os.environ.get("AWS_REGION", "us-west-2"),
    )
    try:
        apigw.post_to_connection(
            ConnectionId=connection_id,
            Data=json.dumps({"action": "joined", "nickname": nickname}).encode(),
        )
    except Exception:
        logger.warning("Failed to push joined response to %s", connection_id, exc_info=True)

    try:
        _cw.put_metric_data(
            Namespace=os.environ.get("CW_NAMESPACE", "GPGame"),
            MetricData=[{
                "MetricName": "TeamJoin",
                "Dimensions": [{"Name": "TeamId", "Value": team_id}],
                "Value": 1,
                "Unit": "Count",
            }],
        )
    except Exception:
        logger.warning("Failed to emit TeamJoin metric", exc_info=True)

    return {
        "statusCode": 200,
        "body": json.dumps({
            "action": "joined",
            "team_id": team_id,
            "team_name": meta.get("team_name", team_id),
            "nickname": nickname,
        }),
    }
