"""Tests for Phase 1: Agent Modularization.

Validates:
- Shared config constants
- Shared strands helpers
- Lambda agentcore.py routing to per-agent ARNs
- CDK stack has 3 ARN env vars
- Deploy script wraps the new @aws/agentcore CLI flow
"""

import importlib
import pathlib
import sys
from unittest.mock import MagicMock

import pytest

PROJECT_ROOT = pathlib.Path(__file__).resolve().parent.parent

# Ensure agents/ is importable
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


# ---------------------------------------------------------------------------
# Shared config
# ---------------------------------------------------------------------------

class TestSharedConfig:
    def test_default_model_id(self):
        from agents.agent_shared.config import BEDROCK_MODEL_ID
        assert BEDROCK_MODEL_ID == "us.anthropic.claude-sonnet-4-6"

    def test_haiku_model_id(self):
        from agents.agent_shared.config import HAIKU_MODEL_ID
        assert "haiku" in HAIKU_MODEL_ID

    def test_default_region(self):
        from agents.agent_shared.config import AWS_REGION
        assert AWS_REGION == "us-west-2"

    def test_model_id_overridable(self, monkeypatch):
        monkeypatch.setenv("BEDROCK_MODEL_ID", "test-model")
        import agents.agent_shared.config as cfg
        importlib.reload(cfg)
        assert cfg.BEDROCK_MODEL_ID == "test-model"
        monkeypatch.delenv("BEDROCK_MODEL_ID", raising=False)
        importlib.reload(cfg)


# ---------------------------------------------------------------------------
# Shared strands helpers
# ---------------------------------------------------------------------------

class TestStrandsHelpers:
    def test_extract_strands_text_from_message_dict(self):
        from agents.agent_shared.strands_helpers import extract_strands_text
        result = MagicMock()
        result.message = {"content": [{"text": "hello"}, {"text": " world"}]}
        assert extract_strands_text(result) == "hello\n world"

    def test_extract_strands_text_from_string(self):
        from agents.agent_shared.strands_helpers import extract_strands_text
        result = MagicMock()
        result.message = "plain string"
        assert extract_strands_text(result) == "plain string"

    def test_extract_strands_text_none_result(self):
        from agents.agent_shared.strands_helpers import extract_strands_text
        assert extract_strands_text(None) == ""

    def test_extract_strands_text_none_message(self):
        from agents.agent_shared.strands_helpers import extract_strands_text
        result = MagicMock()
        result.message = None
        # When message is None but result is truthy, falls through to str(result)
        assert extract_strands_text(result) != ""

    def test_extract_strands_text_from_list(self):
        from agents.agent_shared.strands_helpers import extract_strands_text
        result = MagicMock()
        result.message = [{"text": "a"}, {"text": "b"}]
        assert extract_strands_text(result) == "a\nb"


# ---------------------------------------------------------------------------
# Lambda agentcore routing
# ---------------------------------------------------------------------------

class TestAgentcoreRouting:
    """Test that shared/agentcore.py routes to the correct ARN."""

    def _reload_agentcore(self):
        """Reload the agentcore module to pick up env var changes."""
        # shared/ is importable because lambda/ is on sys.path via conftest
        import shared.agentcore as ac
        importlib.reload(ac)
        return ac

    def test_design_lead_routes_to_design_lead_arn(self, monkeypatch):
        monkeypatch.setenv("DESIGN_LEAD_RUNTIME_ARN", "arn:design-lead")
        monkeypatch.setenv("RACE_ENGINEER_RUNTIME_ARN", "arn:race-engineer")
        monkeypatch.setenv("BUILD_INSIGHTS_RUNTIME_ARN", "arn:build-insights")
        ac = self._reload_agentcore()
        assert ac._get_runtime_arn("design-lead") == "arn:design-lead"

    def test_race_engineer_routes_to_race_engineer_arn(self, monkeypatch):
        monkeypatch.setenv("DESIGN_LEAD_RUNTIME_ARN", "arn:design-lead")
        monkeypatch.setenv("RACE_ENGINEER_RUNTIME_ARN", "arn:race-engineer")
        monkeypatch.setenv("BUILD_INSIGHTS_RUNTIME_ARN", "arn:build-insights")
        ac = self._reload_agentcore()
        assert ac._get_runtime_arn("race-engineer") == "arn:race-engineer"

    def test_build_insights_routes_to_build_insights_arn(self, monkeypatch):
        monkeypatch.setenv("DESIGN_LEAD_RUNTIME_ARN", "arn:design-lead")
        monkeypatch.setenv("RACE_ENGINEER_RUNTIME_ARN", "arn:race-engineer")
        monkeypatch.setenv("BUILD_INSIGHTS_RUNTIME_ARN", "arn:build-insights")
        ac = self._reload_agentcore()
        assert ac._get_runtime_arn("build-insights") == "arn:build-insights"

    def test_build_qa_routes_to_build_insights_arn(self, monkeypatch):
        monkeypatch.setenv("DESIGN_LEAD_RUNTIME_ARN", "arn:design-lead")
        monkeypatch.setenv("RACE_ENGINEER_RUNTIME_ARN", "arn:race-engineer")
        monkeypatch.setenv("BUILD_INSIGHTS_RUNTIME_ARN", "arn:build-insights")
        ac = self._reload_agentcore()
        assert ac._get_runtime_arn("build-qa") == "arn:build-insights"

    def test_missing_per_agent_arn_raises_directly(self, monkeypatch):
        """No fallback — missing per-agent ARN raises RuntimeError immediately."""
        monkeypatch.delenv("DESIGN_LEAD_RUNTIME_ARN", raising=False)
        monkeypatch.delenv("RACE_ENGINEER_RUNTIME_ARN", raising=False)
        monkeypatch.delenv("BUILD_INSIGHTS_RUNTIME_ARN", raising=False)
        monkeypatch.delenv("TEAM_PRINCIPAL_RUNTIME_ARN", raising=False)
        ac = self._reload_agentcore()
        with pytest.raises(RuntimeError, match="No runtime ARN"):
            ac._get_runtime_arn("design-lead")

    def test_unknown_agent_type_raises(self, monkeypatch):
        monkeypatch.setenv("DESIGN_LEAD_RUNTIME_ARN", "arn:design-lead")
        monkeypatch.setenv("RACE_ENGINEER_RUNTIME_ARN", "arn:race-engineer")
        monkeypatch.setenv("BUILD_INSIGHTS_RUNTIME_ARN", "arn:build-insights")
        monkeypatch.delenv("TEAM_PRINCIPAL_RUNTIME_ARN", raising=False)
        ac = self._reload_agentcore()
        with pytest.raises(RuntimeError, match="No runtime ARN"):
            ac._get_runtime_arn("unknown-agent")

    def test_no_team_principal_fallback_in_agentcore(self):
        """Verify TEAM_PRINCIPAL_RUNTIME_ARN is not referenced in agentcore.py."""
        content = (PROJECT_ROOT / "lambda" / "shared" / "agentcore.py").read_text()
        assert "TEAM_PRINCIPAL" not in content


# ---------------------------------------------------------------------------
# CDK stack assertions
# ---------------------------------------------------------------------------

class TestCdkStack:
    """Test that the CDK stack references all 3 per-agent ARN env vars."""

    def test_stack_uses_three_runtime_arns(self):
        content = (PROJECT_ROOT / "infra" / "stack.py").read_text()
        assert "DESIGN_LEAD_RUNTIME_ARN" in content
        assert "RACE_ENGINEER_RUNTIME_ARN" in content
        assert "BUILD_INSIGHTS_RUNTIME_ARN" in content

    def test_stack_common_env_has_three_arns(self):
        content = (PROJECT_ROOT / "infra" / "stack.py").read_text()
        idx = content.find("common_env")
        assert idx != -1
        block = content[idx:idx + 600]
        assert "DESIGN_LEAD_RUNTIME_ARN" in block
        assert "RACE_ENGINEER_RUNTIME_ARN" in block
        assert "BUILD_INSIGHTS_RUNTIME_ARN" in block

    def test_stack_no_team_principal_arn(self):
        """TEAM_PRINCIPAL_RUNTIME_ARN should not appear in stack.py."""
        content = (PROJECT_ROOT / "infra" / "stack.py").read_text()
        assert "TEAM_PRINCIPAL" not in content


# ---------------------------------------------------------------------------
# Agent directory structure
# ---------------------------------------------------------------------------

class TestAgentStructure:
    """Verify each agent directory has the required files."""

    @pytest.mark.parametrize("agent", ["design-lead", "race-engineer", "build-insights"])
    def test_agent_has_main(self, agent):
        assert (PROJECT_ROOT / "agents" / agent / "main.py").is_file()

    @pytest.mark.parametrize("agent", ["design-lead", "race-engineer", "build-insights"])
    def test_agent_has_dockerfile(self, agent):
        assert (PROJECT_ROOT / "agents" / agent / "Dockerfile").is_file()

    @pytest.mark.parametrize("agent", ["design-lead", "race-engineer", "build-insights"])
    def test_agent_has_requirements(self, agent):
        assert (PROJECT_ROOT / "agents" / agent / "requirements.txt").is_file()

    @pytest.mark.parametrize("agent", ["design-lead", "race-engineer", "build-insights"])
    def test_agent_has_prompts(self, agent):
        assert (PROJECT_ROOT / "agents" / agent / "prompts" / "__init__.py").is_file()

    def test_race_engineer_dockerfile_has_nodejs(self):
        content = (PROJECT_ROOT / "agents" / "race-engineer" / "Dockerfile").read_text()
        assert "node" in content.lower()

    def test_design_lead_dockerfile_no_nodejs(self):
        content = (PROJECT_ROOT / "agents" / "design-lead" / "Dockerfile").read_text()
        assert "nodesource" not in content.lower()

    def test_build_insights_dockerfile_no_nodejs(self):
        content = (PROJECT_ROOT / "agents" / "build-insights" / "Dockerfile").read_text()
        assert "nodesource" not in content.lower()


# ---------------------------------------------------------------------------
# Deploy script structure
# ---------------------------------------------------------------------------

class TestDeployScript:
    """Verify deploy_agent.sh wraps the new @aws/agentcore CLI flow."""

    def test_deploy_agent_invokes_new_cli(self):
        """Script should drive the new project-level CLI (deploy + status --json)."""
        content = (PROJECT_ROOT / "scripts" / "deploy_agent.sh").read_text()
        assert "agentcore deploy" in content
        assert "agentcore status" in content
        assert "--json" in content

    def test_deploy_agent_no_legacy_configure(self):
        """The deprecated `agentcore configure` command must not be invoked."""
        content = (PROJECT_ROOT / "scripts" / "deploy_agent.sh").read_text()
        assert "agentcore configure" not in content
        assert "--deployment-type container" not in content

    def test_deploy_agent_no_per_agent_flag(self):
        """The new CLI has no per-agent deploy; --agent <name|all> is removed."""
        content = (PROJECT_ROOT / "scripts" / "deploy_agent.sh").read_text()
        assert "--agent" not in content

    def test_deploy_agent_references_all_agents(self):
        content = (PROJECT_ROOT / "scripts" / "deploy_agent.sh").read_text()
        assert "design_lead" in content or "design-lead" in content
        assert "race_engineer" in content or "race-engineer" in content
        assert "build_insights" in content or "build-insights" in content


class TestAgentcoreProject:
    """Verify the committed agentcore.json declares the three expected runtimes
    and that the old per-agent .bedrock_agentcore.yaml stubs are gone."""

    PROJECT_JSON = (
        PROJECT_ROOT / "agents" / ".agentcore-project" / "gpworkshop"
        / "agentcore" / "agentcore.json"
    )

    def test_agentcore_json_present(self):
        assert self.PROJECT_JSON.is_file(), \
            "agents/.agentcore-project/agentcore/agentcore.json must be committed"

    def test_agentcore_json_has_three_runtimes(self):
        import json
        cfg = json.loads(self.PROJECT_JSON.read_text())
        # Be tolerant of where the CLI puts the runtime list — accept either
        # the documented `runtimes` array or any top-level array of objects
        # whose `name` matches one of our agents.
        runtimes = cfg.get("runtimes") or cfg.get("agents") or []
        names = {r.get("name") for r in runtimes if isinstance(r, dict)}
        expected = {"design_lead", "race_engineer", "build_insights"}
        assert expected.issubset(names), \
            f"agentcore.json missing one or more expected runtimes: got {names}"

    @pytest.mark.parametrize("agent", ["design-lead", "race-engineer", "build-insights"])
    def test_legacy_yaml_removed(self, agent):
        legacy = PROJECT_ROOT / "agents" / agent / ".bedrock_agentcore.yaml"
        assert not legacy.is_file(), \
            f"{legacy} is a deprecated starter-toolkit artefact and must be removed"


# ---------------------------------------------------------------------------
# team-principal/ directory should not exist
# ---------------------------------------------------------------------------

class TestTeamPrincipalDeleted:
    """Verify the monolithic team-principal/ is removed."""

    def test_team_principal_dir_deleted(self):
        assert not (PROJECT_ROOT / "team-principal" / "main.py").is_file(), \
            "team-principal/main.py should be deleted — replaced by agents/"
