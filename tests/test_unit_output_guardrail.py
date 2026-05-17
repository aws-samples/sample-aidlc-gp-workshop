"""Unit tests for the output-side Bedrock guardrail wiring.

Covers:
- shared/guardrail.py helper: passthrough, intervention, fail-closed
- message_process/handler.py: output guardrail applied to non-build responses,
  exempted from build responses
- build_qa/handler.py: output guardrail applied to the answer

FakeTable from tests/test_e2e_championship.py is reused so handler DDB
reads/writes execute against an in-memory store.
"""

import json
import os
import sys
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lambda"))

from tests.test_e2e_championship import FakeTable  # noqa: E402


# ============================================================================
# shared/guardrail.py — helper unit tests
# ============================================================================


class TestGuardrailHelper:
    """shared.guardrail.apply_guardrail covers the 4 branch states."""

    def _reset_client(self):
        import shared.guardrail as gm
        gm._client = None

    def test_passthrough_when_env_unset(self):
        self._reset_client()
        os.environ.pop("GUARDRAIL_ID", None)
        os.environ.pop("GUARDRAIL_VERSION", None)
        from shared.guardrail import apply_guardrail

        blocked, text = apply_guardrail("hello world", source="OUTPUT")
        assert blocked is False
        assert text == "hello world"

    def test_passthrough_when_action_none(self):
        self._reset_client()
        os.environ["GUARDRAIL_ID"] = "gr-abc"
        os.environ["GUARDRAIL_VERSION"] = "1"
        try:
            import shared.guardrail as gm
            mock_client = MagicMock()
            mock_client.apply_guardrail.return_value = {"action": "NONE"}
            with patch.object(gm, "_client_or_none", return_value=mock_client):
                blocked, text = gm.apply_guardrail("safe text", source="OUTPUT")
            assert blocked is False
            assert text == "safe text"
            mock_client.apply_guardrail.assert_called_once_with(
                guardrailIdentifier="gr-abc",
                guardrailVersion="1",
                source="OUTPUT",
                content=[{"text": {"text": "safe text"}}],
            )
        finally:
            os.environ.pop("GUARDRAIL_ID", None)
            os.environ.pop("GUARDRAIL_VERSION", None)

    def test_blocked_returns_replacement(self):
        self._reset_client()
        os.environ["GUARDRAIL_ID"] = "gr-abc"
        os.environ["GUARDRAIL_VERSION"] = "1"
        try:
            import shared.guardrail as gm
            mock_client = MagicMock()
            mock_client.apply_guardrail.return_value = {
                "action": "GUARDRAIL_INTERVENED",
                "outputs": [{"text": "Response blocked by content policy."}],
            }
            with patch.object(gm, "_client_or_none", return_value=mock_client):
                blocked, text = gm.apply_guardrail("unsafe", source="OUTPUT")
            assert blocked is True
            assert text == "Response blocked by content policy."
        finally:
            os.environ.pop("GUARDRAIL_ID", None)
            os.environ.pop("GUARDRAIL_VERSION", None)

    def test_exception_fails_closed(self):
        self._reset_client()
        os.environ["GUARDRAIL_ID"] = "gr-abc"
        os.environ["GUARDRAIL_VERSION"] = "1"
        try:
            import shared.guardrail as gm
            mock_client = MagicMock()
            mock_client.apply_guardrail.side_effect = RuntimeError("boom")
            with patch.object(gm, "_client_or_none", return_value=mock_client):
                blocked, text = gm.apply_guardrail("any", source="OUTPUT")
            assert blocked is True
            assert "blocked" in text.lower()
        finally:
            os.environ.pop("GUARDRAIL_ID", None)
            os.environ.pop("GUARDRAIL_VERSION", None)


# ============================================================================
# message_process/handler.py — integration of the output guardrail
# ============================================================================


@pytest.fixture()
def mp_env():
    """Patch shared.db to use a FakeTable seeded with a team META row."""
    import shared.db as db_mod

    table = FakeTable()
    table._store[("TEAM#hallucination", "META")] = {
        "pk": "TEAM#hallucination",
        "sk": "META",
        "team_id": "hallucination",
        "team_name": "Hallucination Racing",
        "agentcore_session_id": "sess-1",
        "phase": "spec",
        "prd_locked": False,
        "prd_content": "",
    }

    orig_table = db_mod._table
    orig_table_name = db_mod._table_name
    orig_env_table = os.environ.get("TABLE_NAME")
    db_mod._table = table
    db_mod._table_name = "FakeTable"
    os.environ["TABLE_NAME"] = "FakeTable"

    # Enable guardrail code path
    os.environ["GUARDRAIL_ID"] = "gr-abc"
    os.environ["GUARDRAIL_VERSION"] = "1"

    yield table

    db_mod._table = orig_table
    db_mod._table_name = orig_table_name
    if orig_env_table is None:
        os.environ.pop("TABLE_NAME", None)
    else:
        os.environ["TABLE_NAME"] = orig_env_table
    os.environ.pop("GUARDRAIL_ID", None)
    os.environ.pop("GUARDRAIL_VERSION", None)


def _assistant_messages(table: FakeTable, team_id: str) -> list[str]:
    """Return assistant message contents stored in the FakeTable, in insertion order."""
    out = []
    for (pk, sk), item in table._store.items():
        if pk == f"TEAM#{team_id}" and sk.startswith("MSG#") and item.get("role") == "assistant":
            out.append((sk, item.get("content", "")))
    out.sort(key=lambda p: p[0])
    return [c for _, c in out]


class TestMessageProcessOutputGuardrail:

    def test_non_build_response_passes_through_when_guardrail_allows(self, mp_env):
        from message_process import handler as h

        with patch.object(h, "invoke_agent", return_value=("agent says hi", 123)), \
             patch("shared.guardrail.apply_guardrail", return_value=(False, "agent says hi")) as mock_gr:
            h.handler({"team_id": "hallucination", "message": "hello", "nickname": "alice"}, None)

        mock_gr.assert_called_once()
        # Called with source="OUTPUT"
        assert mock_gr.call_args.kwargs.get("source") == "OUTPUT"
        msgs = _assistant_messages(mp_env, "hallucination")
        assert "agent says hi" in msgs

    def test_non_build_response_replaced_when_guardrail_intervenes(self, mp_env):
        from message_process import handler as h

        with patch.object(h, "invoke_agent", return_value=("would-be-unsafe", 123)), \
             patch("shared.guardrail.apply_guardrail", return_value=(True, "Response blocked by content policy.")):
            h.handler({"team_id": "hallucination", "message": "hello", "nickname": "alice"}, None)

        msgs = _assistant_messages(mp_env, "hallucination")
        # Original text must not leak
        assert "would-be-unsafe" not in " ".join(msgs)
        # Replacement must be delivered
        assert any("blocked" in m.lower() for m in msgs)

    def test_build_response_is_not_guardrailed(self, mp_env):
        """Race Engineer build output (code + race results) must NOT be guardrailed."""
        import shared.db as db_mod

        # Seed PRD + generation so the build path is taken
        meta = db_mod._table._store[("TEAM#hallucination", "META")]
        meta["prd_content"] = "# PRD body"
        meta["prd_locked"] = True
        meta["build_session_id"] = "bs-1"
        db_mod._table._store[("TEAM#hallucination", "GEN#001")] = {
            "pk": "TEAM#hallucination",
            "sk": "GEN#001",
            "status": "in_progress",
            "started_at": "2025-01-01T00:00:00.000000",
        }

        from message_process import handler as h

        build_response = "def generate_strategy(): pass\n---RACE_RESULTS_START---[]---RACE_RESULTS_END---"
        with patch.object(h, "invoke_agent", return_value=(build_response, 42)), \
             patch("shared.guardrail.apply_guardrail") as mock_gr:
            h.handler({
                "team_id": "hallucination",
                "message": "__BUILD__",
                "nickname": "__system__",
                "gen_sk": "GEN#001",
            }, None)

        mock_gr.assert_not_called()


# ============================================================================
# build_qa/handler.py — integration of the output guardrail
# ============================================================================


class TestBuildQaOutputGuardrail:

    def _event(self, team_id: str = "hallucination", message: str = "how fast?") -> dict:
        return {
            "pathParameters": {"team_id": team_id},
            "body": json.dumps({"message": message}),
        }

    def _patch_bedrock(self, text: str):
        """Return a patch context for build_qa.handler._get_bedrock that yields `text`."""
        mock_client = MagicMock()
        mock_body = MagicMock()
        mock_body.read.return_value = json.dumps({
            "content": [{"type": "text", "text": text}],
        }).encode()
        mock_client.invoke_model.return_value = {"body": mock_body}
        return mock_client

    def test_answer_passes_through(self):
        from build_qa import handler as h

        mock_client = self._patch_bedrock("The build was fast.")
        with patch.object(h, "_get_bedrock", return_value=mock_client), \
             patch("shared.guardrail.apply_guardrail", return_value=(False, "The build was fast.")) as mock_gr:
            resp = h.handler(self._event(), None)

        assert resp["statusCode"] == 200
        body = json.loads(resp["body"])
        assert body["answer"] == "The build was fast."
        mock_gr.assert_called_once()
        assert mock_gr.call_args.kwargs.get("source") == "OUTPUT"

    def test_answer_replaced_when_guardrail_intervenes(self):
        from build_qa import handler as h

        mock_client = self._patch_bedrock("original answer that would be blocked")
        with patch.object(h, "_get_bedrock", return_value=mock_client), \
             patch("shared.guardrail.apply_guardrail", return_value=(True, "Response blocked by content policy.")):
            resp = h.handler(self._event(), None)

        assert resp["statusCode"] == 200
        body = json.loads(resp["body"])
        assert body["answer"] == "Response blocked by content policy."
        assert "original answer" not in body["answer"]


# ============================================================================
# CDK stack — regression assertions for IAM scoping + guardrail wiring
# ============================================================================


class TestStackSecurityHardening:
    """CDK template-level assertions for the IAM and guardrail fixes."""

    pytestmark = pytest.mark.cdk

    def _template(self):
        import aws_cdk as cdk
        from aws_cdk import assertions as a

        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "infra"))
        from stack import GPGameStack, WafStack

        app = cdk.App()
        waf = WafStack(
            app, "WafStackSec",
            env=cdk.Environment(account="123456789012", region="us-east-1"),
            cross_region_references=True,
        )
        stack = GPGameStack(
            app, "GPGameStackSec",
            env=cdk.Environment(account="123456789012", region="us-west-2"),
            cross_region_references=True,
            waf_acl_arn=waf.web_acl_arn,
        )
        return a.Template.from_stack(stack)

    def test_no_invoke_model_policy_uses_wildcard_resource(self):
        """Every policy statement with bedrock:InvokeModel must have a non-'*' Resource."""
        template = self._template()
        policies = template.find_resources("AWS::IAM::Policy")
        for _, policy in policies.items():
            doc = policy["Properties"]["PolicyDocument"]
            for stmt in doc["Statement"]:
                actions = stmt.get("Action")
                if isinstance(actions, str):
                    actions = [actions]
                actions = actions or []
                if any("bedrock:InvokeModel" in a for a in actions):
                    resources = stmt.get("Resource")
                    if isinstance(resources, str):
                        resources = [resources]
                    assert resources and all(r != "*" for r in resources), (
                        f"bedrock:InvokeModel statement uses wildcard resource: {stmt}"
                    )

    def test_message_process_has_guardrail_env(self):
        template = self._template()
        from aws_cdk import assertions as a

        template.has_resource_properties("AWS::Lambda::Function", {
            "FunctionName": "gp-game-message-process",
            "Environment": {"Variables": a.Match.object_like({
                "GUARDRAIL_ID": a.Match.any_value(),
                "GUARDRAIL_VERSION": a.Match.any_value(),
            })},
        })

    def test_build_qa_has_guardrail_env(self):
        template = self._template()
        from aws_cdk import assertions as a

        template.has_resource_properties("AWS::Lambda::Function", {
            "FunctionName": "gp-game-build-qa",
            "Environment": {"Variables": a.Match.object_like({
                "GUARDRAIL_ID": a.Match.any_value(),
                "GUARDRAIL_VERSION": a.Match.any_value(),
            })},
        })
