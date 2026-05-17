"""Reset a team: clears messages, members, lock, queue. Resets META."""

import json
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.db import get_team_meta, reset_team


def handler(event, context):
    team_id = event.get("pathParameters", {}).get("team_id", "")
    if not team_id:
        return {
            "statusCode": 400,
            "headers": {"Content-Type": "application/json", "Access-Control-Allow-Origin": "*"},
            "body": json.dumps({"error": "Missing team_id"}),
        }

    meta = get_team_meta(team_id)
    if not meta:
        return {
            "statusCode": 404,
            "headers": {"Content-Type": "application/json", "Access-Control-Allow-Origin": "*"},
            "body": json.dumps({"error": f"Team '{team_id}' not found"}),
        }

    reset_team(team_id)

    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json", "Access-Control-Allow-Origin": "*"},
        "body": json.dumps({"status": "reset", "team_id": team_id}),
    }
