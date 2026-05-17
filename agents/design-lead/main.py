"""Design Lead AgentCore Runtime — stateless custom input validator.

Handles agent_type="design-lead" only.
Classifies user input via Sonnet, then routes to a question or custom-input agent.
"""

import asyncio
import json
import logging
import uuid

from bedrock_agentcore.runtime import BedrockAgentCoreApp
from bedrock_agentcore.runtime.context import RequestContext
from strands import Agent

from agent_shared.config import AWS_REGION, BEDROCK_MODEL_ID
from agent_shared.strands_helpers import create_strands_model, extract_strands_text
from prompts.prd_builder import (
    build_classifier_prompt,
    build_question_prompt,
    build_custom_input_prompt,
    is_obvious_question,
    validate_numeric_input,
    TOPIC_QUESTIONS,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
app = BedrockAgentCoreApp()

MAX_MESSAGE_LENGTH = 10_000
_INFO_ONLY_MARKER = "<!-- INFO_ONLY -->"


def _classify_input(user_message: str, topic_index: int) -> str:
    """Classify user input as QUESTION or CUSTOM_INPUT via Sonnet.

    Uses the default Sonnet model (not Haiku) for higher accuracy on
    advisor-framed questions like "in terms of X which Y would be best".
    Latency cost is minimal at max_tokens=5.
    """
    import boto3

    system_prompt, user_prompt = build_classifier_prompt(topic_index, user_message)
    try:
        bedrock = boto3.client("bedrock-runtime", region_name=AWS_REGION)
        body = json.dumps({
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": 5,
            "system": [
                {"type": "text", "text": system_prompt, "cache_control": {"type": "ephemeral"}},
            ],
            "messages": [{"role": "user", "content": user_prompt}],
        })
        resp = bedrock.invoke_model(
            modelId=BEDROCK_MODEL_ID,
            contentType="application/json",
            accept="application/json",
            body=body,
        )
        result = json.loads(resp["body"].read())
        text = "".join(
            b["text"] for b in result.get("content", []) if b.get("type") == "text"
        ).strip().upper()
        classification = "QUESTION" if "QUESTION" in text else "CUSTOM_INPUT"
    except Exception as exc:
        logger.warning(f"Classifier error, defaulting to CUSTOM_INPUT: {exc}")
        classification = "CUSTOM_INPUT"

    logger.info(f"Design lead classifier: topic={topic_index}, class={classification}")
    return classification


def _run_question_agent(user_message: str, topic_index: int) -> str:
    """Handle a question about the current spec topic."""
    prompt = build_question_prompt(topic_index)
    agent = Agent(
        model=create_strands_model(),
        system_prompt=prompt,
        callback_handler=None,
    )
    result = agent(user_message)
    text = extract_strands_text(result)
    text = text.replace(_INFO_ONLY_MARKER, "").rstrip()
    return f"{text}\n{_INFO_ONLY_MARKER}"


def _run_custom_input_agent(user_message: str, topic_index: int) -> str:
    """Handle a custom input answer to the current spec topic."""
    prompt = build_custom_input_prompt(topic_index)
    agent = Agent(
        model=create_strands_model(),
        system_prompt=prompt,
        callback_handler=None,
    )
    result = agent(user_message)
    return extract_strands_text(result)


def _run_design_lead_validation(user_message: str, topic_index: int) -> str:
    """Validate a custom text input against the current spec question."""
    if topic_index < 0:
        return "Invalid topic. Please select a predefined option or try again."
    # Clamp to last valid topic when all topics are complete (topic_index == len)
    if topic_index >= len(TOPIC_QUESTIONS):
        topic_index = len(TOPIC_QUESTIONS) - 1

    if is_obvious_question(user_message):
        return _run_question_agent(user_message, topic_index)

    numeric_error = validate_numeric_input(user_message, topic_index)
    if numeric_error:
        return numeric_error

    classification = _classify_input(user_message, topic_index)

    if classification == "QUESTION":
        return _run_question_agent(user_message, topic_index)
    return _run_custom_input_agent(user_message, topic_index)


@app.entrypoint
async def design_lead_handler(payload: dict, context: RequestContext):
    """Handle a Design Lead invocation."""
    message = payload.get("message", "")
    agent_type = payload.get("agent_type", "design-lead")

    if agent_type != "design-lead":
        yield {"type": "error", "message": f"Wrong runtime: expected design-lead, got {agent_type}"}
        return

    if not message:
        yield {"type": "error", "message": "No message provided."}
        return
    if len(message) > MAX_MESSAGE_LENGTH:
        yield {"type": "error", "message": f"Message too long ({len(message)} chars, max {MAX_MESSAGE_LENGTH})."}
        return

    msg_id = f"msg-{uuid.uuid4().hex[:8]}"
    yield {"type": "response_start", "messageId": msg_id}

    topic_index = payload.get("topic_index", 0)
    logger.info("Design lead payload: topic_index=%s message=%s", topic_index, message[:80])
    try:
        response = await asyncio.to_thread(
            _run_design_lead_validation, message, topic_index
        )
    except Exception as exc:
        yield {"type": "error", "message": f"Design lead error: {str(exc)[:500]}"}
        return

    yield {"type": "response_delta", "content": response}
    yield {"type": "response", "content": response, "messageId": msg_id}
    yield {"type": "response_complete"}


if __name__ == "__main__":
    app.run()
