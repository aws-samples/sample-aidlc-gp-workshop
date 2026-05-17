"""Async message processor — invoke AgentCore, store response in DDB."""

import json
import logging
import os
import re
import sys
import time
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.db import get_team_meta, get_messages_since, put_message, update_team_meta, update_generation, append_build_events, put_generation, get_generation_count
from shared.agentcore import invoke_agent

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

BUILD_SENTINEL = "__BUILD__"
KICKOFF_SPEC_SENTINEL = "__KICKOFF_SPEC__"

PRD_START_MARKER = "---PRD_CONTENT_START---"
PRD_END_MARKER = "---PRD_CONTENT_END---"

RACE_RESULTS_START_MARKER = "---RACE_RESULTS_START---"
RACE_RESULTS_END_MARKER = "---RACE_RESULTS_END---"

FLUSH_EVENT_THRESHOLD = 5
FLUSH_TIME_THRESHOLD = 3.0  # seconds


class BuildEventAccumulator:
    """Batches build events and flushes them to DDB periodically."""

    def __init__(self, team_id: str, gen_sk: str):
        self._team_id = team_id
        self._gen_sk = gen_sk
        self._pending: list[dict] = []
        self._current_output = ""
        self._total_chars = 0
        self._last_flush = time.monotonic()
        self._first_event = True

    def on_event(self, event: dict) -> None:
        event_type = event.get("event_type", event.get("type", ""))
        if event_type == "text_delta":
            content = event.get("content", "")
            self._current_output += content
            self._total_chars += len(content)
        else:
            self._pending.append({
                k: v for k, v in event.items()
                if k not in ("type",)
            })
            narration = self._narrate(event_type, event)
            if narration:
                self._current_output += narration

        # Flush immediately on first event so UI updates from "Connecting..." to real content
        if self._first_event:
            self._first_event = False
            self._flush()
        elif len(self._pending) >= FLUSH_EVENT_THRESHOLD or (time.monotonic() - self._last_flush) >= FLUSH_TIME_THRESHOLD:
            self._flush()

    @staticmethod
    def _narrate(event_type: str, event: dict) -> str:
        if event_type == "file_write":
            path = event.get("path", "?")
            lines = event.get("line_count", 0)
            return f"\nWriting {path} ({lines} lines)...\n"
        if event_type == "code_exec":
            snippet = event.get("snippet", "")[:60]
            return f"\nRunning code: {snippet}...\n"
        if event_type == "code_result":
            ok = event.get("success", False)
            stdout = event.get("stdout", "")[:120]
            if ok:
                return f"\nExecution OK: {stdout}\n"
            return f"\nExecution error: {stdout}\n"
        if event_type == "file_list":
            count = len(event.get("files", []))
            return f"\nListing files ({count} found)...\n"
        return ""

    @property
    def tokens_estimated(self) -> int:
        """Estimate tokens from total chars (~3.5 chars/token) + tool overhead."""
        return int(self._total_chars / 3.5) + len(self._pending) * 500

    def _flush(self) -> None:
        if not self._pending and not self._current_output and not self._total_chars:
            return
        try:
            append_build_events(self._team_id, self._gen_sk, self._pending, self._current_output, self.tokens_estimated)
        except Exception:
            logger.exception("Failed to flush build events for %s/%s", self._team_id, self._gen_sk)
        self._pending = []
        self._last_flush = time.monotonic()

    def flush_final(self) -> None:
        self._flush()


def _extract_prd_content(text: str) -> tuple[str, str]:
    """Extract PRD block from text. Returns (cleaned_text, prd_content)."""
    start = text.find(PRD_START_MARKER)
    end = text.find(PRD_END_MARKER)
    if start == -1 or end == -1 or end <= start:
        return text, ""
    prd_content = text[start + len(PRD_START_MARKER):end].strip()
    cleaned = (text[:start] + text[end + len(PRD_END_MARKER):]).strip()
    return cleaned, prd_content


def _agent_type_for_phase(phase: str, *, prd_locked: bool = True) -> str:
    """Map game phase to agent_type.

    When prd_locked is False the team is in spec phase regardless of the
    stored phase value (which can be stale after modify-spec).
    """
    if phase == "build" and not prd_locked:
        return "design-lead"
    if phase in ("formation_lap", "product_discovery", "spec"):
        return "design-lead"
    if phase == "build":
        return "race-engineer"
    if phase in ("build-insights", "build-qa"):
        return "build-insights"
    return "design-lead"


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
- Strategy output must conform to the fixed JSON schema (compounds, pit laps, fuel loads)
- Available compounds: SOFT, MEDIUM, HARD, WET (per scenario)
- Each pit stop costs 20-26 seconds (track-dependent)
- Fuel load affects lap time (~0.025s per kg, ~1.9 kg/lap burn rate)
- Dry tyres in rain: +5s/lap + escalating crash probability
- Wet tyres on dry: +3s/lap penalty
- Token budget: 50,000 tokens per build cycle
- Code executes in a sandboxed Code Interpreter (Python only)

## 4. Features & Requirements
{features}

## 5. Release Criteria
- Valid JSON output for all 24 race scenarios
- No runtime errors or exceptions during simulation
- Strategy respects available compounds per scenario
- Pit stops occur within valid lap ranges (not before lap 1, not after final lap)
- Handles weather transitions without DNF where avoidable
"""


def _build_prd_from_conversation(team_id: str, team_name: str) -> str:
    """Build a PRD from conversation messages when the agent didn't save one."""
    messages = get_messages_since(team_id, "")
    assistant_msgs = [m for m in messages if m.get("role") == "assistant"]

    # Find the last long assistant message — likely the summary
    features = ""
    for msg in reversed(assistant_msgs):
        content = msg.get("content", "")
        # Look for messages that contain feature/requirement-like content
        if len(content) > 500 and any(kw in content.lower() for kw in
                ["feature", "requirement", "product will", "locked", "risk profile",
                 "tyre", "tire", "pit stop", "weather", "fuel", "strategy"]):
            features = content
            break

    if not features:
        # Fallback: concatenate all assistant messages that look like topic confirmations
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
    team_id = event["team_id"]
    message = event["message"]
    nickname = event.get("nickname", "")
    gen_sk = event.get("gen_sk", "")

    logger.info("Processing message for team %s from %s: %s", team_id, nickname, message[:80])

    meta = get_team_meta(team_id)
    if not meta:
        logger.error("Team %s not found", team_id)
        return

    session_id = meta["agentcore_session_id"]
    team_name = meta.get("team_name", team_id)
    phase = meta.get("phase", "formation_lap")
    # Builds use a separate session to avoid container state conflicts with design
    build_session_id = meta.get("build_session_id", "")

    # Detect "Build it!" from a user in chat — lock PRD and trigger build
    _normalized = message.strip().lower().rstrip("!. ")
    _is_build_request = (
        nickname
        and nickname != "__system__"
        and _normalized in ("build it", "build")
        and not meta.get("prd_locked")
    )
    logger.info("Build detection: normalized=%r is_build=%s prd_locked=%s prd_content=%s",
                _normalized, _is_build_request, meta.get("prd_locked"), bool(meta.get("prd_content")))
    if _is_build_request and not meta.get("prd_content"):
        # Agent didn't save PRD with markers — build one from conversation
        logger.info("PRD content empty, building from conversation for team %s", team_id)
        prd = _build_prd_from_conversation(team_id, team_name)
        logger.info("Built PRD result: %d chars", len(prd) if prd else 0)
        if prd:
            update_team_meta(team_id, {"prd_content": prd})
            logger.info("Built PRD from conversation for team %s (%d chars)", team_id, len(prd))
        else:
            put_message(team_id, "assistant",
                "I couldn't find enough specification content to build a PRD. "
                "Please complete the design phase first."
            )
            _is_build_request = False
    if _is_build_request:
        logger.info("User %s triggered build via chat for team %s", nickname, team_id)
        build_session_id = uuid.uuid4().hex + uuid.uuid4().hex[:2]
        update_team_meta(team_id, {"prd_locked": True, "build_session_id": build_session_id})

        BUILD_BRIEFING = (
            "PRD signed off. Here's what happens next.\n\n"
            "Our Race Engineer builds your AI Race Strategist using a "
            "**Test-Driven Development** approach — the same methodology proven "
            "successful with AI-powered development:\n\n"
            "1. **Read the spec** — Parse your PRD into concrete implementation rules\n"
            "2. **Write tests first** — Create validation tests from your requirements "
            "and the Release Criteria before writing any strategy code\n"
            "3. **Build the strategy** — Implement `generate_strategy()` to pass all tests\n"
            "4. **Run the simulator** — Execute all 24 championship race scenarios\n"
            "5. **Score and publish** — Results auto-publish to the leaderboard\n\n"
            "Building now..."
        )
        put_message(team_id, "assistant", BUILD_BRIEFING)

        version = get_generation_count(team_id) + 1
        gen_sk = put_generation(team_id, version)

        # Re-enter handler as a build invocation
        event["message"] = BUILD_SENTINEL
        event["gen_sk"] = gen_sk
        event["nickname"] = "__system__"
        return handler(event, context)

    is_build = message == BUILD_SENTINEL

    # Spec kickoff — tell spec lead to start Topic 1
    if message == KICKOFF_SPEC_SENTINEL:
        agent_message = (
            f"The constructor name is '{team_name}'. "
            "The team just clicked Start Specification Gathering. "
            "Start with Topic 1 (Risk Profile)."
        )
        agent_type = "design-lead"
    elif is_build:
        prd_content = meta.get("prd_content", "")
        if prd_content:
            agent_message = f"__BUILD__\n\n{PRD_START_MARKER}\n{prd_content}\n{PRD_END_MARKER}"
        else:
            logger.error("No PRD content found for team %s — cannot build", team_id)
            if gen_sk:
                update_generation(team_id, gen_sk, {
                    "status": "failed",
                    "error": "No PRD found. Complete the Design phase first — the Design Lead must save and sign off the PRD.",
                })
            else:
                put_message(team_id, "error", "No PRD found. Complete the Design phase and sign off the PRD before building.")
            return
        agent_type = "race-engineer"
    else:
        agent_message = message
        agent_type = _agent_type_for_phase(phase, prd_locked=meta.get("prd_locked", False))

    accumulator = None
    on_build_event = None
    if is_build and gen_sk:
        accumulator = BuildEventAccumulator(team_id, gen_sk)
        on_build_event = accumulator.on_event

    # Use build_session_id for builds to get a fresh container/session
    effective_session = build_session_id if is_build and build_session_id else session_id

    try:
        response, tokens_used = invoke_agent(
            agent_message, team_name, effective_session,
            agent_type=agent_type,
            on_build_event=on_build_event,
        )
    except Exception as exc:
        logger.exception("AgentCore invocation failed for team %s", team_id)
        error_detail = str(exc)[:500] if str(exc) else "AgentCore invocation failed"
        if is_build and gen_sk:
            update_generation(team_id, gen_sk, {
                "status": "failed",
                "error": error_detail,
            })
            try:
                import boto3
                boto3.client("cloudwatch", region_name=os.environ.get("AWS_REGION", "us-west-2")).put_metric_data(
                    Namespace=os.environ.get("CW_NAMESPACE", "GPGame"),
                    MetricData=[{"MetricName": "BuildFailed", "Value": 1, "Unit": "Count"}],
                )
            except Exception:
                logger.warning("Failed to emit BuildFailed CloudWatch metric", exc_info=True)
        else:
            put_message(team_id, "error", "Team Principal encountered an error. Please try again.")
        return
    finally:
        if accumulator:
            accumulator.flush_final()

    if is_build and gen_sk:
        _handle_build_response(team_id, gen_sk, response, tokens_used, meta)
        return

    # Check for PRD content in the response — sign-off triggers build
    cleaned_response, prd_content = _extract_prd_content(response)
    if prd_content:
        build_sid = uuid.uuid4().hex + uuid.uuid4().hex[:2]
        update_team_meta(team_id, {"prd_content": prd_content, "prd_locked": True, "build_session_id": build_sid})
        logger.info("PRD signed off for team %s — locked and ready to build (%d chars)", team_id, len(prd_content))
        response = cleaned_response

    if response:
        from shared.guardrail import apply_guardrail
        blocked, response = apply_guardrail(response, source="OUTPUT")
        if blocked:
            logger.warning("Output guardrail blocked assistant response for team %s", team_id)
        put_message(team_id, "assistant", response)
        logger.info("Stored assistant response for team %s (%d chars)", team_id, len(response))


def _deduct_token_budget(team_id: str, tokens_used: int):
    """Atomically deduct tokens from budget using DDB expression math.

    Avoids the lost-update race when concurrent builds both read the same
    snapshot and write back independently.
    """
    import boto3
    table_name = os.environ["TABLE_NAME"]
    ddb = boto3.client("dynamodb", region_name=os.environ.get("AWS_REGION", "us-west-2"))
    try:
        ddb.update_item(
            TableName=table_name,
            Key={"pk": {"S": f"TEAM#{team_id}"}, "sk": {"S": "META"}},
            UpdateExpression="SET token_budget = if_not_exists(token_budget, :init) - :t, phase = :p",
            ExpressionAttributeValues={
                ":t": {"N": str(tokens_used)},
                ":init": {"N": "50000"},
                ":p": {"S": "build"},
            },
        )
    except Exception as exc:
        logger.error("LLM budget deduction failed: team=%s err=%s", team_id, exc)
        # Fallback: non-atomic update so the build still completes
        update_team_meta(team_id, {"phase": "build"})
    logger.info("LLM budget deduction: team=%s amount=%d", team_id, tokens_used)


def _extract_race_results(text: str) -> tuple[str, str]:
    """Extract race results block from text. Returns (cleaned_text, race_results_json).

    Tries markers first, then falls back to parsing the human-readable table.
    """
    start = text.find(RACE_RESULTS_START_MARKER)
    end = text.find(RACE_RESULTS_END_MARKER)
    if start != -1 and end != -1 and end > start:
        race_results_json = text[start + len(RACE_RESULTS_START_MARKER):end].strip()
        cleaned = (text[:start] + text[end + len(RACE_RESULTS_END_MARKER):]).strip()
        return cleaned, race_results_json

    # Fallback: parse markdown table with race results
    results = _parse_race_table(text)
    if results:
        return text, json.dumps(results)
    return text, ""


_TIME_RE = re.compile(r"(\d+):(\d+\.\d+)")
_TABLE_ROW_RE = re.compile(
    r"\|\s*(\d+)\s*\|[*\s]*([^|]+?)[*\s]*\|\s*([^|]+?)\s*\|[*\s]*(\d+)[*\s]*\|[^|]*(\u2713|valid|complete|DNF|crash)[^|]*\|",
    re.IGNORECASE,
)


def _parse_race_table(text: str) -> list[dict]:
    """Parse a markdown table of race results into a JSON-serializable list."""
    results = []
    for match in _TABLE_ROW_RE.finditer(text):
        rnd = int(match.group(1))
        name = match.group(2).strip().strip("*")
        time_str = match.group(3).strip()
        pit_stops = int(match.group(4))
        status = match.group(5).strip().lower()

        time_match = _TIME_RE.search(time_str)
        if time_match:
            minutes = int(time_match.group(1))
            seconds = float(time_match.group(2))
            total_seconds = minutes * 60 + seconds
        else:
            total_seconds = 0.0

        valid = status not in ("dnf", "crash")
        results.append({
            "round": rnd,
            "name": name,
            "time": round(total_seconds, 3),
            "pit_stops": pit_stops,
            "valid": valid,
        })

    if len(results) >= 20:  # expect ~24, allow some slack
        return results
    return []


def _handle_build_response(team_id: str, gen_sk: str, response: str, tokens_used: int, meta: dict):
    from datetime import datetime, timezone

    completed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")

    # Extract race results from the response
    cleaned_response, race_results_json = _extract_race_results(response)
    if race_results_json:
        try:
            json.loads(race_results_json)  # validate JSON
            update_team_meta(team_id, {"race_results": race_results_json})
            logger.info("Persisted race results for team %s (%d chars)", team_id, len(race_results_json))
        except json.JSONDecodeError:
            logger.warning("Invalid race results JSON for team %s", team_id)
            cleaned_response = response  # keep original if JSON invalid
    else:
        cleaned_response = response

    # Extract a compact summary from the response (first line or a default)
    lines = [line.strip() for line in cleaned_response.strip().splitlines() if line.strip()]
    summary = lines[0][:200] if lines else "Build complete"

    gen_update = {
        "status": "complete",
        "tokens_used": tokens_used,
        "completed_at": completed_at,
        "summary": summary,
        "response": cleaned_response,
    }

    # Compute per-build metrics from race results
    if race_results_json:
        try:
            results = json.loads(race_results_json)
            if isinstance(results, list):
                total_race_time = 0.0
                dnf_count = 0
                for r in results:
                    if not r.get("valid", True) or r.get("time", 0) == 0:
                        dnf_count += 1
                    else:
                        total_race_time += r.get("time", 0)
                from decimal import Decimal
                gen_update["total_race_time_s"] = Decimal(str(round(total_race_time, 3)))
                gen_update["dnf_count"] = dnf_count
        except (json.JSONDecodeError, TypeError):
            pass

    update_generation(team_id, gen_sk, gen_update)

    # Deduct tokens from budget atomically (prevents lost-update race on concurrent builds)
    _deduct_token_budget(team_id, tokens_used)

    logger.info("Build complete for team %s: %d tokens used", team_id, tokens_used)

    # Compute build duration
    build_duration_s = 0
    gen_update.get("completed_at", "")
    if gen_update.get("completed_at") and gen_sk:
        try:
            from datetime import datetime
            from shared.db import _get_table
            _gen_item = _get_table().get_item(Key={"pk": f"TEAM#{team_id}", "sk": gen_sk}).get("Item", {})
            _s = datetime.fromisoformat(_gen_item.get("started_at", completed_at))
            _c = datetime.fromisoformat(completed_at)
            build_duration_s = max(0, (_c - _s).total_seconds())
        except Exception:
            pass

    # Emit CloudWatch metrics
    try:
        import boto3
        _cw = boto3.client("cloudwatch", region_name=os.environ.get("AWS_REGION", "us-west-2"))
        metric_data = [
            {"MetricName": "BuildCompleted", "Value": 1, "Unit": "Count"},
            {"MetricName": "TokensUsed", "Value": tokens_used, "Unit": "Count"},
        ]
        if build_duration_s > 0:
            metric_data.append({"MetricName": "BuildDurationSeconds", "Value": build_duration_s, "Unit": "Seconds"})
        _cw.put_metric_data(
            Namespace=os.environ.get("CW_NAMESPACE", "GPGame"),
            MetricData=metric_data,
        )
    except Exception:
        logger.warning("Failed to emit CloudWatch metrics", exc_info=True)
