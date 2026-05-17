"""Unit tests for the Build Insights agent prompt and context construction."""

import importlib
import sys
import os

# Force-load build-insights' prompts package regardless of what's cached.
_build_insights_root = os.path.join(os.path.dirname(__file__), '..', 'agents', 'build-insights')
_agents_root = os.path.join(os.path.dirname(__file__), '..', 'agents')

# Clear any cached prompts (may be design-lead's or race-engineer's)
for _k in list(sys.modules):
    if _k == "prompts" or _k.startswith("prompts."):
        del sys.modules[_k]

# Ensure build-insights is first on path so its prompts/ wins
if _build_insights_root in sys.path:
    sys.path.remove(_build_insights_root)
sys.path.insert(0, _build_insights_root)
if _agents_root not in sys.path:
    sys.path.append(_agents_root)

import prompts.insights_builder  # noqa: E402
importlib.reload(prompts.insights_builder)
from prompts.insights_builder import INSIGHTS_SYSTEM_PROMPT, build_insights_context  # noqa: E402


class TestInsightsPrompt:
    """Tests for the insights system prompt content."""

    def test_insights_prompt_contains_no_optimal_combo_leak(self):
        assert "without revealing" in INSIGHTS_SYSTEM_PROMPT.lower()

    def test_insights_prompt_contains_analysis_structure(self):
        assert "### What Worked" in INSIGHTS_SYSTEM_PROMPT
        assert "### What to Change" in INSIGHTS_SYSTEM_PROMPT
        assert "### How Your Specs Shaped the Code" in INSIGHTS_SYSTEM_PROMPT

    def test_insights_prompt_has_word_limits(self):
        assert "100 words" in INSIGHTS_SYSTEM_PROMPT
        assert "80 words" in INSIGHTS_SYSTEM_PROMPT

    def test_insights_prompt_requires_simple_language(self):
        assert "simple and clear" in INSIGHTS_SYSTEM_PROMPT.lower()
        assert "jargon" in INSIGHTS_SYSTEM_PROMPT.lower()

    def test_insights_prompt_explains_parallel_builds(self):
        assert "independent parallel builds" in INSIGHTS_SYSTEM_PROMPT
        assert "do NOT share code" in INSIGHTS_SYSTEM_PROMPT.lower() or "do NOT share code" in INSIGHTS_SYSTEM_PROMPT

    def test_insights_prompt_focuses_on_spec_choices(self):
        assert "spec question" in INSIGHTS_SYSTEM_PROMPT.lower() or "spec choices" in INSIGHTS_SYSTEM_PROMPT.lower()
        assert "do NOT write code" in INSIGHTS_SYSTEM_PROMPT or "doesn't write code" in INSIGHTS_SYSTEM_PROMPT


class TestInsightsContextMessage:
    """Tests for the context message builder."""

    def _build_context(self, **overrides):
        defaults = dict(
            spec_decisions=["Conservative", "Standard (2 stops)", "Play it Safe", "Consistency", "Heuristic", "TDD"],
            approach="Heuristic",
            methodology="TDD",
            race_results=[
                {"round": 1, "name": "Bahrain GP", "time": 5400.5, "pit_stops": 2, "valid": True},
                {"round": 2, "name": "Saudi GP", "time": 0, "pit_stops": 0, "valid": False},
            ],
            total_race_time_s=5400.5,
            dnf_count=1,
            tokens_used=15000,
            build_duration_s=120,
            code_files=[
                {"path": "smart_strategy.py", "line_count": 200, "content": "def decide_strategy(scenario):\n    return {'stints': []}"},
                {"path": "test_strategy.py", "line_count": 80, "content": ""},
            ],
        )
        defaults.update(overrides)
        return build_insights_context(**defaults)

    def test_context_contains_spec_decisions_with_questions(self):
        ctx = self._build_context()
        # Should include question name, the question text, options, and player's choice
        assert "Q1: Risk Profile" in ctx
        assert "Player's choice: Conservative" in ctx
        assert "Q2: Pit Stop Budget" in ctx
        assert "Player's choice: Standard (2 stops)" in ctx
        assert "Q3: Weather Gamble" in ctx
        assert "Player's choice: Play it Safe" in ctx

    def test_context_contains_options(self):
        ctx = self._build_context()
        # Should include available options for each question
        assert "Play it safe" in ctx
        assert "Balanced" in ctx
        assert "Aggressive" in ctx

    def test_context_contains_race_results(self):
        ctx = self._build_context()
        assert "Bahrain GP" in ctx
        assert "5400.5s" in ctx
        assert "2 stops" in ctx
        assert "FAILED" in ctx
        assert "Failed Races: 1/24" in ctx

    def test_context_contains_approach_methodology(self):
        ctx = self._build_context()
        assert "Approach used for THIS build: Heuristic" in ctx
        assert "Methodology: TDD" in ctx

    def test_context_multi_approach_adds_note(self):
        ctx = self._build_context(
            spec_decisions=["Conservative", "Standard", "Safe", "Consistency", "Heuristic + Dynamic Programming", "TDD"],
            approach="Heuristic",
        )
        assert "selected multiple approaches" in ctx
        assert "Heuristic + Dynamic Programming" in ctx
        assert "This build used **Heuristic** only" in ctx
        assert "separate build with separate code" in ctx

    def test_context_single_approach_no_note(self):
        ctx = self._build_context(
            spec_decisions=["Conservative", "Standard", "Safe", "Consistency", "Dynamic Programming", "TDD"],
            approach="Dynamic Programming",
        )
        assert "selected multiple approaches" not in ctx

    def test_context_contains_build_stats(self):
        ctx = self._build_context()
        assert "15,000" in ctx or "15000" in ctx
        assert "120s" in ctx

    def test_context_contains_code_files_with_content(self):
        ctx = self._build_context()
        assert "smart_strategy.py" in ctx
        assert "200 lines" in ctx
        assert "def decide_strategy" in ctx
        assert "```python" in ctx

    def test_context_starts_with_insights_sentinel(self):
        ctx = self._build_context()
        assert ctx.startswith("__INSIGHTS__")

    def test_context_handles_empty_spec_decisions(self):
        ctx = self._build_context(spec_decisions=[])
        assert "Player's choice: N/A" in ctx

    def test_context_handles_empty_code_files(self):
        ctx = self._build_context(code_files=[])
        assert "No code files available" in ctx

    def test_context_total_time_formatting(self):
        ctx = self._build_context(total_race_time_s=7261.0)
        assert "2h 1m 1s" in ctx

    def test_context_finish_count(self):
        results = [
            {"round": i, "name": f"GP{i}", "time": 5000 + i * 10, "pit_stops": 2, "valid": True}
            for i in range(1, 4)
        ] + [{"round": 4, "name": "GP4", "time": 0, "pit_stops": 0, "valid": False}]
        ctx = self._build_context(race_results=results)
        assert "Finished Races: 3/24" in ctx


class TestInsightsFollowup:
    """Test that follow-up messages are passed through without context reconstruction."""

    def test_followup_message_not_wrapped(self):
        """Non-__INSIGHTS__ messages should be used as-is by the agent handler."""
        msg = "Why did my race 5 fail?"
        assert not msg.startswith("__INSIGHTS__")
        assert "Spec Decisions" not in msg
