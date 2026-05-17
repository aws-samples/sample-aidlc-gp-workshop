"""POST /teams/{team_id}/buy-tokens — purchase 25K extra tokens with a championship points penalty."""

import json
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.db import get_team_meta, update_team_meta

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

TOKEN_TOP_UP = 25_000
PENALTY_POINTS = 5  # championship points deducted per purchase


def handler(event, context):
    team_id = (event.get("pathParameters") or {}).get("team_id", "")
    if not team_id:
        return _response(400, {"error": "team_id required"})

    meta = get_team_meta(team_id)
    if not meta:
        return _response(404, {"error": f"Team '{team_id}' not found"})

    current_budget = int(meta.get("token_budget", 0))
    new_budget = current_budget + TOKEN_TOP_UP
    purchases = int(meta.get("token_purchases", 0)) + 1

    update_team_meta(team_id, {
        "token_budget": new_budget,
        "token_penalty": True,
        "token_purchases": purchases,
    })

    logger.info(
        "Team %s purchased %d extra tokens (purchase #%d, penalty: -%d pts). Budget: %d -> %d",
        team_id, TOKEN_TOP_UP, purchases, PENALTY_POINTS * purchases, current_budget, new_budget,
    )

    return _response(200, {
        "status": "purchased",
        "token_budget": new_budget,
        "penalty_points": PENALTY_POINTS * purchases,
        "purchases": purchases,
    })


def _response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type",
        },
        "body": json.dumps(body),
    }
