"""Unit tests for the Design Lead classifier + specialist agents.

Tests build_classifier_prompt, build_question_prompt, build_custom_input_prompt,
routing logic, and _extract_strands_text — no live LLM calls.
"""

import io
import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

# Add agents/design-lead (for prompts) and agents/ (for agent_shared) to path.
_project_root = Path(__file__).resolve().parent.parent
_design_lead_root = str(_project_root / "agents" / "design-lead")
_agents_root = str(_project_root / "agents")
if _design_lead_root not in sys.path:
    sys.path.append(_design_lead_root)
if _agents_root not in sys.path:
    sys.path.append(_agents_root)

from prompts.prd_builder import (  # noqa: E402
    build_classifier_prompt,
    build_question_prompt,
    build_custom_input_prompt,
    is_obvious_question,
    validate_numeric_input,
    TOPIC_QUESTIONS,
)


class TestIsObviousQuestion:
    """Test is_obvious_question short-circuits the classifier for clear questions."""

    def test_what_does_this_mean(self):
        assert is_obvious_question("what does this mean?") is True

    def test_can_you_explain(self):
        assert is_obvious_question("can you explain?") is True

    def test_what_do_you_recommend(self):
        assert is_obvious_question("what do you recommend?") is True

    def test_im_not_sure(self):
        assert is_obvious_question("I'm not sure") is True

    def test_whats_the_difference(self):
        assert is_obvious_question("what's the difference?") is True

    def test_help(self):
        assert is_obvious_question("help") is True

    def test_bare_number_is_not_question(self):
        assert is_obvious_question("7") is False

    def test_option_text_is_not_question(self):
        assert is_obvious_question("aggressive") is False

    def test_sentence_answer_is_not_question(self):
        assert is_obvious_question("go with maximum attack") is False

    def test_case_insensitive(self):
        assert is_obvious_question("WHAT DOES THIS MEAN?") is True

    def test_why_question(self):
        assert is_obvious_question("why would I pick that?") is True

    def test_how_question(self):
        assert is_obvious_question("how does that work?") is True

    # -- Help-seeking phrases without trailing ? --
    def test_how_can_you_help_no_question_mark(self):
        assert is_obvious_question("how can you help") is True

    def test_how_can_you_help_me(self):
        assert is_obvious_question("how can you help me") is True

    def test_what_can_you_do(self):
        assert is_obvious_question("what can you do") is True

    def test_what_is_this(self):
        assert is_obvious_question("what is this") is True

    def test_can_you_explain_no_question_mark(self):
        assert is_obvious_question("can you explain") is True

    def test_i_need_help(self):
        assert is_obvious_question("i need help") is True

    def test_what_should_i_do(self):
        assert is_obvious_question("what should i do") is True

    def test_normal_answer_still_not_question(self):
        """Ensure expanding patterns doesn't cause false positives."""
        assert is_obvious_question("go with maximum attack") is False

    def test_number_still_not_question(self):
        assert is_obvious_question("7") is False


class TestValidateNumericInput:
    """Test numeric range validation for slider topics."""

    def test_valid_risk_profile_low(self):
        result = validate_numeric_input("1", 0)
        assert result is None  # None = valid

    def test_valid_risk_profile_high(self):
        result = validate_numeric_input("10", 0)
        assert result is None

    def test_invalid_risk_profile_too_high(self):
        result = validate_numeric_input("15", 0)
        assert result is not None
        assert "1" in result and "10" in result  # mentions the valid range

    def test_invalid_risk_profile_zero(self):
        result = validate_numeric_input("0", 0)
        assert result is not None

    def test_valid_weather_gamble(self):
        result = validate_numeric_input("3", 2)
        assert result is None

    def test_invalid_weather_gamble_too_high(self):
        result = validate_numeric_input("8", 2)
        assert result is not None
        assert "1" in result and "5" in result

    def test_non_numeric_topic_returns_none(self):
        """Topics without answer_min/answer_max skip numeric validation."""
        result = validate_numeric_input("3", 1)
        assert result is None

    def test_non_numeric_input_returns_none(self):
        """Non-numeric strings on numeric topics skip validation (let LLM handle)."""
        result = validate_numeric_input("go aggressive", 0)
        assert result is None

    def test_negative_number(self):
        result = validate_numeric_input("-1", 0)
        assert result is not None

    def test_float_in_range(self):
        """Float that rounds to valid range should be accepted."""
        result = validate_numeric_input("7.5", 0)
        assert result is None


class TestNumericTopicMetadata:
    """Verify TOPIC_QUESTIONS has answer_type/min/max on numeric topics."""

    def test_risk_profile_has_numeric_metadata(self):
        topic = TOPIC_QUESTIONS[0]
        assert topic.get("answer_type") == "numeric"
        assert topic.get("answer_min") == 1
        assert topic.get("answer_max") == 10

    def test_weather_gamble_has_numeric_metadata(self):
        topic = TOPIC_QUESTIONS[2]
        assert topic.get("answer_type") == "numeric"
        assert topic.get("answer_min") == 1
        assert topic.get("answer_max") == 5

    def test_pit_stop_has_no_numeric_metadata(self):
        topic = TOPIC_QUESTIONS[1]
        assert "answer_type" not in topic

    def test_strategic_priorities_has_no_numeric_metadata(self):
        topic = TOPIC_QUESTIONS[3]
        assert "answer_type" not in topic


class TestBuildClassifierPrompt:
    def test_returns_system_and_user(self):
        system, user = build_classifier_prompt(0, "what does this mean?")
        assert isinstance(system, str)
        assert user == "what does this mean?"

    def test_contains_topic_question(self):
        system, _ = build_classifier_prompt(0, "test")
        assert TOPIC_QUESTIONS[0]["ask"] in system

    def test_contains_options(self):
        system, _ = build_classifier_prompt(1, "test")
        for opt in TOPIC_QUESTIONS[1]["options"]:
            assert opt in system

    def test_mentions_question_and_custom_input(self):
        system, _ = build_classifier_prompt(0, "test")
        assert "QUESTION" in system
        assert "CUSTOM_INPUT" in system

    def test_valid_topic_index_range(self):
        for i in range(len(TOPIC_QUESTIONS)):
            system, user = build_classifier_prompt(i, "test input")
            assert isinstance(system, str)
            assert len(system) > 50


class TestBuildQuestionPrompt:
    def test_contains_topic_question(self):
        prompt = build_question_prompt(0)
        assert TOPIC_QUESTIONS[0]["ask"] in prompt

    def test_contains_topic_name(self):
        prompt = build_question_prompt(0)
        assert TOPIC_QUESTIONS[0]["name"] in prompt

    def test_contains_context(self):
        prompt = build_question_prompt(2)
        assert TOPIC_QUESTIONS[2]["context"] in prompt

    def test_does_not_mention_info_only(self):
        for i in range(len(TOPIC_QUESTIONS)):
            prompt = build_question_prompt(i)
            assert "INFO_ONLY" not in prompt

    def test_topic_numbering_is_correct(self):
        prompt = build_question_prompt(2)
        assert "Topic 3 of 6" in prompt

    def test_handles_meta_help_questions(self):
        """Question prompt should instruct the agent to handle meta/help questions
        like 'how can you help' by explaining the spec process."""
        prompt = build_question_prompt(0)
        assert "spec process" in prompt.lower() or "process" in prompt.lower()
        # Must mention that meta questions should be handled, not just topic questions
        assert "meta" in prompt.lower() or "about the process" in prompt.lower() or "general help" in prompt.lower()


class TestBuildCustomInputPrompt:
    def test_contains_topic_question(self):
        prompt = build_custom_input_prompt(0)
        assert TOPIC_QUESTIONS[0]["ask"] in prompt

    def test_contains_options(self):
        prompt = build_custom_input_prompt(1)
        for opt in TOPIC_QUESTIONS[1]["options"]:
            assert opt in prompt

    def test_contains_context(self):
        prompt = build_custom_input_prompt(2)
        assert TOPIC_QUESTIONS[2]["context"] in prompt

    def test_valid_topic_index_range(self):
        for i in range(len(TOPIC_QUESTIONS)):
            prompt = build_custom_input_prompt(i)
            assert isinstance(prompt, str)
            assert len(prompt) > 100

    def test_multi_select_topic_includes_note(self):
        multi_idx = next(
            i for i, t in enumerate(TOPIC_QUESTIONS) if t.get("multi_select")
        )
        prompt = build_custom_input_prompt(multi_idx)
        assert "multi-select" in prompt.lower() or "Multi-Select" in prompt

    def test_topic_numbering_is_correct(self):
        prompt = build_custom_input_prompt(2)
        assert "Topic 3 of 6" in prompt


class TestExtractStrandsText:
    """Test _extract_strands_text from main.py without importing the full agent stack."""

    @staticmethod
    def _extract(result) -> str:
        """Reimplementation matching main.py logic — avoids importing BedrockAgentCoreApp."""
        if hasattr(result, "message") and result.message:
            msg = result.message
            if isinstance(msg, str):
                return msg
            if isinstance(msg, dict):
                content = msg.get("content", [])
                if isinstance(content, list):
                    texts = [b["text"] for b in content if isinstance(b, dict) and "text" in b]
                    if texts:
                        return "\n".join(texts)
                return str(msg)
            if isinstance(msg, list):
                texts = [b["text"] for b in msg if isinstance(b, dict) and "text" in b]
                return "\n".join(texts) if texts else str(msg)
            return str(msg)
        return str(result) if result else ""

    def test_dict_style_content(self):
        result = MagicMock()
        result.message = {
            "content": [{"type": "text", "text": "Looks good!"}]
        }
        assert self._extract(result) == "Looks good!"

    def test_dict_multiple_blocks(self):
        result = MagicMock()
        result.message = {
            "content": [
                {"type": "text", "text": "Line 1"},
                {"type": "text", "text": "Line 2"},
            ]
        }
        assert self._extract(result) == "Line 1\nLine 2"

    def test_list_style_content(self):
        result = MagicMock()
        result.message = [{"type": "text", "text": "Got it."}]
        assert self._extract(result) == "Got it."

    def test_string_style(self):
        result = MagicMock()
        result.message = "Plain text response"
        assert self._extract(result) == "Plain text response"

    def test_empty_result(self):
        assert self._extract(None) == ""

    def test_result_without_message(self):
        class NoMessage:
            def __str__(self):
                return "fallback"
        assert self._extract(NoMessage()) == "fallback"


# ---------------------------------------------------------------------------
# Integration tests for classifier routing + specialist agents (mocked LLM)
#
# main.py imports claude_agent_sdk and bedrock_agentcore which aren't
# installed locally. We mock those modules before importing main.
# ---------------------------------------------------------------------------

def _setup_main_mocks():
    """Mock heavy dependencies and import main. Returns the main module."""
    mock_modules = {}
    for mod_name in [
        "bedrock_agentcore", "bedrock_agentcore.runtime",
        "bedrock_agentcore.runtime.context",
        "claude_agent_sdk",
    ]:
        mock_modules[mod_name] = MagicMock()

    # BedrockAgentCoreApp needs a callable entrypoint decorator
    mock_app = MagicMock()
    mock_app.entrypoint = lambda fn: fn
    mock_modules["bedrock_agentcore.runtime"].BedrockAgentCoreApp.return_value = mock_app

    with patch.dict("sys.modules", mock_modules):
        # Force re-import so mocks take effect
        if "main" in sys.modules:
            del sys.modules["main"]
        import main
        return main


def _mock_bedrock_response(text: str):
    """Build a mock boto3 invoke_model response."""
    body = json.dumps({
        "content": [{"type": "text", "text": text}],
    }).encode()
    return {"body": io.BytesIO(body)}


def _mock_strands_result(text: str):
    """Build a mock Strands AgentResult."""
    result = MagicMock()
    result.message = {"content": [{"type": "text", "text": text}]}
    return result


# Import main once with mocked dependencies — reuse across all integration tests
_main = _setup_main_mocks()


class TestClassifyInput:
    """Test _classify_input routes correctly based on Haiku response.

    _classify_input does `import boto3` locally, so we patch boto3.client
    at the real boto3 module level.
    """

    @patch("boto3.client")
    def test_question_classified(self, mock_client_fn):
        mock_client = MagicMock()
        mock_client_fn.return_value = mock_client
        mock_client.invoke_model.return_value = _mock_bedrock_response("QUESTION")

        result = _main._classify_input("what does this mean?", 0)
        assert result == "QUESTION"
        mock_client.invoke_model.assert_called_once()

    @patch("boto3.client")
    def test_custom_input_classified(self, mock_client_fn):
        mock_client = MagicMock()
        mock_client_fn.return_value = mock_client
        mock_client.invoke_model.return_value = _mock_bedrock_response("CUSTOM_INPUT")

        result = _main._classify_input("go aggressive, 8 out of 10", 0)
        assert result == "CUSTOM_INPUT"

    @patch("boto3.client")
    def test_garbage_response_defaults_to_custom_input(self, mock_client_fn):
        mock_client = MagicMock()
        mock_client_fn.return_value = mock_client
        mock_client.invoke_model.return_value = _mock_bedrock_response("I'm not sure what you mean")

        result = _main._classify_input("test", 0)
        assert result == "CUSTOM_INPUT"

    @patch("boto3.client")
    def test_error_defaults_to_custom_input(self, mock_client_fn):
        mock_client = MagicMock()
        mock_client_fn.return_value = mock_client
        mock_client.invoke_model.side_effect = Exception("Bedrock timeout")

        result = _main._classify_input("test", 0)
        assert result == "CUSTOM_INPUT"

    @patch("boto3.client")
    def test_uses_sonnet_model(self, mock_client_fn):
        """Classifier uses Sonnet 4.6, not Haiku — higher accuracy on edge cases."""
        from agents.agent_shared.config import BEDROCK_MODEL_ID, HAIKU_MODEL_ID
        mock_client = MagicMock()
        mock_client_fn.return_value = mock_client
        mock_client.invoke_model.return_value = _mock_bedrock_response("QUESTION")

        _main._classify_input("what?", 0)
        call_kwargs = mock_client.invoke_model.call_args[1]
        assert call_kwargs["modelId"] == BEDROCK_MODEL_ID
        assert call_kwargs["modelId"] != HAIKU_MODEL_ID

    @patch("boto3.client")
    def test_max_tokens_is_5(self, mock_client_fn):
        mock_client = MagicMock()
        mock_client_fn.return_value = mock_client
        mock_client.invoke_model.return_value = _mock_bedrock_response("QUESTION")

        _main._classify_input("what?", 0)
        call_kwargs = mock_client.invoke_model.call_args[1]
        body = json.loads(call_kwargs["body"])
        assert body["max_tokens"] == 5


class TestRunQuestionAgent:
    """Test _run_question_agent appends INFO_ONLY correctly."""

    @patch.object(_main, "Agent")
    def test_appends_info_only(self, mock_agent_cls):
        mock_agent = MagicMock()
        mock_agent_cls.return_value = mock_agent
        mock_agent.return_value = _mock_strands_result(
            "Higher risk means more variance in results."
        )

        result = _main._run_question_agent("what does risk mean?", 0)
        assert result.endswith("\n<!-- INFO_ONLY -->")
        assert "Higher risk means more variance" in result

    @patch.object(_main, "Agent")
    def test_strips_duplicate_info_only(self, mock_agent_cls):
        mock_agent = MagicMock()
        mock_agent_cls.return_value = mock_agent
        mock_agent.return_value = _mock_strands_result(
            "Explanation here.\n<!-- INFO_ONLY -->"
        )

        result = _main._run_question_agent("explain?", 0)
        assert result.count("<!-- INFO_ONLY -->") == 1
        assert result.endswith("\n<!-- INFO_ONLY -->")

    @patch.object(_main, "Agent")
    def test_strips_inline_info_only(self, mock_agent_cls):
        mock_agent = MagicMock()
        mock_agent_cls.return_value = mock_agent
        mock_agent.return_value = _mock_strands_result(
            "Some text <!-- INFO_ONLY --> more text"
        )

        result = _main._run_question_agent("hmm?", 0)
        assert result.count("<!-- INFO_ONLY -->") == 1
        assert result.endswith("\n<!-- INFO_ONLY -->")


class TestRunCustomInputAgent:
    """Test _run_custom_input_agent returns raw response."""

    @patch.object(_main, "Agent")
    def test_returns_confirmation(self, mock_agent_cls):
        mock_agent = MagicMock()
        mock_agent_cls.return_value = mock_agent
        mock_agent.return_value = _mock_strands_result(
            "Got it — the product will target risk level 8. Moving on."
        )

        result = _main._run_custom_input_agent("8", 0)
        assert "the product will" in result.lower()
        assert "<!-- INFO_ONLY -->" not in result

    @patch.object(_main, "Agent")
    def test_returns_pushback(self, mock_agent_cls):
        mock_agent = MagicMock()
        mock_agent_cls.return_value = mock_agent
        mock_agent.return_value = _mock_strands_result(
            "That's a bit vague. On a scale of 1-10, where exactly?"
        )

        result = _main._run_custom_input_agent("be smart about it", 0)
        assert "?" in result
        assert "<!-- INFO_ONLY -->" not in result


class TestDesignLeadValidationRouting:
    """Test _run_design_lead_validation routes classifier output to the right agent."""

    @patch.object(_main, "_run_custom_input_agent")
    @patch.object(_main, "_run_question_agent")
    @patch.object(_main, "_classify_input")
    def test_routes_question_to_question_agent(self, mock_classify, mock_q_agent, mock_c_agent):
        mock_classify.return_value = "QUESTION"
        mock_q_agent.return_value = "Explanation.\n<!-- INFO_ONLY -->"

        result = _main._run_design_lead_validation("what does this mean?", 0)
        mock_q_agent.assert_called_once_with("what does this mean?", 0)
        mock_c_agent.assert_not_called()
        assert "<!-- INFO_ONLY -->" in result

    @patch.object(_main, "_run_custom_input_agent")
    @patch.object(_main, "_run_question_agent")
    @patch.object(_main, "_classify_input")
    def test_routes_custom_to_custom_agent(self, mock_classify, mock_q_agent, mock_c_agent):
        mock_classify.return_value = "CUSTOM_INPUT"
        mock_c_agent.return_value = "Got it — the product will go aggressive."

        result = _main._run_design_lead_validation("go aggressive", 0)
        mock_c_agent.assert_called_once_with("go aggressive", 0)
        mock_q_agent.assert_not_called()
        assert "INFO_ONLY" not in result

    def test_invalid_topic_index(self):
        result = _main._run_design_lead_validation("test", -1)
        assert "Invalid topic" in result

    @patch.object(_main, "_run_custom_input_agent")
    @patch.object(_main, "_classify_input")
    def test_out_of_range_topic_index_clamped(self, mock_classify, mock_c_agent):
        """Out-of-range positive topic_index should clamp to last valid topic, not error."""
        mock_classify.return_value = "CUSTOM_INPUT"
        mock_c_agent.return_value = "answer"
        result = _main._run_design_lead_validation("test", 99)
        assert "Invalid topic" not in result

    @patch.object(_main, "_run_question_agent")
    @patch.object(_main, "_classify_input")
    def test_all_topics_complete_still_works(self, mock_classify, mock_q_agent):
        """When topic_index == len(TOPIC_QUESTIONS) (all done), agent should still help."""
        from agents.agent_shared.topics import TOPIC_QUESTIONS
        mock_classify.return_value = "QUESTION"
        mock_q_agent.return_value = "Great question!\n<!-- INFO_ONLY -->"

        # topic_index = 6 means all 6 topics are complete — should NOT return "Invalid topic"
        result = _main._run_design_lead_validation("what do you suggest?", len(TOPIC_QUESTIONS))
        assert "Invalid topic" not in result

    @patch.object(_main, "_run_question_agent")
    @patch.object(_main, "_classify_input")
    def test_obvious_question_skips_classifier(self, mock_classify, mock_q_agent):
        """When is_obvious_question returns True, skip Haiku and go to question agent."""
        mock_q_agent.return_value = "Explanation.\n<!-- INFO_ONLY -->"

        result = _main._run_design_lead_validation("what does this mean?", 0)
        mock_classify.assert_not_called()
        mock_q_agent.assert_called_once()
        assert "<!-- INFO_ONLY -->" in result

    def test_out_of_range_numeric_returns_error(self):
        """Typing '15' for a 1-10 scale should return a validation error, not call LLM."""
        result = _main._run_design_lead_validation("15", 0)
        assert "1" in result and "10" in result


class TestIsObviousQuestionRealInputs:
    """Test that real user questions are detected as obvious questions (skip classifier)."""

    # --- Risk Profile (topic 0) ---
    def test_what_are_tradeoffs_of_risk_profile(self):
        assert is_obvious_question("What are the trade off of the risks profile")

    def test_is_5_a_good_balanced_strategy(self):
        assert is_obvious_question("Is 5 a good balanced strategy")

    def test_how_many_times_risky_pays_off(self):
        assert is_obvious_question("How many times does a risky strategy pay off")

    # --- Pit Stop Budget (topic 1) ---
    def test_on_average_how_many_pit_stops(self):
        assert is_obvious_question(
            "On average how many pit stops do winning cars have historically "
            "and what is your recommendation"
        )

    def test_based_on_our_strategy_what_recommend(self):
        assert is_obvious_question("Based on our 1 stop strategy what would you recommend?")

    # --- Weather Gamble (topic 2) ---
    def test_is_this_a_quick_shower(self):
        assert is_obvious_question("Is this a quick shower or sustained rain")

    def test_what_is_the_forecast(self):
        assert is_obvious_question("What is the forecast")

    def test_how_many_races_rain_affected(self):
        assert is_obvious_question("How many races were rain affected")

    # --- Strategic Priorities (topic 3) ---
    def test_what_would_be_winner_strategy(self):
        assert is_obvious_question("What would be a winner strategy")

    def test_what_do_you_think_to_win(self):
        assert is_obvious_question("What do you think we should do to win?")

    def test_what_is_best_strategy_for_all_races(self):
        assert is_obvious_question("What is the best strategy for all races")

    def test_explain_our_choice(self):
        assert is_obvious_question("Explain our choice is it a good selection")

    def test_pros_and_cons_of_each(self):
        assert is_obvious_question("What are the pros and cons of each")

    def test_tell_me_about_tradeoffs(self):
        assert is_obvious_question("Tell me about the trade offs of each of these strategies")

    def test_weighted_importance_weather_vs_tyre(self):
        assert is_obvious_question(
            "What is the weighted importance of weather vs the variety of "
            "the tire degradation across the tracks?"
        )

    def test_how_much_impact_adaptability(self):
        assert is_obvious_question("How much impact does adaptability have on winning the race?")

    # --- Implementation Approach (topic 4) ---
    def test_why_llm_better_than_enumerate(self):
        assert is_obvious_question("Why is LLM better than enumerate and simulate")

    def test_which_option_works_best(self):
        assert is_obvious_question("Which option works best with Enumerate and simulate?")

    def test_advantage_of_dynamic_vs_llm(self):
        assert is_obvious_question("Whats the advantage of dynamic vs llm")

    # --- Coding Methodology (topic 5) ---
    def test_whats_difference_tdd_and_review(self):
        assert is_obvious_question("Whats the difference between test driven and drift and review")

    def test_does_combination_work_well(self):
        assert is_obvious_question("Does this combination work well and how many tokens does it use?")

    # --- Edge cases ---
    def test_short_number_not_question(self):
        """A bare number like '5' is NOT a question — it's an answer."""
        assert not is_obvious_question("5")

    def test_option_text_not_question(self):
        """Clicking a predefined option like '1-2: Play it safe' is NOT a question."""
        assert not is_obvious_question("1-2: Play it safe — protect position at all costs")

    def test_bare_compound_not_question(self):
        """Single-word answers like 'aggressive' are NOT questions."""
        assert not is_obvious_question("aggressive")


class TestIsObviousQuestionExtended:
    """Extended question detection — edge cases, typos, variations, and false positives."""

    # --- Variations of question phrasing ---
    def test_what_should_we_pick(self):
        assert is_obvious_question("What should we pick")

    def test_whats_your_take(self):
        assert is_obvious_question("whats your take on this")

    def test_what_happens_if_it_rains(self):
        assert is_obvious_question("what happens if it rains mid-race")

    def test_how_does_fuel_affect_lap_time(self):
        assert is_obvious_question("how does fuel weight affect lap time")

    def test_why_would_we_choose_soft(self):
        assert is_obvious_question("why would we choose soft over medium")

    def test_can_you_explain_the_options(self):
        assert is_obvious_question("can you explain the options")

    def test_could_you_break_it_down(self):
        assert is_obvious_question("could you break it down for me")

    def test_should_we_go_aggressive(self):
        assert is_obvious_question("should we go aggressive or conservative")

    def test_which_one_is_safer(self):
        assert is_obvious_question("which one is safer")

    def test_is_there_a_downside(self):
        assert is_obvious_question("is there a downside to this approach")

    def test_are_there_any_risks(self):
        assert is_obvious_question("are there any risks with 2 stops")

    def test_do_we_need_wet_tyres(self):
        assert is_obvious_question("do we need wet tyres for all rain scenarios")

    def test_does_pit_timing_matter(self):
        assert is_obvious_question("does pit timing matter more than tyre choice")

    # --- Natural phrasing without question marks ---
    def test_tell_me_more_about_this(self):
        assert is_obvious_question("tell me more about this")

    def test_explain_the_difference_between(self):
        assert is_obvious_question("explain the difference between heuristic and dp")

    def test_help_me_understand(self):
        assert is_obvious_question("help me understand the weather gamble")

    def test_im_not_sure_what_to_pick(self):
        assert is_obvious_question("i'm not sure what to pick")

    def test_i_dont_know_which_is_better(self):
        assert is_obvious_question("i dont know which is better")

    def test_recommend_something(self):
        assert is_obvious_question("recommend something for a wet track")

    def test_suggest_a_good_option(self):
        assert is_obvious_question("suggest a good option")

    # --- Questions with trailing punctuation ---
    def test_trailing_exclamation(self):
        assert is_obvious_question("What's the best approach!")

    def test_all_caps_question(self):
        assert is_obvious_question("WHAT IS THE BEST STRATEGY")

    def test_mixed_case(self):
        assert is_obvious_question("What Is The Best Strategy?")

    # --- Questions about specific mechanics ---
    def test_what_does_dnf_mean(self):
        assert is_obvious_question("what does DNF mean")

    def test_how_does_degradation_work(self):
        assert is_obvious_question("how does tyre degradation work")

    def test_what_is_a_pit_window(self):
        assert is_obvious_question("what is a pit window")

    def test_how_many_laps_do_softs_last(self):
        assert is_obvious_question("how many laps do soft tyres last")

    def test_what_are_the_compounds(self):
        assert is_obvious_question("what are the available compounds")

    def test_explain_fuel_strategy(self):
        assert is_obvious_question("explain the fuel strategy")

    # --- Short questions ---
    def test_why(self):
        assert is_obvious_question("why?")

    def test_how_so(self):
        assert is_obvious_question("how so?")

    def test_which_one(self):
        assert is_obvious_question("which one?")

    def test_really_question(self):
        """'really?' could be a question or rhetorical — classifier should handle it."""
        # This is borderline; doesn't start with question word, contains no patterns
        assert not is_obvious_question("really?")

    # --- FALSE POSITIVES: These should NOT be detected as questions ---
    def test_number_answer_not_question(self):
        assert not is_obvious_question("7")

    def test_single_word_answer(self):
        assert not is_obvious_question("conservative")

    def test_option_selection(self):
        assert not is_obvious_question("3-4: Cautious — take low-risk opportunities only")

    def test_compound_choice(self):
        assert not is_obvious_question("MEDIUM")

    def test_methodology_choice(self):
        assert not is_obvious_question("TDD")

    def test_multiword_answer(self):
        assert not is_obvious_question("go with the balanced approach")

    def test_just_a_number_range(self):
        assert not is_obvious_question("between 5 and 7")

    def test_imperative_choice(self):
        assert not is_obvious_question("pick the aggressive one")

    def test_simple_agreement(self):
        assert not is_obvious_question("yes")

    def test_simple_disagreement(self):
        assert not is_obvious_question("no")

    def test_lets_go_with(self):
        assert not is_obvious_question("let's go with option 2")

    def test_i_want(self):
        assert not is_obvious_question("I want maximum attack")

    def test_lock_it_in(self):
        assert not is_obvious_question("lock it in")


class TestIsObviousQuestionAdvisorFraming:
    """Advisor-framing questions without '?' — 'in terms of X which Y would be best'.

    These surface in production: users ask for guidance with a context frame
    ("in terms of building the code, which choices would be best") but omit
    the question mark. The comparative phrase alone signals advisor intent.
    """

    def test_in_terms_of_building_which_best_no_question_mark(self):
        assert is_obvious_question(
            "In terms of building the code which choices would be best"
        )

    def test_in_terms_of_performance_what_to_prioritise(self):
        assert is_obvious_question(
            "in terms of performance what should we prioritise"
        )

    def test_which_choices_would_be_best_mid_sentence(self):
        assert is_obvious_question("for our team which choices would be best")

    def test_which_option_would_be_best(self):
        assert is_obvious_question("which option would be best for a wet track")

    def test_which_approach_would_be_best(self):
        assert is_obvious_question("which approach would be best here")

    def test_which_is_best_phrase(self):
        assert is_obvious_question("of these which is best")

    # Trade-off: "In terms of X: <answer>" will false-positive to the question
    # path because "in terms of" is a QUESTION_STARTS prefix. Users virtually
    # never phrase decisions this way — they type the option name directly
    # ("aggressive") or select from the UI. If the false-positive fires, the
    # question agent simply re-prompts for a choice. Acceptable.


class TestClassifierPromptStructure:
    """Classifier prompt must carry few-shot examples + one-word output rule."""

    def test_contains_few_shot_example(self):
        """Prompt must include the 'which choices would be best' example verbatim."""
        system, _ = build_classifier_prompt(0, "test")
        assert "which choices would be best" in system.lower()

    def test_contains_output_instruction(self):
        """Prompt must explicitly constrain output to one word."""
        system, _ = build_classifier_prompt(0, "test")
        lower = system.lower()
        assert "one word" in lower
        assert "question" in lower and "custom_input" in lower.upper().lower()


class TestQuestionRoutingPerTopic:
    """Verify questions are routed to _run_question_agent for each spec topic."""

    EXAMPLE_QUESTIONS_PER_TOPIC = {
        0: "What are the trade off of the risks profile",
        1: "On average how many pit stops do winning cars have historically",
        2: "Is this a quick shower or sustained rain",
        3: "What do you think we should do to win?",
        4: "Why is LLM better than enumerate and simulate",
        5: "Whats the difference between test driven and drift and review",
    }

    @patch.object(_main, "_run_question_agent")
    def test_question_routed_to_question_agent_per_topic(self, mock_q_agent):
        """Each topic's example question should hit the question agent, not custom input."""
        mock_q_agent.return_value = "Here's what you should know.\n<!-- INFO_ONLY -->"

        for topic_idx, question in self.EXAMPLE_QUESTIONS_PER_TOPIC.items():
            mock_q_agent.reset_mock()
            result = _main._run_design_lead_validation(question, topic_idx)
            mock_q_agent.assert_called_once_with(question, topic_idx), \
                f"Topic {topic_idx}: expected question agent for '{question}'"
            assert "INFO_ONLY" in result, \
                f"Topic {topic_idx}: response should have INFO_ONLY marker"

    @patch.object(_main, "_run_question_agent")
    def test_question_at_all_complete_index_still_routed(self, mock_q_agent):
        """Questions after all 6 topics are complete should still work (clamped index)."""
        mock_q_agent.return_value = "Sure, here's advice.\n<!-- INFO_ONLY -->"

        result = _main._run_design_lead_validation(
            "What do you recommend overall?", len(TOPIC_QUESTIONS)
        )
        assert "Invalid topic" not in result
        mock_q_agent.assert_called_once()
