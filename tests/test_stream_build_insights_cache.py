"""Regression tests for Build Insights handling in lambda/stream_build/index.mjs.

Two invariants:

1. The build-insights branch must NOT call the OUTPUT guardrail.
   Insights legitimately quotes back the player's own generated code in
   the "What Worked / What to Change" breakdown, which trips the
   `code-generation-requests` topic policy. INPUT guardrail still runs
   on follow-up questions, and the upstream race-engineer build path is
   the only legitimate code-emission route.

2. The cache-hit fast path must remain — DDB-cached insights must still
   be returned without re-invoking the agent.

Because stream_build is a Node Lambda with no JS test harness in this
repo, we validate the structural invariants by parsing the source.
"""

import os
import re

INDEX_PATH = os.path.join(
    os.path.dirname(__file__), "..", "lambda", "stream_build", "index.mjs"
)


def _read_source() -> str:
    with open(INDEX_PATH, encoding="utf-8") as f:
        return f.read()


def _extract_insights_block(src: str) -> str:
    """Return the build-insights branch (mode === 'build-insights') body."""
    start = src.index('mode === "build-insights"')
    # Find the next occurrence of the next mode handler or end-of-handler comment
    end_markers = ["// ---- Build mode (original path) ----"]
    end = min((src.index(m, start) for m in end_markers if m in src[start:]), default=len(src))
    return src[start:end]


class TestInsightsCacheHitFastPath:
    def test_cache_hit_branch_still_serves_cached_insights(self):
        src = _read_source()
        block = _extract_insights_block(src)
        assert "build insights cache hit" in block.lower()
        assert "ProjectionExpression: \"build_insights\"" in block


class TestInsightsOutputGuardrailDisabled:
    """The build-insights branch must NOT call the OUTPUT guardrail.

    Insights legitimately quotes back the player's own generated code (e.g.
    in a "What Worked / What to Change" breakdown), which trips the
    `code-generation-requests` topic policy. INPUT guardrail still runs on
    follow-up questions, and the upstream race-engineer build path is the
    only legitimate code-emission route.
    """

    def test_no_output_guardrail_call_in_insights_branch(self):
        src = _read_source()
        block = _extract_insights_block(src)
        # No checkGuardrail(..., "OUTPUT") call inside the insights branch.
        match = re.search(r'checkGuardrail\([^)]*?"OUTPUT"', block)
        assert match is None, (
            "build-insights mode must not invoke the OUTPUT guardrail — it "
            "blocks legitimate quoting of player-generated code in the "
            "insights breakdown."
        )

    def test_input_guardrail_still_runs_on_followup(self):
        """Follow-up questions must still go through the INPUT guardrail."""
        src = _read_source()
        block = _extract_insights_block(src)
        # The user-message INPUT check must remain on non-sentinel messages
        assert 'checkGuardrail(chatMessage)' in block, (
            "INPUT guardrail on follow-up chatMessage must remain to block "
            "jailbreaks via the insights chat box."
        )
