"""HTTP GET /teams — list all teams with member counts + championship points."""

import json
import logging
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.db import _get_table, DecimalEncoder
from shared.championship import compute_championship as _compute_championship
from boto3.dynamodb.conditions import Attr

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def handler(event, context):
    # Single scan for META + MEMBER# items only, skipping large fields like prd_content.
    # This replaces list_teams() (full scan) + N × get_team_members() queries.
    table = _get_table()
    items: list[dict] = []
    kwargs = {
        "FilterExpression": Attr("sk").eq("META") | Attr("sk").begins_with("MEMBER#"),
        "ProjectionExpression": "pk, sk, team_id, team_name, phase, prd_locked, prd_sections_complete, race_results, token_purchases",
    }
    while True:
        resp = table.scan(**kwargs)
        items.extend(resp.get("Items", []))
        if "LastEvaluatedKey" not in resp:
            break
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]

    # Group by team
    meta_by_team: dict[str, dict] = {}
    members_by_team: dict[str, list[str]] = {}
    for item in items:
        pk = item.get("pk", "")
        sk = item.get("sk", "")
        team_id = pk.replace("TEAM#", "")
        if sk == "META":
            meta_by_team[team_id] = item
        elif sk.startswith("MEMBER#"):
            members_by_team.setdefault(team_id, []).append(sk.replace("MEMBER#", ""))

    teams = list(meta_by_team.values())
    championship = _compute_championship(teams)

    result = []
    for team_id, meta in meta_by_team.items():
        members = members_by_team.get(team_id, [])
        champ = championship.get(team_id, {})
        # Derive phase from actual data — stored phase can get out of sync
        stored_phase = meta.get("phase", "formation_lap")
        if meta.get("prd_locked"):
            effective_phase = "build"
        elif int(meta.get("prd_sections_complete", 0)) > 0 or stored_phase == "product_discovery":
            effective_phase = "product_discovery"
        else:
            effective_phase = stored_phase

        result.append({
            "team_id": team_id,
            "team_name": meta.get("team_name", ""),
            "phase": effective_phase,
            "prd_sections_complete": meta.get("prd_sections_complete", 0),
            "member_count": len(members),
            "members": members,
            "championship_points": champ.get("championship_points", 0),
            "token_point_penalty": champ.get("token_point_penalty", 0),
            "races_completed": champ.get("races_completed", 0),
            "race_rankings": champ.get("race_rankings", []),
            "position_counts": champ.get("position_counts", []),
        })

    result.sort(key=lambda t: t["team_name"])

    return {
        "statusCode": 200,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type",
        },
        "body": json.dumps(result, cls=DecimalEncoder),
    }
