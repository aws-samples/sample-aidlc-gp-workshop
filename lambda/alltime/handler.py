"""HTTP GET /alltime-leaderboard — all-time leaderboard of completed 24-race runs.

Returns one entry per team — their best run, ranked by fewest DNFs then fastest time.
"""

import json
import logging
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.db import _get_table, DecimalEncoder, get_game_config
from boto3.dynamodb.conditions import Key

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def handler(event, context):
    table = _get_table()

    # Check if leaderboard is frozen
    config = get_game_config()
    lock_cutoff = config.get("leaderboard_locked_at") if config.get("leaderboard_locked") else None

    items: list[dict] = []
    kwargs = {
        "KeyConditionExpression": Key("pk").eq("ALLTIME"),
        "ProjectionExpression": "sk, team_id, team_name, total_time_s, dnf_count, approach, completed_at",
        "ScanIndexForward": True,
    }
    while True:
        resp = table.query(**kwargs)
        items.extend(resp.get("Items", []))
        if "LastEvaluatedKey" not in resp:
            break
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]

    # When leaderboard is locked, only show records completed before the lock time
    if lock_cutoff:
        items = [i for i in items if (i.get("completed_at", "") < lock_cutoff)]

    # Deduplicate: keep only the best per team (fewest DNFs, then fastest time)
    best_by_team: dict[str, dict] = {}
    for item in items:
        team_id = item.get("team_id", "")
        dnfs = int(item.get("dnf_count", 0))
        time_s = float(item.get("total_time_s", 999999))
        existing = best_by_team.get(team_id)
        if not existing:
            best_by_team[team_id] = item
        else:
            ex_dnfs = int(existing.get("dnf_count", 0))
            ex_time = float(existing.get("total_time_s", 999999))
            if (dnfs, time_s) < (ex_dnfs, ex_time):
                best_by_team[team_id] = item

    # Sort by fewest DNFs first, then fastest time
    def _sort_key(x: dict) -> tuple:
        return (int(x.get("dnf_count", 0)), float(x.get("total_time_s", 999999)))

    ranked = sorted(best_by_team.values(), key=_sort_key)

    result = []
    for i, item in enumerate(ranked):
        result.append({
            "rank": i + 1,
            "team_id": item.get("team_id", ""),
            "team_name": item.get("team_name", ""),
            "total_time_s": float(item.get("total_time_s", 0)),
            "dnf_count": int(item.get("dnf_count", 0)),
            "approach": item.get("approach", ""),
            "completed_at": item.get("completed_at", ""),
        })

    return {
        "statusCode": 200,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type",
        },
        "body": json.dumps(result, cls=DecimalEncoder),
    }
