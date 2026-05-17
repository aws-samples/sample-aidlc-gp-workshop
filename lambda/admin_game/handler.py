"""GET/POST /admin/game-config — admin-only game configuration."""

import json
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.db import get_game_config, set_game_config

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def _is_authenticated(event: dict) -> bool:
    """Check if caller is an authenticated Cognito user (not unauthenticated)."""
    try:
        amr = event["requestContext"]["authorizer"]["iam"]["cognitoIdentity"]["amr"]
        return "authenticated" in amr
    except (KeyError, TypeError):
        return False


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


def handler(event, context):
    method = event.get("requestContext", {}).get("http", {}).get("method", "GET")

    # GET is public — any IAM-authed caller (including unauthenticated Cognito)
    # can read the lock state so the frontend can show lock indicators.
    if method == "GET":
        config = get_game_config()
        return _response(200, config)

    # POST requires admin (authenticated Cognito user)
    if not _is_authenticated(event):
        return _response(403, {"error": "admin_required", "message": "Admin authentication required"})

    if method == "POST":
        body = {}
        if event.get("body"):
            try:
                body = json.loads(event["body"])
            except (json.JSONDecodeError, TypeError):
                return _response(400, {"error": "Invalid JSON body"})

        game_locked = body.get("game_locked")
        leaderboard_locked = body.get("leaderboard_locked")

        if game_locked is not None:
            game_locked = bool(game_locked)
        if leaderboard_locked is not None:
            leaderboard_locked = bool(leaderboard_locked)

        config = set_game_config(game_locked=game_locked, leaderboard_locked=leaderboard_locked)
        logger.info("Game config updated: %s", config)
        return _response(200, config)

    return _response(405, {"error": "Method not allowed"})
