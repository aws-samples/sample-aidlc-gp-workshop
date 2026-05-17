"""Shared Bedrock Guardrail helpers."""

import logging
import os

import boto3

logger = logging.getLogger(__name__)

_client = None


def _client_or_none():
    global _client
    if _client is None:
        _client = boto3.client(
            "bedrock-runtime",
            region_name=os.environ.get("AWS_REGION", "us-west-2"),
        )
    return _client


def apply_guardrail(text: str, *, source: str) -> tuple[bool, str]:
    """Run Bedrock guardrail on text. Returns (blocked, text).

    Fail-closed: any exception is treated as blocked.
    If GUARDRAIL_ID/VERSION are unset, guardrail is skipped (returns
    (False, text)) so unit tests and local dev can bypass the check.
    """
    gid = os.environ.get("GUARDRAIL_ID", "")
    gver = os.environ.get("GUARDRAIL_VERSION", "")
    if not gid or not gver or not text:
        return False, text
    try:
        resp = _client_or_none().apply_guardrail(
            guardrailIdentifier=gid,
            guardrailVersion=gver,
            source=source,
            content=[{"text": {"text": text}}],
        )
    except Exception:
        logger.exception("Guardrail call failed (source=%s) — fail-closed", source)
        return True, "Response blocked by content policy."
    if resp.get("action") == "GUARDRAIL_INTERVENED":
        outputs = resp.get("outputs") or [{}]
        replacement = outputs[0].get("text") or "Response blocked by content policy."
        return True, replacement
    return False, text
