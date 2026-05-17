"""POST /teams/{team_id}/lock-prd — lock or unlock the PRD.

Send {"action": "unlock"} in the body to unlock; otherwise locks.
On lock: stores a build briefing message and auto-triggers a build.
"""

import json
import logging
import os
import sys

import boto3

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.i18n import get_locale
from shared.strings import t
from shared.db import get_team_meta, get_team_meta_consistent, update_team_meta, put_message, put_generation, get_generation_count, get_messages_since
from shared.presign import presign_stream_url

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

PROCESS_FUNCTION_NAME = os.environ.get("PROCESS_FUNCTION_NAME", "")
GUARDRAIL_ID = os.environ.get("GUARDRAIL_ID", "")
GUARDRAIL_VERSION = os.environ.get("GUARDRAIL_VERSION", "")

_lambda_client = None
_bedrock_runtime_client = None


def _get_lambda_client():
    global _lambda_client
    if _lambda_client is None:
        _lambda_client = boto3.client("lambda", region_name=os.environ.get("AWS_REGION", "us-west-2"))
    return _lambda_client


def _get_bedrock_runtime_client():
    global _bedrock_runtime_client
    if _bedrock_runtime_client is None:
        _bedrock_runtime_client = boto3.client("bedrock-runtime", region_name=os.environ.get("AWS_REGION", "us-west-2"))
    return _bedrock_runtime_client



PRD_TEMPLATE = """\
# PRD: AI Race Strategist — {team_name}

## 1. Overview & Purpose
You are building an AI Race Strategist — a product that reads live race conditions and decides when to pit and which tyres to fit. Every competing startup receives identical race scenario data. The simulator scores each product on total race time across 24 Grand Prix. Fastest championship time wins the contract.

## 2. Objectives & Success Metrics
- Minimise total race time across 24 championship scenarios
- Produce valid strategy JSON for every scenario (no crashes, no disqualifications)
- Handle all weather conditions (dry, rain transitions, mixed)
- Championship points determine final ranking

## 3. Constraints & Assumptions
(See system constraints — fuel, tyre penalties, pit costs, token budget)

## 4. Features & Requirements
{features}

## 5. Release Criteria
- Valid JSON output for all 24 race scenarios
- No runtime errors or exceptions during simulation
- Strategy respects available compounds per scenario
- Pit stops occur within valid lap ranges (not before lap 1, not after final lap)
- Handles weather transitions without DNF where avoidable
"""


TOPIC_NAMES = [
    "Risk Profile",
    "Pit Stop Budget",
    "Weather Gamble",
    "Strategic Priorities",
    "Implementation Approach",
    "Coding Methodology",
]


def _build_prd_from_spec_decisions(meta: dict, team_name: str) -> str:
    """Build a PRD from persisted spec_decisions array."""
    raw = meta.get("spec_decisions", "[]") or "[]"
    try:
        decisions = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return ""
    if not decisions or not any(d for d in decisions if d):
        return ""

    features_lines = []
    for i, decision in enumerate(decisions):
        if not decision:
            continue
        name = TOPIC_NAMES[i] if i < len(TOPIC_NAMES) else f"Topic {i+1}"
        features_lines.append(f"### {name}")
        features_lines.append(decision)
        features_lines.append("")

    if not features_lines:
        return ""

    features = "\n".join(features_lines).strip()
    return PRD_TEMPLATE.format(team_name=team_name, features=features)


def _build_prd_from_conversation(team_id: str, team_name: str) -> str:
    """Build a PRD from conversation messages when the agent didn't save one."""
    messages = get_messages_since(team_id, "")
    assistant_msgs = [m for m in messages if m.get("role") == "assistant"]

    features = ""
    for msg in reversed(assistant_msgs):
        content = msg.get("content", "")
        if len(content) > 500 and any(kw in content.lower() for kw in
                ["feature", "requirement", "product will", "locked", "risk profile",
                 "tyre", "tire", "pit stop", "weather", "fuel", "strategy"]):
            features = content
            break

    if not features:
        confirmations = []
        for msg in assistant_msgs:
            content = msg.get("content", "")
            if "locked" in content.lower() or "confirmed" in content.lower():
                confirmations.append(content)
        if confirmations:
            features = "\n\n".join(confirmations)

    if not features:
        return ""

    return PRD_TEMPLATE.format(team_name=team_name, features=features)


def handler(event, context):
    locale = get_locale(event)
    team_id = (event.get("pathParameters") or {}).get("team_id", "")
    if not team_id:
        return _response(400, {"error": t("team_id_required", locale)})

    meta = get_team_meta(team_id)
    if not meta:
        return _response(404, {"error": t("team_not_found", locale, team_id=team_id)})

    body = {}
    if event.get("body"):
        try:
            body = json.loads(event["body"])
        except (json.JSONDecodeError, TypeError):
            pass

    if body.get("action") == "unlock":
        if not meta.get("prd_locked"):
            return _response(200, {"status": "already_unlocked"})
        update_team_meta(team_id, {"prd_locked": False, "prd_sections_complete": 0, "spec_current_step": 0, "prd_content": ""})
        logger.info("PRD unlocked for team %s", team_id)
        return _response(200, {"status": "unlocked"})

    if body.get("action") == "update_progress":
        current = int(meta.get("prd_sections_complete", 0))
        current_step = int(meta.get("spec_current_step", 0))
        updates: dict = {}
        if "prd_sections_complete" in body:
            new_val = int(body["prd_sections_complete"])
            if new_val != current and 0 <= new_val <= 7:
                updates["prd_sections_complete"] = new_val
                logger.info("PRD progress updated for team %s: %d -> %d", team_id, current, new_val)

        # Cursor — written unconditionally (backward nav must propagate even
        # when prd_sections_complete doesn't change).
        if "spec_current_step" in body:
            step_val = int(body["spec_current_step"])
            if 0 <= step_val <= 6:
                updates["spec_current_step"] = step_val
                logger.info("Spec cursor updated for team %s: step=%d", team_id, step_val)

        # Persist individual spec decision if provided
        decision_index = body.get("decision_index")
        decision_value = body.get("decision_value")
        if decision_index is not None and decision_value is not None:
            idx = int(decision_index)
            if 0 <= idx < 6:
                fresh = get_team_meta_consistent(team_id) or {}
                existing = json.loads(fresh.get("spec_decisions", "[]") or "[]")
                while len(existing) < 6:
                    existing.append("")
                existing[idx] = str(decision_value)
                updates["spec_decisions"] = json.dumps(existing)
                logger.info("Persisted spec decision %d for team %s", idx, team_id)

        # Persist final notes (free-text feedback for the Race Engineer)
        final_notes = body.get("final_notes")
        if final_notes and isinstance(final_notes, str):
            truncated = final_notes.strip()[:2000]
            if truncated and GUARDRAIL_ID and GUARDRAIL_VERSION:
                try:
                    gr_response = _get_bedrock_runtime_client().apply_guardrail(
                        guardrailIdentifier=GUARDRAIL_ID,
                        guardrailVersion=GUARDRAIL_VERSION,
                        source="INPUT",
                        content=[{"text": {"text": truncated}}],
                    )
                    if gr_response.get("action") == "GUARDRAIL_INTERVENED":
                        blocked_msg = gr_response.get("outputs", [{}])[0].get("text", t("guardrail_blocked", locale))
                        logger.warning("Guardrail blocked final_notes for team %s", team_id)
                        return _response(400, {"error": blocked_msg})
                except Exception:
                    logger.exception("Guardrail check failed for final_notes — rejecting (fail-closed)")
                    return _response(503, {"error": t("guardrail_unavailable", locale)})
            updates["final_notes"] = truncated
            logger.info("Persisted final_notes for team %s (%d chars)", team_id, len(updates["final_notes"]))

        if updates:
            update_team_meta(team_id, updates)
        return _response(200, {
            "status": "ok",
            "prd_sections_complete": updates.get("prd_sections_complete", current),
            "spec_current_step": updates.get("spec_current_step", current_step),
        })

    if meta.get("prd_locked"):
        return _response(200, {"status": "already_locked"})

    # Re-read with consistent read to pick up final_notes written moments ago
    meta = get_team_meta_consistent(team_id) or meta
    # Ensure PRD content exists — assemble from spec_decisions if available
    team_name = meta.get("team_name", team_id)
    final_notes = meta.get("final_notes", "")
    if not meta.get("prd_content"):
        prd = _build_prd_from_spec_decisions(meta, team_name)
        if not prd:
            prd = _build_prd_from_conversation(team_id, team_name)
        if prd:
            if final_notes:
                prd += f"\n## 6. Additional Notes from the Team\n{final_notes}\n"
            update_team_meta(team_id, {"prd_content": prd})
            logger.info("Built PRD for team %s (%d chars)", team_id, len(prd))
        else:
            logger.warning("No PRD content found for team %s — locking anyway", team_id)
    elif final_notes:
        # PRD exists but final notes were added after — append them
        existing_prd = meta.get("prd_content", "")
        if "Additional Notes from the Team" not in existing_prd:
            updated_prd = existing_prd + f"\n## 6. Additional Notes from the Team\n{final_notes}\n"
            update_team_meta(team_id, {"prd_content": updated_prd})
            logger.info("Appended final_notes to existing PRD for team %s", team_id)

    update_team_meta(team_id, {"prd_locked": True})
    logger.info("PRD locked for team %s", team_id)

    # Store build briefing message
    put_message(team_id, "assistant", t("build_briefing", locale))

    # Skip auto-build if caller will trigger via /generate (streaming path)
    if body.get("skip_build"):
        logger.info("Skipping auto-build for team %s (caller will trigger)", team_id)
        return _response(200, {"status": "locked"})

    # Auto-trigger build
    version = get_generation_count(team_id) + 1
    gen_sk = put_generation(team_id, version)

    if PROCESS_FUNCTION_NAME:
        try:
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
            logger.info("Auto-triggered build v%d for team %s (sk=%s)", version, team_id, gen_sk)
        except Exception:
            logger.exception("Failed to auto-trigger build for team %s", team_id)

    resp = {"status": "locked", "gen_sk": gen_sk, "version": version}
    stream_url = presign_stream_url(team_id, gen_sk)
    if stream_url:
        resp["stream_url"] = stream_url
    return _response(200, resp)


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
