"""POST /teams/{team_id}/generate — kick off a build generation."""

import json
import logging
import os
import sys
import uuid

import boto3

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.i18n import get_locale
from shared.strings import t
from shared.db import get_team_meta, get_generation_count, put_generation, DecimalEncoder
from shared.presign import presign_stream_url

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

PROCESS_FUNCTION_NAME = os.environ.get("PROCESS_FUNCTION_NAME", "")

_APPROACH_KEYWORDS = {
    "LLM-based": ["llm", "ai model", "llm-based"],
    "Dynamic Programming": ["dynamic programming", "dp", "shortest-path", "dp solver"],
    "Enumerate & Simulate": ["enumerate", "brute", "enumerate & simulate", "enum & sim"],
    "Heuristic": ["heuristic", "rule-based", "if/then"],
}


def _extract_approaches_from_prd(prd_content: str) -> list[str]:
    """Extract approach(es) from PRD content. Multi-select joins with ' + '."""
    lower = prd_content.lower()
    found = []
    for approach, keywords in _APPROACH_KEYWORDS.items():
        if any(kw in lower for kw in keywords):
            found.append(approach)
    return found if found else ["Heuristic"]

_lambda_client = None


def _get_lambda_client():
    global _lambda_client
    if _lambda_client is None:
        _lambda_client = boto3.client("lambda", region_name=os.environ.get("AWS_REGION", "us-west-2"))
    return _lambda_client


def handler(event, context):
    locale = get_locale(event)
    team_id = (event.get("pathParameters") or {}).get("team_id", "")
    if not team_id:
        return _response(400, {"error": t("team_id_required", locale)})

    meta = get_team_meta(team_id)
    if not meta:
        return _response(404, {"error": t("team_not_found", locale, team_id=team_id)})

    if not meta.get("prd_locked"):
        return _response(400, {"error": t("prd_must_lock", locale)})

    budget = int(meta.get("token_budget", 0))
    if budget <= 0:
        return _response(400, {"error": t("budget_exhausted", locale)})

    # Prevent concurrent builds — atomic lock via conditional write.
    # Two generate calls within 10s will race; the second one loses.
    import time as _time
    from shared.db import _get_table
    from boto3.dynamodb.conditions import Key, Attr
    now_epoch = int(_time.time())
    table = _get_table()
    try:
        table.update_item(
            Key={"pk": f"TEAM#{team_id}", "sk": "META"},
            UpdateExpression="SET build_lock_ts = :now",
            ConditionExpression=Attr("build_lock_ts").not_exists() | Attr("build_lock_ts").lt(now_epoch - 10),
            ExpressionAttributeValues={":now": now_epoch},
        )
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        logger.warning("Duplicate generate call blocked for team %s (build_lock_ts too recent)", team_id)
        return _response(409, {"error": t("build_already_creating", locale)})

    # Also check for running builds (belt-and-suspenders)
    existing = table.query(
        KeyConditionExpression=Key("pk").eq(f"TEAM#{team_id}") & Key("sk").begins_with("GEN#"),
    )
    for item in existing.get("Items", []):
        if item.get("status") == "running":
            return _response(409, {"error": t("build_already_running", locale), "gen_sk": item["sk"]})

    # Parse request body for explicit approach selection
    body = {}
    if event.get("body"):
        try:
            body = json.loads(event["body"])
        except (json.JSONDecodeError, TypeError):
            pass

    # Use explicit approaches from request, then spec_decisions, then PRD content
    if body.get("approaches"):
        raw = body["approaches"]
        # "Dynamic Programming + Enumerate & Simulate" or single approach
        all_parts = [a.strip() for a in raw.split(" + ") if a.strip()]
        valid = set(_APPROACH_KEYWORDS.keys())
        approaches = [a for a in all_parts if a in valid]
        if not approaches:
            # Custom approach — preserve the original text as "Custom" label
            approaches = ["Custom"] if all_parts else ["Heuristic"]
    else:
        # Check spec_decisions[4] (approach question) before PRD keyword search
        approaches = []
        try:
            spec_decisions = json.loads(meta.get("spec_decisions", "[]") or "[]")
            if len(spec_decisions) > 4 and spec_decisions[4]:
                raw = spec_decisions[4]
                valid = set(_APPROACH_KEYWORDS.keys())
                known = [a.strip() for a in raw.split(" + ") if a.strip() in valid]
                if known:
                    approaches = known
                elif raw.strip():
                    approaches = ["Custom"]
        except (json.JSONDecodeError, TypeError):
            pass
        if not approaches:
            prd_content = meta.get("prd_content", "")
            approaches = _extract_approaches_from_prd(prd_content)

    # Methodology: explicit from request body, then spec_decisions[5], then default
    methodology = body.get("methodology", "")
    if not methodology:
        try:
            spec_decisions = json.loads(meta.get("spec_decisions", "[]") or "[]")
            if len(spec_decisions) > 5 and spec_decisions[5]:
                methodology = "TDD" if "tdd" in spec_decisions[5].lower() else "Diff & Review"
        except (json.JSONDecodeError, TypeError):
            pass
    if methodology not in ("TDD", "Diff & Review"):
        methodology = "Diff & Review"

    builds = []
    base_version = get_generation_count(team_id)

    for i, approach in enumerate(approaches):
        version = base_version + i + 1
        gen_sk = put_generation(team_id, version, approach=approach, methodology=methodology)

        # Fresh session ID per build — prevents AgentCore session pollution from
        # previous builds causing the agent to skip Code Interpreter.
        build_session_id = uuid.uuid4().hex + uuid.uuid4().hex[:2]  # 34 chars (>= 33 required)

        logger.info("Started generation v%d for team %s (sk=%s, session=%s, approach=%s)",
                     version, team_id, gen_sk, build_session_id, approach)

        build_info = {
            "gen_sk": gen_sk,
            "version": version,
            "status": "running",
            "approach": approach,
        }

        # Prefer streaming path (stream-build Lambda handles the full build).
        # Only fall back to async message_process if streaming is not configured.
        stream_url = presign_stream_url(team_id, gen_sk, session_id=build_session_id)
        if stream_url:
            build_info["stream_url"] = stream_url
        elif PROCESS_FUNCTION_NAME:
            _get_lambda_client().invoke(
                FunctionName=PROCESS_FUNCTION_NAME,
                InvocationType="Event",
                Payload=json.dumps({
                    "team_id": team_id,
                    "message": "__BUILD__",
                    "nickname": "__system__",
                    "gen_sk": gen_sk,
                }),
            )

        builds.append(build_info)

    # Return first build for backwards compatibility, include all in builds array
    resp = dict(builds[0]) if builds else {"error": "No builds created"}
    if len(builds) > 1:
        resp["parallel_builds"] = builds

    return _response(200, resp)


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
