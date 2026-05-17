"""Race Engineer AgentCore Runtime — autonomous code generation via Claude Agent SDK.

Handles agent_type="race-engineer" only.
Uses CLI built-in tools (Write, Bash) to write and test strategy code.
"""

import json
import logging
import pathlib
import re
import threading
import time
import uuid

from bedrock_agentcore.runtime import BedrockAgentCoreApp
from bedrock_agentcore.runtime.context import RequestContext
from claude_agent_sdk import (
    query,
    ClaudeAgentOptions,
    AssistantMessage,
    ResultMessage,
    SystemMessage,
    UserMessage,
    TextBlock,
)

from agent_shared.config import AWS_REGION, BEDROCK_MODEL_ID
from prompts.code_builder import build_race_engineer_prompt
from prompts.prebaked_files import SIM_ENGINE_PY, TEST_STRATEGY_PY

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
app = BedrockAgentCoreApp()

MAX_MESSAGE_LENGTH = 10_000
TEXT_DELTA_BUFFER_SIZE = 200

CLAUDE_SDK_ENV = {
    "CLAUDE_CODE_USE_BEDROCK": "1",
    "AWS_DEFAULT_REGION": AWS_REGION,
}

_build_in_progress = threading.Event()

_APPROACHES = ["LLM-based", "Heuristic", "Dynamic Programming", "Enumerate & Simulate"]
_METHODOLOGIES = ["TDD", "Diff & Review"]


def _extract_approach(text: str) -> str:
    for a in _APPROACHES:
        if a.lower() in text.lower():
            return a
    return "Heuristic"


def _extract_methodology(text: str) -> str:
    if "tdd" in text.lower() or "tests first" in text.lower():
        return "TDD"
    return "Diff & Review"


_MD_STRIP_RE = re.compile(r"(\*\*|##?|`)")
_CHAMPIONSHIP_RE = re.compile(r"Championship Summary:\s*(\d+)/(\d+)\s*valid")
_ERROR_LINE_RE = re.compile(r"^.*(Traceback|Error:|SyntaxError|NameError|TypeError|ValueError|KeyError|AttributeError|ImportError|IndentationError|ZeroDivisionError).*$", re.MULTILINE)


def _summarise_thinking(text: str) -> str | None:
    """Extract up to 2 sentences from agent thinking text for narration.

    Returns None if text is too short, empty, or starts with a code fence.
    """
    stripped = text.strip()
    if not stripped or stripped.startswith("```"):
        return None
    cleaned = _MD_STRIP_RE.sub("", stripped).strip()
    # Newline is always a hard boundary
    nl_idx = cleaned.find("\n")
    if nl_idx != -1:
        cleaned = cleaned[:nl_idx]
    # Split on ". " — take up to 2 sentences if the first is short
    dot_idx = cleaned.find(". ")
    if dot_idx != -1:
        first = cleaned[:dot_idx]
        if len(first) <= 40:
            rest = cleaned[dot_idx + 2:]
            dot2 = rest.find(". ")
            second = rest[:dot2] if dot2 != -1 else rest.rstrip(".")
            cleaned = f"{first}. {second}"
        else:
            cleaned = first
    cleaned = cleaned[:150].strip()
    if len(cleaned) < 12:
        return None
    return cleaned


def _parse_bash_result(stdout: str) -> dict:
    """Parse Bash tool output to extract test results or error info."""
    result: dict = {"success": True, "summary": ""}
    if not stdout:
        return result

    # Check for Championship Summary pattern
    m = _CHAMPIONSHIP_RE.search(stdout)
    if m:
        result["valid_count"] = int(m.group(1))
        result["total_count"] = int(m.group(2))
        result["summary"] = f"{m.group(1)}/{m.group(2)} valid"
        return result

    # Check for errors — prefer the most specific error line (last match)
    err_matches = list(_ERROR_LINE_RE.finditer(stdout))
    if err_matches:
        result["success"] = False
        result["summary"] = err_matches[-1].group(0).strip()[:100]
        return result

    if "error" in stdout.lower():
        result["success"] = False

    # Fallback: first non-empty line
    for line in stdout.split("\n"):
        line = line.strip()
        if line:
            result["summary"] = line[:100]
            break

    return result


@app.entrypoint
async def race_engineer_handler(payload: dict, context: RequestContext):
    """Handle a Race Engineer invocation."""
    message = payload.get("message", "")
    agent_type = payload.get("agent_type", "race-engineer")

    if agent_type != "race-engineer":
        yield {"type": "error", "message": f"Wrong runtime: expected race-engineer, got {agent_type}"}
        return

    if not message:
        yield {"type": "error", "message": "No message provided."}
        return
    if len(message) > MAX_MESSAGE_LENGTH:
        yield {"type": "error", "message": f"Message too long ({len(message)} chars, max {MAX_MESSAGE_LENGTH})."}
        return

    if _build_in_progress.is_set():
        logger.warning("Build already in progress — rejecting concurrent request")
        yield {"type": "error", "message": "A build is already in progress. Please wait for it to finish."}
        return
    _build_in_progress.set()
    build_start = time.monotonic()

    def elapsed_ms() -> int:
        return int((time.monotonic() - build_start) * 1000)

    msg_id = f"msg-{uuid.uuid4().hex[:8]}"
    yield {"type": "response_start", "messageId": msg_id}

    explicit_approach = payload.get("approach", "")
    approach = explicit_approach or _extract_approach(message)
    explicit_methodology = payload.get("methodology", "")
    methodology = explicit_methodology if explicit_methodology in ("TDD", "Diff & Review") else _extract_methodology(message)
    system_prompt = build_race_engineer_prompt(approach, methodology)
    max_turns = 16
    logger.info(f"Race Engineer approach: {approach}, methodology: {methodology}, max_turns: {max_turns}")

    options = ClaudeAgentOptions(
        model=BEDROCK_MODEL_ID,
        system_prompt=system_prompt,
        allowed_tools=["Bash", "Write"],
        permission_mode="bypassPermissions",
        max_turns=max_turns,
        thinking={"type": "disabled"},
        effort="medium",
        env=CLAUDE_SDK_ENV,
    )

    full_response = ""
    text_buffer = ""
    usage: dict = {}
    total_cost_usd: float | None = None
    num_turns: int = 0
    duration_api_ms: int = 0
    total_chars: int = len(system_prompt) + len(message)

    logger.info("Starting Race Engineer build with CLI tools (Bash, Write, Read)...")

    for name, content in [("sim_engine.py", SIM_ENGINE_PY), ("test_strategy.py", TEST_STRATEGY_PY)]:
        pathlib.Path(f"/app/{name}").write_text(content)
    logger.info("Pre-baked sim_engine.py and test_strategy.py written to /app/")

    yield {"type": "build_event", "event_type": "timing", "step": "query_start", "elapsed_ms": elapsed_ms()}

    early_exit = False
    last_tool: str = ""
    try:
        async for msg in query(prompt=message, options=options):
            if early_exit:
                break
            if isinstance(msg, SystemMessage) and msg.subtype == "init":
                logger.info(f"SDK init: session={msg.data.get('session_id', '')[:20]}...")
                yield {"type": "build_event", "event_type": "timing", "step": "sdk_init", "elapsed_ms": elapsed_ms()}
            elif isinstance(msg, AssistantMessage):
                if text_buffer:
                    yield {"type": "build_event", "event_type": "text_delta", "content": text_buffer}
                    text_buffer = ""
                for block in msg.content:
                    if isinstance(block, TextBlock):
                        full_response += block.text
                        total_chars += len(block.text)
                        yield {"type": "response_delta", "content": block.text}
                        text_buffer += block.text
                        if len(text_buffer) >= TEXT_DELTA_BUFFER_SIZE:
                            yield {"type": "build_event", "event_type": "text_delta", "content": text_buffer}
                            text_buffer = ""
                        summary = _summarise_thinking(block.text)
                        if summary:
                            yield {"type": "build_event", "event_type": "agent_thinking",
                                   "summary": summary, "elapsed_ms": elapsed_ms()}
                    elif hasattr(block, "name"):
                        if text_buffer:
                            yield {"type": "build_event", "event_type": "text_delta", "content": text_buffer}
                            text_buffer = ""
                        tool_name = getattr(block, "name", "")
                        tool_input = getattr(block, "input", {})
                        total_chars += len(str(tool_input))
                        last_tool = tool_name
                        if tool_name == "Write":
                            path = tool_input.get("file_path", "?")
                            content = tool_input.get("content", "")
                            yield {"type": "build_event", "event_type": "file_write",
                                   "path": path, "content": content,
                                   "line_count": content.count("\n") + 1,
                                   "elapsed_ms": elapsed_ms()}
                            logger.info(f"Tool: Write {path} ({content.count(chr(10))+1} lines)")
                        elif tool_name == "Bash":
                            cmd = tool_input.get("command", "")
                            yield {"type": "build_event", "event_type": "code_exec",
                                   "snippet": cmd[:150],
                                   "elapsed_ms": elapsed_ms()}
                            logger.info(f"Tool: Bash {cmd[:100]}")
            elif isinstance(msg, UserMessage):
                stdout_candidates = []
                if isinstance(msg.content, str):
                    stdout_candidates.append(msg.content)
                    total_chars += len(msg.content)
                elif isinstance(msg.content, list):
                    for block in msg.content:
                        block_content = getattr(block, "content", None)
                        if isinstance(block_content, str):
                            stdout_candidates.append(block_content)
                            total_chars += len(block_content)
                for stdout in stdout_candidates:
                    rr_start = stdout.find("---RACE_RESULTS_START---")
                    rr_end = stdout.find("---RACE_RESULTS_END---")
                    if rr_start != -1 and rr_end != -1:
                        try:
                            results_json_str = stdout[rr_start + 24:rr_end].strip()
                            results = json.loads(results_json_str)
                            all_valid = all(r.get("valid", False) for r in results)
                            if all_valid and len(results) == 24:
                                results_block = stdout[rr_start:rr_end + len("---RACE_RESULTS_END---")]
                                full_response += f"\n\n{results_block}\n\nBuild complete. 24/24 scenarios valid."
                                yield {"type": "response_delta", "content": "\n\nBuild complete. 24/24 scenarios valid."}
                                yield {"type": "build_event", "event_type": "race_results",
                                       "results_json": results_json_str,
                                       "elapsed_ms": elapsed_ms()}
                                yield {"type": "build_event", "event_type": "timing",
                                       "step": "early_exit", "elapsed_ms": elapsed_ms()}
                                logger.info(f"Early exit: 24/24 valid at {elapsed_ms()}ms")
                                early_exit = True
                        except (json.JSONDecodeError, KeyError):
                            pass
                    if stdout and not early_exit and last_tool == "Bash":
                        parsed = _parse_bash_result(stdout)
                        yield {"type": "build_event", "event_type": "code_result",
                               "success": parsed["success"], "summary": parsed["summary"],
                               "valid_count": parsed.get("valid_count"),
                               "total_count": parsed.get("total_count"),
                               "elapsed_ms": elapsed_ms()}
            elif isinstance(msg, ResultMessage):
                usage = msg.usage or {}
                logger.info(
                    f"SDK ResultMessage: result_len={len(msg.result) if msg.result else 0}, "
                    f"num_turns={msg.num_turns}, duration_ms={msg.duration_ms}, "
                    f"duration_api_ms={msg.duration_api_ms}, "
                    f"total_cost_usd={msg.total_cost_usd}, usage={usage}"
                )
                total_cost_usd = msg.total_cost_usd
                num_turns = msg.num_turns
                duration_api_ms = msg.duration_api_ms
                yield {"type": "build_event", "event_type": "timing", "step": "result",
                       "elapsed_ms": elapsed_ms(), "num_turns": num_turns,
                       "duration_api_ms": duration_api_ms}
                if msg.result and not full_response:
                    full_response = msg.result
    finally:
        if text_buffer:
            yield {"type": "build_event", "event_type": "text_delta", "content": text_buffer}
        _build_in_progress.clear()

    estimated_tokens = int(total_chars / 4)
    response_event: dict = {"type": "response", "content": full_response, "messageId": msg_id}
    response_event["usage"] = usage
    response_event["estimated_tokens"] = estimated_tokens
    if total_cost_usd is not None:
        response_event["total_cost_usd"] = total_cost_usd
    response_event["num_turns"] = num_turns
    response_event["duration_api_ms"] = duration_api_ms
    yield response_event
    yield {"type": "response_complete"}


if __name__ == "__main__":
    app.run()
