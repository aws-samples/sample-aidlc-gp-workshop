"""POST /teams/{team_id}/build-summary — generate an LLM-powered build summary."""

import json
import logging
import os
import sys

import boto3

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.db import _get_table, DecimalEncoder

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

BEDROCK_MODEL_ID = os.environ.get("BEDROCK_MODEL_ID", "us.anthropic.claude-sonnet-4-6")
_bedrock = None


def _get_bedrock():
    global _bedrock
    if _bedrock is None:
        _bedrock = boto3.client(
            "bedrock-runtime",
            region_name=os.environ.get("AWS_REGION", "us-west-2"),
        )
    return _bedrock


_SYSTEM_PROMPT = """\
You summarize AI Race Strategist build logs for a non-technical audience.

You receive the Race Engineer's full build narration. Produce a concise summary with these sections:

1. **Overview** — One sentence: what was built, which approach (Heuristic/DP/LLM/Enumerate), how many iterations.
2. **Challenges** — Bullet list of problems encountered during the build. Each bullet: short description of what went wrong. Max 5 bullets. If no problems, say "Clean build — no issues encountered."
3. **How they were fixed** — For each challenge above, one line explaining the fix. Match the order.
4. **Result** — Championship time and DNF count.

Rules:
- Max 150 words total.
- Use plain English, no code snippets or technical jargon.
- Write in past tense ("encountered", "fixed", "resolved").
- Use markdown bold for section headers only.
- Do NOT include any preamble or closing remarks.
"""


def handler(event, context):
    team_id = (event.get("pathParameters") or {}).get("team_id", "")
    if not team_id:
        return _response(400, {"error": "team_id required"})

    body = {}
    if event.get("body"):
        try:
            body = json.loads(event["body"])
        except (json.JSONDecodeError, TypeError):
            pass

    gen_sk = body.get("gen_sk", "")
    if not gen_sk:
        return _response(400, {"error": "gen_sk required"})

    # Read generation from DDB
    table = _get_table()
    resp = table.get_item(Key={"pk": f"TEAM#{team_id}", "sk": gen_sk})
    item = resp.get("Item")
    if not item:
        return _response(404, {"error": "Generation not found"})

    # Return cached summary if available
    cached = item.get("build_summary", "")
    if cached:
        return _response(200, {"summary": cached})

    response_text = item.get("response", "")
    if not response_text:
        return _response(400, {"error": "No build response to summarize"})

    approach = item.get("approach", "unknown")
    num_turns = item.get("num_turns", 0)
    total_time = item.get("total_race_time_s")
    dnf_count = item.get("dnf_count", 0)

    # Strip race results JSON and markdown tables to focus on narration
    narration = response_text
    rr_start = narration.find("---RACE_RESULTS_START---")
    if rr_start != -1:
        narration = narration[:rr_start]
    # Keep it under ~3000 chars to limit token usage
    if len(narration) > 3000:
        narration = narration[:3000] + "\n[...truncated]"

    context_line = f"Approach: {approach}, Iterations: {num_turns}"
    if total_time is not None:
        t = float(total_time)
        h, rem = divmod(t, 3600)
        m, s = divmod(rem, 60)
        context_line += f", Championship time: {int(h)}h {int(m)}min {s:.0f}s"
    if dnf_count:
        context_line += f", DNFs: {dnf_count}"
    else:
        context_line += ", DNFs: 0"

    user_message = f"Build metadata: {context_line}\n\nFull build narration:\n{narration}"

    try:
        bedrock = _get_bedrock()
        resp = bedrock.invoke_model(
            modelId=BEDROCK_MODEL_ID,
            body=json.dumps({
                "anthropic_version": "bedrock-2023-05-31",
                "max_tokens": 500,
                "system": _SYSTEM_PROMPT,
                "messages": [{"role": "user", "content": user_message}],
            }),
        )
        result = json.loads(resp["body"].read())
        summary = result["content"][0]["text"]
        logger.info("Generated summary for %s/%s (%d chars)", team_id, gen_sk, len(summary))

        # Cache the summary in DDB for future requests
        table.update_item(
            Key={"pk": f"TEAM#{team_id}", "sk": gen_sk},
            UpdateExpression="SET build_summary = :s",
            ExpressionAttributeValues={":s": summary},
        )

        return _response(200, {"summary": summary})

    except Exception as exc:
        logger.exception("Bedrock invocation failed")
        return _response(500, {"error": f"Summary generation failed: {str(exc)[:200]}"})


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
