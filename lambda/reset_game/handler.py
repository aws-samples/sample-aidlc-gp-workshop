"""POST /reset-game — reset all teams and all-time records to a clean slate."""

import json
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.db import list_teams, reset_team, set_game_config, _get_table
from boto3.dynamodb.conditions import Key

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def _delete_alltime_records():
    """Delete all ALLTIME partition items."""
    table = _get_table()
    deleted = 0
    kwargs = {
        "KeyConditionExpression": Key("pk").eq("ALLTIME"),
        "ProjectionExpression": "pk, sk",
    }
    while True:
        resp = table.query(**kwargs)
        items = resp.get("Items", [])
        with table.batch_writer() as batch:
            for item in items:
                batch.delete_item(Key={"pk": item["pk"], "sk": item["sk"]})
                deleted += 1
        if "LastEvaluatedKey" not in resp:
            break
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
    return deleted


def handler(event, context):
    teams = list_teams()
    reset_count = 0

    for team in teams:
        team_id = team.get("team_id", "")
        if not team_id:
            continue
        try:
            reset_team(team_id)
            reset_count += 1
            logger.info("Reset team: %s", team_id)
        except Exception:
            logger.exception("Failed to reset team: %s", team_id)

    alltime_deleted = _delete_alltime_records()

    # Reset game config flags
    set_game_config(game_locked=False, leaderboard_locked=False)

    logger.info("Game reset complete. %d teams reset, %d all-time records deleted.", reset_count, alltime_deleted)

    return {
        "statusCode": 200,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type",
        },
        "body": json.dumps({
            "status": "game_reset",
            "teams_reset": reset_count,
            "alltime_deleted": alltime_deleted,
        }),
    }
