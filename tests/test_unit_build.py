"""Unit tests for build mode: SSE parsing, BuildEventAccumulator, poll serialization."""

import os
import sys
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lambda"))


# ================================================================
# agentcore._process_sse_line
# ================================================================

class TestProcessSseLine:
    """Tests for _process_sse_line in agentcore.py."""

    def setup_method(self):
        from shared.agentcore import _process_sse_line
        self.process = _process_sse_line

    def test_response_delta_appends(self):
        line = 'data: {"type": "response_delta", "content": "hello"}'
        result = self.process(line, "", None)
        assert result == "hello"

    def test_response_delta_accumulates(self):
        line = 'data: {"type": "response_delta", "content": " world"}'
        result = self.process(line, "hello", None)
        assert result == "hello world"

    def test_response_sets_full_text_when_empty(self):
        line = 'data: {"type": "response", "content": "full response"}'
        result = self.process(line, "", None)
        assert result == "full response"

    def test_response_overwrites_partial_delta_with_authoritative_content(self):
        """The response event is authoritative (contains full_response from agent).
        It must replace partial response_delta accumulation to preserve race results."""
        line = 'data: {"type": "response", "content": "full response with ---RACE_RESULTS_START---[...]---RACE_RESULTS_END---"}'
        result = self.process(line, "Build complete. 24/24 scenarios valid.", None)
        assert "RACE_RESULTS_START" in result

    def test_response_event_replaces_delta_accumulation(self):
        """Simulates the early-exit flow: response_delta sets short text,
        then response event arrives with full text including race results."""
        delta_line = 'data: {"type": "response_delta", "content": "Build complete."}'
        full_text = self.process(delta_line, "", None)
        assert full_text == "Build complete."

        response_line = 'data: {"type": "response", "content": "Results block\\n---RACE_RESULTS_START---[{\\\"valid\\\": true}]---RACE_RESULTS_END---\\nBuild complete."}'
        full_text = self.process(response_line, full_text, None)
        assert "RACE_RESULTS_START" in full_text

    def test_build_event_calls_callback(self):
        cb = MagicMock()
        line = 'data: {"type": "build_event", "event_type": "file_write", "path": "main.py"}'
        result = self.process(line, "text", cb)
        assert result == "text"  # unchanged
        cb.assert_called_once()
        event = cb.call_args[0][0]
        assert event["type"] == "build_event"
        assert event["event_type"] == "file_write"
        assert event["path"] == "main.py"

    def test_build_event_no_callback_is_noop(self):
        line = 'data: {"type": "build_event", "event_type": "code_exec"}'
        result = self.process(line, "text", None)
        assert result == "text"

    def test_error_raises_runtime_error(self):
        line = 'data: {"error": "something broke"}'
        with pytest.raises(RuntimeError, match="something broke"):
            self.process(line, "", None)

    def test_non_data_line_ignored(self):
        result = self.process("event: ping", "existing", None)
        assert result == "existing"

    def test_empty_line_ignored(self):
        result = self.process("", "existing", None)
        assert result == "existing"

    def test_invalid_json_ignored(self):
        result = self.process("data: {bad json", "existing", None)
        assert result == "existing"

    def test_unknown_type_ignored(self):
        line = 'data: {"type": "unknown_event"}'
        result = self.process(line, "existing", None)
        assert result == "existing"

    def test_response_delta_empty_content(self):
        line = 'data: {"type": "response_delta", "content": ""}'
        result = self.process(line, "existing", None)
        assert result == "existing"


# ================================================================
# BuildEventAccumulator
# ================================================================

class TestBuildEventAccumulator:
    """Tests for BuildEventAccumulator in message_process/handler.py."""

    def setup_method(self):
        from message_process.handler import BuildEventAccumulator
        self.AccCls = BuildEventAccumulator

    @patch("message_process.handler.append_build_events")
    def test_text_delta_appended_to_output(self, mock_append):
        acc = self.AccCls("team1", "GEN#123")
        acc.on_event({"type": "build_event", "event_type": "text_delta", "content": "hello "})
        acc.on_event({"type": "build_event", "event_type": "text_delta", "content": "world"})
        acc.flush_final()
        # First event triggers an immediate flush; flush_final flushes the rest.
        assert mock_append.call_count >= 1
        # The last call should carry the full accumulated output.
        last_args = mock_append.call_args_list[-1][0]
        assert last_args[0] == "team1"
        assert last_args[1] == "GEN#123"
        assert last_args[2] == []  # no non-text events in final batch
        assert last_args[3] == "hello world"

    @patch("message_process.handler.append_build_events")
    def test_tool_events_accumulated(self, mock_append):
        acc = self.AccCls("team1", "GEN#123")
        acc.on_event({"type": "build_event", "event_type": "file_write", "path": "a.py", "line_count": 10})
        acc.on_event({"type": "build_event", "event_type": "code_exec", "snippet": "print(1)"})
        acc.flush_final()
        # First event triggers immediate flush (file_write flushed alone).
        # Subsequent events flush at threshold or on flush_final.
        # Collect all events across all flush calls.
        all_events = []
        for call in mock_append.call_args_list:
            all_events.extend(call[0][2])
        assert len(all_events) == 2
        assert all_events[0]["event_type"] == "file_write"
        assert all_events[0]["path"] == "a.py"
        assert all_events[1]["event_type"] == "code_exec"

    @patch("message_process.handler.append_build_events")
    def test_auto_flush_at_threshold(self, mock_append):
        acc = self.AccCls("team1", "GEN#123")
        # First event triggers an immediate flush (1 event alone).
        # Events 1-4 accumulate without flushing (pending stays at 4 < threshold=5).
        for i in range(5):
            acc.on_event({"type": "build_event", "event_type": "file_write", "path": f"f{i}.py", "line_count": 1})
        assert mock_append.call_count == 1
        first_events = mock_append.call_args_list[0][0][2]
        assert len(first_events) == 1  # only the first event flushed immediately

        # Adding the 5th pending event (events 1-4 = 4 pending, +1 = 5) triggers threshold flush.
        acc.on_event({"type": "build_event", "event_type": "code_exec", "snippet": "x"})
        assert mock_append.call_count == 2
        second_events = mock_append.call_args_list[1][0][2]
        assert len(second_events) == 5  # events f1-f4 + code_exec

        # flush_final: pending is empty but _current_output has accumulated narration text,
        # so one more flush call is made to persist the narration.
        acc.flush_final()
        assert mock_append.call_count == 3
        final_events = mock_append.call_args_list[2][0][2]
        assert final_events == []  # no pending tool events, just narration text

    @patch("message_process.handler.append_build_events")
    def test_flush_final_noop_when_empty(self, mock_append):
        acc = self.AccCls("team1", "GEN#123")
        acc.flush_final()
        mock_append.assert_not_called()

    @patch("message_process.handler.append_build_events")
    def test_type_field_stripped_from_events(self, mock_append):
        acc = self.AccCls("team1", "GEN#123")
        acc.on_event({"type": "build_event", "event_type": "code_result", "success": True, "stdout": "ok"})
        acc.flush_final()
        events = mock_append.call_args_list[0][0][2]
        assert "type" not in events[0]
        assert events[0]["event_type"] == "code_result"
        assert events[0]["success"] is True

    @patch("message_process.handler.append_build_events")
    def test_mixed_text_and_tool_events(self, mock_append):
        acc = self.AccCls("team1", "GEN#123")
        acc.on_event({"type": "build_event", "event_type": "text_delta", "content": "Writing code..."})
        acc.on_event({"type": "build_event", "event_type": "file_write", "path": "main.py", "line_count": 50})
        acc.on_event({"type": "build_event", "event_type": "text_delta", "content": " Running tests..."})
        acc.on_event({"type": "build_event", "event_type": "code_exec", "snippet": "pytest"})
        acc.flush_final()
        # Collect all tool events across all flush calls
        all_events = []
        for c in mock_append.call_args_list:
            all_events.extend(c[0][2])
        assert all_events == [
            {"event_type": "file_write", "path": "main.py", "line_count": 50},
            {"event_type": "code_exec", "snippet": "pytest"},
        ]
        # current_output in the final flush includes text_delta content AND narrations from tool events
        final_output = mock_append.call_args_list[-1][0][3]
        assert "Writing code..." in final_output
        assert "Running tests..." in final_output
        assert "Writing main.py (50 lines)" in final_output  # narration from file_write
        assert "pytest" in final_output  # narration from code_exec

    @patch("shared.db.append_build_events", side_effect=Exception("DDB error"))
    def test_flush_error_does_not_raise(self, mock_append):
        acc = self.AccCls("team1", "GEN#123")
        acc.on_event({"type": "build_event", "event_type": "file_write", "path": "a.py", "line_count": 1})
        # Should not raise
        acc.flush_final()


# ================================================================
# _serialize_generations (poll handler)
# ================================================================

class TestSerializeGenerations:
    """Tests for _serialize_generations in poll/handler.py."""

    def setup_method(self):
        from poll.handler import _serialize_generations
        self.serialize = _serialize_generations

    def test_empty_list(self):
        assert self.serialize([]) == []

    def test_running_gen_includes_build_events(self):
        items = [{
            "sk": "GEN#2025-01-01T00:00:00.000000#abc",
            "version": 1,
            "status": "running",
            "tokens_used": 0,
            "started_at": "2025-01-01T00:00:00.000000",
            "completed_at": "",
            "summary": "",
            "error": "",
            "build_events": [{"event_type": "file_write", "path": "a.py"}],
            "current_output": "Working...",
        }]
        result = self.serialize(items)
        assert len(result) == 1
        assert result[0]["status"] == "running"
        assert "build_events" in result[0]
        assert result[0]["current_output"] == "Working..."
        assert "response" not in result[0]

    def test_complete_gen_includes_response(self):
        items = [{
            "sk": "GEN#2025-01-01T00:00:00.000000#abc",
            "version": 1,
            "status": "complete",
            "tokens_used": 50000,
            "started_at": "2025-01-01T00:00:00.000000",
            "completed_at": "2025-01-01T00:05:00.000000",
            "summary": "Built successfully",
            "response": "# Race Results\n...",
            "error": "",
            "build_events": [{"event_type": "file_write"}],
            "current_output": "Done",
        }]
        result = self.serialize(items)
        assert len(result) == 1
        assert result[0]["status"] == "complete"
        assert result[0]["response"] == "# Race Results\n..."
        # build_events and current_output are always included (used for Build Log / Build Q&A)
        assert "build_events" in result[0]
        assert "current_output" in result[0]

    def test_failed_gen_no_response_or_events(self):
        items = [{
            "sk": "GEN#2025-01-01T00:00:00.000000#abc",
            "version": 1,
            "status": "failed",
            "tokens_used": 0,
            "started_at": "2025-01-01T00:00:00.000000",
            "completed_at": "",
            "summary": "",
            "error": "AgentCore error",
        }]
        result = self.serialize(items)
        assert result[0]["error"] == "AgentCore error"
        # build_events is always included (empty list for failed gen)
        assert result[0]["build_events"] == []
        assert "response" not in result[0]

    def test_sorted_newest_first(self):
        items = [
            {"sk": "GEN#2025-01-01T00:00:00#a", "version": 1, "status": "complete",
             "tokens_used": 100, "started_at": "", "completed_at": "", "summary": "v1", "error": "", "response": "r1"},
            {"sk": "GEN#2025-01-03T00:00:00#c", "version": 3, "status": "complete",
             "tokens_used": 300, "started_at": "", "completed_at": "", "summary": "v3", "error": "", "response": "r3"},
            {"sk": "GEN#2025-01-02T00:00:00#b", "version": 2, "status": "complete",
             "tokens_used": 200, "started_at": "", "completed_at": "", "summary": "v2", "error": "", "response": "r2"},
        ]
        result = self.serialize(items)
        assert [r["version"] for r in result] == [3, 2, 1]

    def test_max_five_returned(self):
        items = [
            {"sk": f"GEN#2025-01-{i:02d}T00:00:00#x", "version": i, "status": "complete",
             "tokens_used": 0, "started_at": "", "completed_at": "", "summary": "", "error": "", "response": ""}
            for i in range(1, 8)
        ]
        result = self.serialize(items)
        assert len(result) == 5
        # Should be the 5 newest (versions 7, 6, 5, 4, 3)
        assert result[0]["version"] == 7

    def test_decimal_conversion(self):
        """DDB returns Decimal values — ensure they're converted to int."""
        from decimal import Decimal
        items = [{
            "sk": "GEN#2025-01-01T00:00:00#a",
            "version": Decimal("2"),
            "status": "complete",
            "tokens_used": Decimal("45000"),
            "started_at": "",
            "completed_at": "",
            "summary": "done",
            "error": "",
            "response": "result",
        }]
        result = self.serialize(items)
        assert result[0]["version"] == 2
        assert isinstance(result[0]["version"], int)
        assert result[0]["tokens_used"] == 45000
        assert isinstance(result[0]["tokens_used"], int)

    def test_complete_gen_includes_build_insights(self):
        """build_insights should be included for complete builds that have it."""
        items = [{
            "sk": "GEN#2025-01-01T00:00:00#a",
            "version": 1,
            "status": "complete",
            "tokens_used": 50000,
            "started_at": "2025-01-01T00:00:00",
            "completed_at": "2025-01-01T00:05:00",
            "summary": "Built successfully",
            "response": "# Race Results",
            "error": "",
            "build_insights": "## Key Insights\n- Your strategy was too conservative",
        }]
        result = self.serialize(items)
        assert result[0]["build_insights"] == "## Key Insights\n- Your strategy was too conservative"

    def test_complete_gen_without_build_insights_omits_field(self):
        """Complete builds without build_insights should not have the field."""
        items = [{
            "sk": "GEN#2025-01-01T00:00:00#a",
            "version": 1,
            "status": "complete",
            "tokens_used": 50000,
            "started_at": "2025-01-01T00:00:00",
            "completed_at": "2025-01-01T00:05:00",
            "summary": "Built successfully",
            "response": "# Race Results",
            "error": "",
        }]
        result = self.serialize(items)
        assert "build_insights" not in result[0]

    def test_running_gen_does_not_include_build_insights(self):
        """Running builds should not include build_insights even if present."""
        items = [{
            "sk": "GEN#2025-01-01T00:00:00#a",
            "version": 1,
            "status": "running",
            "tokens_used": 0,
            "started_at": "2025-01-01T00:00:00",
            "completed_at": "",
            "summary": "",
            "error": "",
            "build_insights": "stale insights",
        }]
        result = self.serialize(items)
        assert "build_insights" not in result[0]


class TestBuildInsightsSummary:
    """Tests for _build_insights_summary — lightweight extraction for spec phase."""

    def setup_method(self):
        from poll.handler import _build_insights_summary
        self.summarize = _build_insights_summary

    def test_empty_list(self):
        assert self.summarize([]) == []

    def test_extracts_insights_from_complete_builds(self):
        items = [
            {"sk": "GEN#2025-01-01T00:00:00#a", "version": 1, "status": "complete",
             "build_insights": "## Build 1 analysis"},
            {"sk": "GEN#2025-01-02T00:00:00#b", "version": 2, "status": "complete",
             "build_insights": "## Build 2 analysis"},
        ]
        result = self.summarize(items)
        assert len(result) == 2
        assert result[0] == {"sk": "GEN#2025-01-01T00:00:00#a", "version": 1, "build_insights": "## Build 1 analysis"}
        assert result[1] == {"sk": "GEN#2025-01-02T00:00:00#b", "version": 2, "build_insights": "## Build 2 analysis"}

    def test_sorted_by_version_ascending(self):
        items = [
            {"sk": "GEN#2025-01-02T00:00:00#b", "version": 2, "status": "complete",
             "build_insights": "second"},
            {"sk": "GEN#2025-01-01T00:00:00#a", "version": 1, "status": "complete",
             "build_insights": "first"},
        ]
        result = self.summarize(items)
        assert result[0]["version"] == 1
        assert result[1]["version"] == 2

    def test_excludes_builds_without_insights(self):
        items = [
            {"sk": "GEN#a", "version": 1, "status": "complete"},
            {"sk": "GEN#b", "version": 2, "status": "complete", "build_insights": "has insights"},
        ]
        result = self.summarize(items)
        assert len(result) == 1
        assert result[0]["version"] == 2

    def test_excludes_non_complete_builds(self):
        items = [
            {"sk": "GEN#a", "version": 1, "status": "running", "build_insights": "stale"},
            {"sk": "GEN#b", "version": 2, "status": "failed", "build_insights": "stale"},
            {"sk": "GEN#c", "version": 3, "status": "complete", "build_insights": "valid"},
        ]
        result = self.summarize(items)
        assert len(result) == 1
        assert result[0]["version"] == 3


# ================================================================
# db.append_build_events
# ================================================================

class TestAppendBuildEvents:
    """Tests for append_build_events in db.py — mocks DDB."""

    @patch("shared.db._get_table")
    def test_appends_events_and_output(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table

        from shared.db import append_build_events
        events = [{"event_type": "file_write", "path": "a.py"}]
        append_build_events("team1", "GEN#123", events, "Working...")

        mock_table.update_item.assert_called_once()
        call_kwargs = mock_table.update_item.call_args[1]
        assert "list_append" in call_kwargs["UpdateExpression"]
        assert call_kwargs["ExpressionAttributeValues"][":out"] == "Working..."
        assert call_kwargs["ExpressionAttributeValues"][":evts"] == events

    @patch("shared.db._get_table")
    def test_output_only_no_events(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table

        from shared.db import append_build_events
        append_build_events("team1", "GEN#123", [], "Just text")

        call_kwargs = mock_table.update_item.call_args[1]
        assert "list_append" not in call_kwargs["UpdateExpression"]
        assert ":out" in call_kwargs["ExpressionAttributeValues"]

    @patch("shared.db._get_table")
    def test_noop_when_both_empty(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table

        from shared.db import append_build_events
        append_build_events("team1", "GEN#123", [], "")

        mock_table.update_item.assert_not_called()

    @patch("shared.db._get_table")
    def test_caps_at_max_events(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table

        from shared.db import append_build_events, MAX_BUILD_EVENTS
        events = [{"event_type": "file_write", "path": f"f{i}.py"} for i in range(300)]
        append_build_events("team1", "GEN#123", events, "")

        call_kwargs = mock_table.update_item.call_args[1]
        sent_events = call_kwargs["ExpressionAttributeValues"][":evts"]
        assert len(sent_events) == MAX_BUILD_EVENTS


# ================================================================
# db.put_generation includes build fields
# ================================================================

class TestPutGenerationBuildFields:

    @patch("shared.db._get_table")
    def test_generation_has_build_events_and_output(self, mock_get_table):
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table

        from shared.db import put_generation
        put_generation("team1", 1)

        put_call = mock_table.put_item.call_args[1]
        item = put_call["Item"]
        assert item["build_events"] == []
        assert isinstance(item["current_output"], str)  # initial placeholder text
        assert item["status"] == "running"


# ================================================================
# _summarise_thinking  (race-engineer narration helpers)
# ================================================================

# The race-engineer agent runs in a container, so we mock claude_agent_sdk
# and bedrock_agentcore at import time, then import the helpers.

@pytest.fixture(scope="module")
def narration_helpers():
    """Import narration helpers from race-engineer/main.py with mocked deps."""
    agent_path = os.path.join(os.path.dirname(__file__), "..", "agents", "race-engineer")
    # Clear cached prompts package (may be build-insights') so we pick up race-engineer's
    for _k in list(sys.modules):
        if _k == "prompts" or _k.startswith("prompts."):
            del sys.modules[_k]
    # Mock container-only deps
    mock_claude_sdk = MagicMock()
    mock_agentcore = MagicMock()
    mock_agentcore_runtime = MagicMock()
    mock_agentcore_context = MagicMock()
    with patch.dict(sys.modules, {
        "claude_agent_sdk": mock_claude_sdk,
        "bedrock_agentcore": mock_agentcore,
        "bedrock_agentcore.runtime": mock_agentcore_runtime,
        "bedrock_agentcore.runtime.context": mock_agentcore_context,
    }):
        # Add agent paths so local imports resolve
        sys.path.insert(0, agent_path)
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "agents"))
        try:
            from main import _summarise_thinking, _parse_bash_result
        finally:
            sys.path.pop(0)
            sys.path.pop(0)
    return _summarise_thinking, _parse_bash_result


class TestSummariseThinking:
    """Tests for _summarise_thinking — extracts first sentence from agent text."""

    def test_simple_sentence(self, narration_helpers):
        summarise, _ = narration_helpers
        result = summarise("I'll analyze the weather data and adjust tyre strategy. Then I'll run tests.")
        assert result == "I'll analyze the weather data and adjust tyre strategy"

    def test_strips_markdown_bold(self, narration_helpers):
        summarise, _ = narration_helpers
        result = summarise("**Planning** a heuristic approach with weather adaptation. More details follow.")
        assert result is not None
        assert "**" not in result

    def test_strips_markdown_headings(self, narration_helpers):
        summarise, _ = narration_helpers
        result = summarise("## Strategy Analysis — examining weather data\nLet me examine the scenarios carefully.")
        assert result is not None
        assert "##" not in result

    def test_strips_backticks(self, narration_helpers):
        summarise, _ = narration_helpers
        result = summarise("Using `sim_engine.py` to validate the approach. More work needed.")
        assert result is not None
        assert "`" not in result

    def test_returns_none_for_short_text(self, narration_helpers):
        summarise, _ = narration_helpers
        assert summarise("OK") is None
        assert summarise("Done.") is None
        assert summarise("Short text") is None  # 10 chars < 12 min

    def test_short_but_useful_text_accepted(self, narration_helpers):
        """Lines like 'Fixing tyre logic' (17 chars) should pass the min threshold."""
        summarise, _ = narration_helpers
        result = summarise("Fixing tyre logic")
        assert result == "Fixing tyre logic"

    def test_returns_none_for_code_fence(self, narration_helpers):
        summarise, _ = narration_helpers
        assert summarise("```python\ndef foo():\n    pass\n```") is None

    def test_caps_at_150_chars(self, narration_helpers):
        summarise, _ = narration_helpers
        long_text = "A" * 200 + ". Second sentence."
        result = summarise(long_text)
        assert result is not None
        assert len(result) <= 150

    def test_two_short_sentences_chained(self, narration_helpers):
        """When first sentence is short (<= 40 chars), chain up to 2 sentences."""
        summarise, _ = narration_helpers
        result = summarise("Fixing the tyre logic. Adding rain check for wet conditions.")
        assert result == "Fixing the tyre logic. Adding rain check for wet conditions"

    def test_long_first_sentence_not_chained(self, narration_helpers):
        """When first sentence is long (> 40 chars), don't chain."""
        summarise, _ = narration_helpers
        result = summarise("I'll analyze the weather data and adjust tyre strategy. Then I'll run tests.")
        assert result == "I'll analyze the weather data and adjust tyre strategy"

    def test_newline_split(self, narration_helpers):
        summarise, _ = narration_helpers
        result = summarise("Adjusting tyre degradation for wet conditions\nNow writing the updated code")
        assert result == "Adjusting tyre degradation for wet conditions"

    def test_empty_string(self, narration_helpers):
        summarise, _ = narration_helpers
        assert summarise("") is None

    def test_whitespace_only(self, narration_helpers):
        summarise, _ = narration_helpers
        assert summarise("   \n\n  ") is None


class TestParseBashResult:
    """Tests for _parse_bash_result — extracts test results from stdout."""

    def test_championship_summary_all_valid(self, narration_helpers):
        _, parse = narration_helpers
        stdout = "Running tests...\nChampionship Summary: 24/24 valid\nAll scenarios passed!"
        result = parse(stdout)
        assert result["success"] is True
        assert result["valid_count"] == 24
        assert result["total_count"] == 24

    def test_championship_summary_partial(self, narration_helpers):
        _, parse = narration_helpers
        stdout = "Championship Summary: 14/24 valid\nSome failures"
        result = parse(stdout)
        assert result["success"] is True  # not an error, just partial
        assert result["valid_count"] == 14
        assert result["total_count"] == 24

    def test_traceback_detected(self, narration_helpers):
        _, parse = narration_helpers
        stdout = "Traceback (most recent call last):\n  File \"test.py\", line 5\nNameError: name 'x' is not defined"
        result = parse(stdout)
        assert result["success"] is False
        assert "NameError" in result["summary"]

    def test_syntax_error_detected(self, narration_helpers):
        _, parse = narration_helpers
        stdout = "  File \"strategy.py\", line 10\n    def foo(\nSyntaxError: unexpected EOF"
        result = parse(stdout)
        assert result["success"] is False
        assert "SyntaxError" in result["summary"]

    def test_generic_error(self, narration_helpers):
        _, parse = narration_helpers
        stdout = "Error: module not found"
        result = parse(stdout)
        assert result["success"] is False

    def test_clean_output(self, narration_helpers):
        _, parse = narration_helpers
        stdout = "All tests passed successfully"
        result = parse(stdout)
        assert result["success"] is True
        assert result["summary"] == "All tests passed successfully"

    def test_empty_stdout(self, narration_helpers):
        _, parse = narration_helpers
        result = parse("")
        assert result["success"] is True
        assert result["summary"] == ""

    def test_summary_capped_at_100_chars(self, narration_helpers):
        _, parse = narration_helpers
        result = parse("A" * 200)
        assert len(result["summary"]) <= 100


# ================================================================
# Prompt invariant tests (build_race_engineer_prompt)
# ================================================================

@pytest.fixture(scope="module")
def prompt_builder():
    """Import build_race_engineer_prompt with mocked container deps."""
    agent_path = os.path.join(os.path.dirname(__file__), "..", "agents", "race-engineer")
    mock_claude_sdk = MagicMock()
    mock_agentcore = MagicMock()
    mock_agentcore_runtime = MagicMock()
    mock_agentcore_context = MagicMock()
    # Clear cached prompts package (may be build-insights') so we pick up race-engineer's
    for _k in list(sys.modules):
        if _k == "prompts" or _k.startswith("prompts."):
            del sys.modules[_k]
    with patch.dict(sys.modules, {
        "claude_agent_sdk": mock_claude_sdk,
        "bedrock_agentcore": mock_agentcore,
        "bedrock_agentcore.runtime": mock_agentcore_runtime,
        "bedrock_agentcore.runtime.context": mock_agentcore_context,
    }):
        sys.path.insert(0, agent_path)
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "agents"))
        try:
            from prompts.code_builder import build_race_engineer_prompt
        finally:
            sys.path.pop(0)
            sys.path.pop(0)
    return build_race_engineer_prompt


_ALL_COMBOS = [
    ("Heuristic", "Diff & Review"),
    ("Heuristic", "TDD"),
    ("LLM-based", "Diff & Review"),
    ("LLM-based", "TDD"),
    ("Dynamic Programming", "Diff & Review"),
    ("Dynamic Programming", "TDD"),
    ("Enumerate & Simulate", "Diff & Review"),
    ("Enumerate & Simulate", "TDD"),
]


class TestPromptInvariants:
    """Ensure critical directives survive prompt changes."""

    @pytest.mark.parametrize("approach,methodology", _ALL_COMBOS)
    def test_fuel_formula_present(self, prompt_builder, approach, methodology):
        prompt = prompt_builder(approach, methodology)
        assert 'scenario["total_laps"] * scenario["fuel_kg_per_lap"] + 0.5' in prompt

    @pytest.mark.parametrize("approach,methodology", _ALL_COMBOS)
    def test_weather_windows_key(self, prompt_builder, approach, methodology):
        prompt = prompt_builder(approach, methodology)
        assert '"weather_windows"' in prompt
        assert '"type" == "rain"' in prompt or 'w["type"] == "rain"' in prompt

    @pytest.mark.parametrize("approach,methodology", _ALL_COMBOS)
    def test_two_dry_compound_rule(self, prompt_builder, approach, methodology):
        prompt = prompt_builder(approach, methodology)
        assert "2" in prompt and "dry" in prompt.lower() and "compound" in prompt.lower()

    def test_no_scenario_dict_block(self, prompt_builder):
        """The redundant scenario dict structure block should be removed."""
        prompt = prompt_builder("Heuristic", "Diff & Review")
        assert '"base_lap_time": 93.5' not in prompt
        assert '"fuel_effect_per_kg": 0.025' not in prompt

    @pytest.mark.parametrize("methodology", ["TDD"])
    def test_tdd_split_instruction(self, prompt_builder, methodology):
        """TDD methodology should instruct writing test file ONLY in turn 1."""
        prompt = prompt_builder("Heuristic", methodology)
        assert "Write test file ONLY" in prompt or "test_strategy_tdd.py` ONLY" in prompt

    def test_conciseness_directive(self, prompt_builder):
        """Prompt should contain output conciseness directive."""
        prompt = prompt_builder("Heuristic", "Diff & Review")
        assert "Output ONLY tool calls" in prompt or "No prose, no explanations" in prompt

    @pytest.mark.parametrize("approach,methodology", _ALL_COMBOS)
    def test_banned_scenarios_import(self, prompt_builder, approach, methodology):
        """Prompt must warn against hallucinated SCENARIOS import."""
        prompt = prompt_builder(approach, methodology)
        assert "SCENARIOS" in prompt
        assert "does not exist" in prompt.lower() or "never import" in prompt.lower()

    @pytest.mark.parametrize("approach,methodology", _ALL_COMBOS)
    def test_scenario_key_corrections(self, prompt_builder, approach, methodology):
        """Prompt must include wrong→right key name mapping."""
        prompt = prompt_builder(approach, methodology)
        assert 'scenario["scenario_name"]' in prompt
        assert 'scenario["available_compounds"]' in prompt
        assert "WRONG" in prompt and "RIGHT" in prompt

    def test_validate_strategy_tuple_unpack(self, prompt_builder):
        """Prompt must show validate_strategy returns a tuple and how to unpack it."""
        prompt = prompt_builder("Enumerate & Simulate", "Diff & Review")
        assert "valid, errors = validate_strategy" in prompt
        assert "ALWAYS unpack" in prompt

    def test_enumerate_shows_validate_loop(self, prompt_builder):
        """Enumerate approach must show the validate+simulate loop with tuple unpacking."""
        prompt = prompt_builder("Enumerate & Simulate", "Diff & Review")
        assert "if valid:" in prompt
        assert 'result["dnf"]' in prompt

    @pytest.mark.parametrize("approach,methodology", _ALL_COMBOS)
    def test_no_investigative_commands_directive(self, prompt_builder, approach, methodology):
        """Prompt must explicitly ban diagnostic python -c commands and enforce fix-and-retest."""
        prompt = prompt_builder(approach, methodology)
        assert "python -c" in prompt

    @pytest.mark.parametrize("methodology", ["Diff & Review", "TDD"])
    def test_turn_budget_warning(self, prompt_builder, methodology):
        """Prompt must warn about limited turn budget to discourage wasting turns."""
        prompt = prompt_builder("Heuristic", methodology)
        assert "turn" in prompt.lower() and ("budget" in prompt.lower() or "limit" in prompt.lower() or "wast" in prompt.lower())


# ================================================================
# Race Engineer max_turns configuration
# ================================================================

class TestRaceEngineerConfig:
    """Tests for race-engineer agent configuration."""

    @pytest.fixture(autouse=True)
    def setup_mocks(self):
        agent_path = os.path.join(os.path.dirname(__file__), "..", "agents", "race-engineer")
        for _k in list(sys.modules):
            if _k == "prompts" or _k.startswith("prompts.") or _k == "main":
                del sys.modules[_k]
        mock_claude_sdk = MagicMock()
        mock_agentcore = MagicMock()
        mock_agentcore_runtime = MagicMock()
        mock_agentcore_context = MagicMock()
        with patch.dict(sys.modules, {
            "claude_agent_sdk": mock_claude_sdk,
            "bedrock_agentcore": mock_agentcore,
            "bedrock_agentcore.runtime": mock_agentcore_runtime,
            "bedrock_agentcore.runtime.context": mock_agentcore_context,
        }):
            sys.path.insert(0, agent_path)
            sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "agents"))
            try:
                import importlib
                import main as re_main
                importlib.reload(re_main)
                self.main_source = open(os.path.join(agent_path, "main.py")).read()
            finally:
                sys.path.pop(0)
                sys.path.pop(0)

    def test_max_turns_is_16(self):
        """max_turns should be 16 to give the agent enough room for fix-and-retest cycles."""
        assert "max_turns = 16" in self.main_source

    def test_usage_always_sent_in_response(self):
        """The response event must always include usage dict (even if empty) for token tracking.

        The usage must NOT be gated behind 'if usage:' — it should always be sent so the
        Lambda can use actual SDK token counts instead of falling back to crude estimates.
        """
        # Must have unconditional assignment (no 'if usage:' guard before it)
        lines = self.main_source.split("\n")
        for i, line in enumerate(lines):
            if 'response_event["usage"]' in line:
                # The line before must NOT be 'if usage:'
                if i > 0:
                    prev = lines[i - 1].strip()
                    assert prev != "if usage:", (
                        "usage must be sent unconditionally — remove the 'if usage:' guard"
                    )
                break
        else:
            raise AssertionError("response_event['usage'] not found in main.py")


# ================================================================
# invoke_agent retry with backoff
# ================================================================

class TestInvokeAgentRetry:
    """Tests for retry-with-backoff in invoke_agent."""

    @patch("shared.agentcore._get_runtime_arn", return_value="arn:aws:test:runtime/test")
    @patch("shared.agentcore._get_client")
    def test_succeeds_on_first_try(self, mock_get_client, _mock_arn):
        from shared.agentcore import invoke_agent
        mock_client = MagicMock()
        mock_body = MagicMock()
        mock_body.iter_chunks.return_value = [
            b'data: {"type": "response", "content": "hello"}\n',
        ]
        mock_client.invoke_agent_runtime.return_value = {"response": mock_body, "ResponseMetadata": {}}
        mock_get_client.return_value = mock_client

        text, tokens = invoke_agent("msg", "team", "session-123", agent_type="design-lead")
        assert text == "hello"
        assert mock_client.invoke_agent_runtime.call_count == 1

    @patch("shared.agentcore._get_runtime_arn", return_value="arn:aws:test:runtime/test")
    @patch("shared.agentcore.time.sleep")
    @patch("shared.agentcore._get_client")
    def test_retries_on_throttle_then_succeeds(self, mock_get_client, mock_sleep, _mock_arn):
        from shared.agentcore import invoke_agent
        from botocore.exceptions import ClientError

        throttle_error = ClientError(
            {"Error": {"Code": "ThrottlingException", "Message": "Rate exceeded"}},
            "InvokeAgentRuntime",
        )
        mock_client = MagicMock()
        mock_body = MagicMock()
        mock_body.iter_chunks.return_value = [
            b'data: {"type": "response", "content": "ok"}\n',
        ]
        mock_client.invoke_agent_runtime.side_effect = [
            throttle_error,
            throttle_error,
            {"response": mock_body, "ResponseMetadata": {}},
        ]
        mock_get_client.return_value = mock_client

        text, tokens = invoke_agent("msg", "team", "session-456", agent_type="design-lead")
        assert text == "ok"
        assert mock_client.invoke_agent_runtime.call_count == 3
        assert mock_sleep.call_count == 2
        # Verify exponential backoff delays increase
        delays = [c.args[0] for c in mock_sleep.call_args_list]
        assert delays[1] > delays[0]

    @patch("shared.agentcore._get_runtime_arn", return_value="arn:aws:test:runtime/test")
    @patch("shared.agentcore.time.sleep")
    @patch("shared.agentcore._get_client")
    def test_raises_after_max_retries(self, mock_get_client, mock_sleep, _mock_arn):
        from shared.agentcore import invoke_agent
        from botocore.exceptions import ClientError

        throttle_error = ClientError(
            {"Error": {"Code": "ThrottlingException", "Message": "Rate exceeded"}},
            "InvokeAgentRuntime",
        )
        mock_client = MagicMock()
        mock_client.invoke_agent_runtime.side_effect = throttle_error
        mock_get_client.return_value = mock_client

        with pytest.raises(ClientError):
            invoke_agent("msg", "team", "session-789", agent_type="design-lead")
        # Should have tried initial + retries
        assert mock_client.invoke_agent_runtime.call_count >= 3

    @patch("shared.agentcore._get_runtime_arn", return_value="arn:aws:test:runtime/test")
    @patch("shared.agentcore._get_client")
    def test_does_not_retry_non_throttle_errors(self, mock_get_client, _mock_arn):
        from shared.agentcore import invoke_agent
        from botocore.exceptions import ClientError

        access_error = ClientError(
            {"Error": {"Code": "AccessDeniedException", "Message": "Forbidden"}},
            "InvokeAgentRuntime",
        )
        mock_client = MagicMock()
        mock_client.invoke_agent_runtime.side_effect = access_error
        mock_get_client.return_value = mock_client

        with pytest.raises(ClientError):
            invoke_agent("msg", "team", "session-abc", agent_type="design-lead")
        assert mock_client.invoke_agent_runtime.call_count == 1
