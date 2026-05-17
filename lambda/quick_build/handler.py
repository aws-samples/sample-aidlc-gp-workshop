"""POST /teams/{team_id}/quick-build — load a test PRD and trigger build immediately.

Dev/test shortcut: skips the spec phase entirely.
"""

import json
import logging
import os
import sys
import uuid

import boto3

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.db import get_team_meta, update_team_meta, put_message, put_generation, get_generation_count
from shared.presign import presign_stream_url

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

PROCESS_FUNCTION_NAME = os.environ.get("PROCESS_FUNCTION_NAME", "")

_lambda_client = None


def _get_lambda_client():
    global _lambda_client
    if _lambda_client is None:
        _lambda_client = boto3.client("lambda", region_name=os.environ.get("AWS_REGION", "us-west-2"))
    return _lambda_client


TEST_PRD = """\
# PRD: AI Race Strategist — {team_name}

## 1. Overview & Purpose
You are building an AI Race Strategist — a product that reads live race conditions and decides when to pit and which tyres to fit. Every competing startup receives identical race scenario data. The simulator scores each product on total race time across 24 Grand Prix. Fastest championship time wins the contract.

## 2. Objectives & Success Metrics
- Minimise total race time across 24 championship scenarios
- Produce valid strategy JSON for every scenario (no crashes, no disqualifications)
- Handle all weather conditions (dry, rain transitions, mixed)
- Championship points determine final ranking

## 3. Constraints & Assumptions
- Strategy output must conform to the fixed JSON schema (compounds, pit laps, fuel loads)
- Available compounds: SOFT, MEDIUM, HARD, WET (per scenario)
- Each pit stop costs 20-26 seconds (track-dependent)
- Fuel load affects lap time (~0.025s per kg, ~1.9 kg/lap burn rate)
- Dry tyres in rain: +5s/lap + escalating crash probability
- Wet tyres on dry: +3s/lap penalty
- Token budget: 50,000 tokens per build cycle
- Code executes in a sandboxed Code Interpreter (Python only)

## 4. Features & Requirements
### Risk Profile
The product will optimise for consistency — reliable finishes, steady points, low risk of crashing out. Conservative championship approach: protect points, minimise DNFs, favour safe strategies over aggressive ones.

### Pit Stop Rules
The product will default to a one-stop strategy and manage tyre wear. Two stops only when the race exceeds 60 laps or when weather forces an additional stop. Each stop costs ~22 seconds so the product minimises total stops.

### Tyre Selection Logic
The product will start on MEDIUM compound for balanced pace and durability. Switch to HARD for the second stint. Pit 3 laps before the tyre cliff to maintain grip and avoid performance drop-off.

### Fuel Load Strategy
The product will always start with a full fuel tank. No refuelling stops — simplicity and safety over early-lap speed advantage.

### Weather Response
The product will switch to WET tyres immediately when rain starts. Zero tolerance for crash risk — never stay out on dry tyres in rain. Accept the +3s/lap penalty of wets on dry rather than risk a DNF.

## 5. Release Criteria
- Valid JSON output for all 24 race scenarios
- No runtime errors or exceptions during simulation
- Strategy respects available compounds per scenario
- Pit stops occur within valid lap ranges (not before lap 1, not after final lap)
- Handles weather transitions without DNF where avoidable
"""


def handler(event, context):
    team_id = (event.get("pathParameters") or {}).get("team_id", "")
    if not team_id:
        return _response(400, {"error": "team_id required"})

    meta = get_team_meta(team_id)
    if not meta:
        return _response(404, {"error": f"Team '{team_id}' not found"})

    if meta.get("prd_locked"):
        return _response(409, {"error": "PRD already locked — reset team first"})

    team_name = meta.get("team_name", team_id)
    prd_content = TEST_PRD.format(team_name=team_name)

    # Store PRD, mark spec as started, lock PRD
    update_team_meta(team_id, {
        "prd_content": prd_content,
        "design_revealed": True,
        "phase": "product_discovery",
        "prd_locked": True,
    })

    # Store build briefing message
    put_message(team_id, "assistant",
        "**Quick Build** — Test PRD loaded. Building now..."
    )

    # Trigger build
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
            logger.info("Quick build v%d triggered for team %s", version, team_id)
        except Exception:
            logger.exception("Failed to trigger quick build for team %s", team_id)

    build_session_id = uuid.uuid4().hex + uuid.uuid4().hex[:2]  # 34 chars (>= 33 required)

    resp = {"status": "building", "gen_sk": gen_sk, "version": version}
    stream_url = presign_stream_url(team_id, gen_sk, session_id=build_session_id)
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
