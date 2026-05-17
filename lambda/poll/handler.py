"""HTTP GET /teams/{team_id}/messages — poll for new messages, lock state, queue."""

import json
import logging
import os
import sys

import boto3

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.i18n import get_locale
from shared.strings import t
from shared.db import (
    get_team_meta,
    get_team_meta_consistent,
    get_team_members,
    get_messages_since,
    get_message_count,
    get_lock,
    acquire_lock,
    get_queue,
    get_generations,
    update_team_meta,
    put_message,
    get_game_config,
    DecimalEncoder,
)

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

PROCESS_FUNCTION_NAME = os.environ.get("PROCESS_FUNCTION_NAME", "")
KICKOFF_SPEC_SENTINEL = "__KICKOFF_SPEC__"

_lambda_client = None


def _get_lambda_client():
    global _lambda_client
    if _lambda_client is None:
        _lambda_client = boto3.client("lambda", region_name=os.environ.get("AWS_REGION", "us-west-2"))
    return _lambda_client



def handler(event, context):
    locale = get_locale(event)
    path_params = event.get("pathParameters", {}) or {}
    team_id = path_params.get("team_id", "")
    method = event.get("requestContext", {}).get("http", {}).get("method", "GET")

    # POST = start product discovery
    if method == "POST":
        return _handle_reveal_design(team_id, locale)

    qs = event.get("queryStringParameters", {}) or {}
    since = qs.get("since", "")

    if not team_id:
        return _response(400, {"error": t("team_id_required", locale)})

    # Consistent read ensures multi-user transitions (e.g. modify-spec unlock)
    # are visible immediately rather than delayed by eventual consistency.
    meta = get_team_meta_consistent(team_id)
    if not meta:
        return _response(404, {"error": t("team_not_found", locale, team_id=team_id)})

    # Programmatic welcome — store single intro message
    if (
        not meta.get("welcome_triggered")
        and meta.get("phase") == "formation_lap"
        and get_message_count(team_id) == 0
    ):
        try:
            team_name = meta.get("team_name", team_id)
            update_team_meta(team_id, {"welcome_triggered": True})
            put_message(team_id, "assistant", t("welcome_message", locale, team_name=team_name))
            logger.info("Stored programmatic welcome for team %s", team_id)
        except Exception:
            logger.exception("Failed to store welcome for team %s", team_id)

    messages = get_messages_since(team_id, since)
    lock = get_lock(team_id)
    queue = get_queue(team_id)
    members = get_team_members(team_id)

    # Solo player: auto-acquire/renew lock so they never need to raise hand
    if len(members) == 1 and not lock:
        solo_nick = members[0]["sk"].replace("MEMBER#", "")
        if acquire_lock(team_id, solo_nick):
            lock = get_lock(team_id)
            logger.info("Auto-renewed floor for solo member '%s' in team '%s'", solo_nick, team_id)

    prd_locked = bool(meta.get("prd_locked", False))
    raw_gens = get_generations(team_id)
    generations = _serialize_generations(raw_gens) if prd_locked else []

    # Fail-open: a transient config read error must NOT kick everyone to a pause screen.
    try:
        game_locked = bool(get_game_config().get("game_locked", False))
    except Exception:
        logger.exception("Failed to read game config for poll; defaulting game_locked=False")
        game_locked = False

    return _response(200, {
        "messages": [
            {
                "sk": m["sk"],
                "role": m["role"],
                "content": m["content"],
                "sender_nickname": m.get("sender_nickname", ""),
                "timestamp": m.get("timestamp", ""),
            }
            for m in messages
        ],
        "lock": {
            "nickname": lock["nickname"],
            "expires_at": lock.get("expires_at", 0),
        } if lock else None,
        "queue": [q.get("nickname", "") for q in queue],
        "phase": meta.get("phase", "formation_lap"),
        "prd_sections_complete": meta.get("prd_sections_complete", 0),
        "spec_current_step": int(meta.get("spec_current_step", 0)),
        "spec_decisions": json.loads(meta.get("spec_decisions", "[]") or "[]"),
        "members": [m["sk"].replace("MEMBER#", "") for m in members],
        "reset_epoch": meta.get("reset_epoch", 0),
        "spec_started": meta.get("design_revealed", False),
        "prd_locked": prd_locked,
        "prd_ready": bool(meta.get("prd_content", "")),
        "token_budget": int(meta.get("token_budget", 50000)),
        "token_penalty": bool(meta.get("token_penalty", False)),
        "generations": generations,
        "build_insights_summary": _build_insights_summary(raw_gens),
        "game_locked": game_locked,
    })


def _serialize_generations(items: list[dict]) -> list[dict]:
    """Return last 5 generations, newest first. Include build_events only for running gens."""
    sorted_items = sorted(items, key=lambda x: x.get("sk", ""), reverse=True)[:5]
    result = []
    for g in sorted_items:
        entry = {
            "sk": g.get("sk", ""),
            "version": int(g.get("version", 0)),
            "status": g.get("status", "running"),
            "tokens_used": int(g.get("tokens_used", 0)),
            "started_at": g.get("started_at", ""),
            "completed_at": g.get("completed_at", ""),
            "summary": g.get("summary", ""),
            "error": g.get("error", ""),
        }
        if g.get("approach"):
            entry["approach"] = g["approach"]
        # Always include build_events and current_output — used by running
        # builds (live narration) and completed builds (Build Log, Build Q&A).
        entry["build_events"] = g.get("build_events", [])
        entry["current_output"] = g.get("current_output", "")
        if entry["status"] == "running":
            entry["tokens_estimated"] = int(g.get("tokens_estimated", 0))
        elif entry["status"] == "complete":
            entry["response"] = g.get("response", "")
            if "total_race_time_s" in g:
                entry["total_race_time_s"] = float(g["total_race_time_s"])
            if "dnf_count" in g:
                entry["dnf_count"] = int(g["dnf_count"])
            # Include file_write events so the UI can show generated code
            all_events = g.get("build_events", [])
            entry["code_files"] = [
                {"path": e.get("path", ""), "content": e.get("content", ""), "line_count": int(e.get("line_count", 0))}
                for e in all_events
                if e.get("event_type") == "file_write" and e.get("content")
            ]
            if g.get("build_insights"):
                entry["build_insights"] = g["build_insights"]
        result.append(entry)
    return result


def _build_insights_summary(items: list[dict]) -> list[dict]:
    """Lightweight extraction of build insights for the spec phase decision panel.

    Always available regardless of prd_locked — returns version-sorted list of
    {sk, version, build_insights} for complete builds that have cached insights.
    """
    return sorted(
        [
            {"sk": g["sk"], "version": int(g.get("version", 0)), "build_insights": g["build_insights"]}
            for g in items
            if g.get("status") == "complete" and g.get("build_insights")
        ],
        key=lambda x: x["version"],
    )


def _handle_reveal_design(team_id: str, locale: str = "en") -> dict:
    if not team_id:
        return _response(400, {"error": t("team_id_required", locale)})
    meta = get_team_meta(team_id)
    if not meta:
        return _response(404, {"error": t("team_not_found", locale, team_id=team_id)})

    already_started = bool(meta.get("design_revealed"))
    update_team_meta(team_id, {"design_revealed": True, "phase": "product_discovery"})

    # Async-invoke message_process with kickoff sentinel (skip if already started
    # to avoid duplicate agent kickoff when a second user clicks "Start")
    if PROCESS_FUNCTION_NAME and not already_started:
        try:
            _get_lambda_client().invoke(
                FunctionName=PROCESS_FUNCTION_NAME,
                InvocationType="Event",
                Payload=json.dumps({
                    "team_id": team_id,
                    "message": KICKOFF_SPEC_SENTINEL,
                    "nickname": "__system__",
                }),
            )
            logger.info("Triggered spec kickoff for team %s", team_id)
        except Exception:
            logger.exception("Failed to trigger spec kickoff for team %s", team_id)

    return _response(200, {"status": "revealed"})


def _response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type",
        },
        "body": json.dumps(body, cls=DecimalEncoder),
    }
