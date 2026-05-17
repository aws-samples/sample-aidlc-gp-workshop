"""Unit tests for scripts/_resolve_agent_arns.py.

Covers the three resolution sources (env, agentcore status, AWS list)
and their precedence, plus malformed-input handling.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import _resolve_agent_arns as mod  # noqa: E402


# ── parse_agentcore_status ──────────────────────────────────────────────────


class TestParseAgentcoreStatus:

    def test_extracts_arns_from_resources(self):
        raw = json.dumps({
            "success": True,
            "resources": [
                {"name": "design_lead",    "agentRuntimeArn": "arn:design"},
                {"name": "race_engineer",  "agentRuntimeArn": "arn:race"},
                {"name": "build_insights", "agentRuntimeArn": "arn:build"},
            ],
        })
        out = mod.parse_agentcore_status(raw)
        assert out == {
            "design_lead": "arn:design",
            "race_engineer": "arn:race",
            "build_insights": "arn:build",
        }

    def test_skips_resources_without_arn(self):
        """local-only resources have no ARN — they must NOT silently
        appear with an empty value (which would break consumers)."""
        raw = json.dumps({
            "resources": [
                {"name": "design_lead",   "deploymentState": "local-only"},
                {"name": "race_engineer", "agentRuntimeArn": "arn:race"},
            ],
        })
        out = mod.parse_agentcore_status(raw)
        assert out == {"race_engineer": "arn:race"}

    def test_strips_ansi_escapes(self):
        raw = "\x1b[?25l\x1b[2K" + json.dumps({"resources": [{"name": "design_lead", "agentRuntimeArn": "arn:design"}]}) + "\x1b[?25h"
        assert mod.parse_agentcore_status(raw) == {"design_lead": "arn:design"}

    def test_returns_empty_for_garbage(self):
        assert mod.parse_agentcore_status("not json at all") == {}
        assert mod.parse_agentcore_status("") == {}

    def test_accepts_alternative_keys(self):
        raw = json.dumps({
            "agents": [
                {"runtimeName": "design_lead", "runtimeArn": "arn:design"},
            ],
        })
        assert mod.parse_agentcore_status(raw) == {"design_lead": "arn:design"}


# ── resolve (precedence) ────────────────────────────────────────────────────


class TestResolve:

    def _full_aws(self) -> dict[str, str]:
        return {
            "gpworkshop_design_lead":    "arn:aws:design",
            "gpworkshop_race_engineer":  "arn:aws:race",
            "gpworkshop_build_insights": "arn:aws:build",
        }

    def test_uses_aws_when_local_only(self):
        """The bug: agentcore status reports local-only (no ARN) but
        the runtime is live in AWS. Without the fallback, deploy.sh
        emitted empty env vars and broke the deployed Lambdas.
        """
        raw = json.dumps({
            "resources": [
                {"name": "design_lead",    "deploymentState": "local-only"},
                {"name": "race_engineer",  "deploymentState": "local-only"},
                {"name": "build_insights", "deploymentState": "local-only"},
            ],
        })
        out = mod.resolve(raw, self._full_aws(), existing_env={})
        assert out == {
            "DESIGN_LEAD_RUNTIME_ARN":    "arn:aws:design",
            "RACE_ENGINEER_RUNTIME_ARN":  "arn:aws:race",
            "BUILD_INSIGHTS_RUNTIME_ARN": "arn:aws:build",
        }

    def test_existing_env_wins(self):
        out = mod.resolve(
            json.dumps({"resources": [{"name": "design_lead", "agentRuntimeArn": "arn:status"}]}),
            self._full_aws(),
            existing_env={"DESIGN_LEAD_RUNTIME_ARN": "arn:env"},
        )
        assert out["DESIGN_LEAD_RUNTIME_ARN"] == "arn:env"

    def test_status_wins_over_aws(self):
        """When agentcore status has an ARN, prefer it over AWS list."""
        out = mod.resolve(
            json.dumps({"resources": [{"name": "design_lead", "agentRuntimeArn": "arn:status"}]}),
            self._full_aws(),
            existing_env={},
        )
        assert out["DESIGN_LEAD_RUNTIME_ARN"] == "arn:status"

    def test_partial_fallback(self):
        """status has 1, AWS has 3 — fill gaps from AWS."""
        raw = json.dumps({
            "resources": [
                {"name": "design_lead", "agentRuntimeArn": "arn:status:design"},
                {"name": "race_engineer", "deploymentState": "local-only"},
                {"name": "build_insights", "deploymentState": "local-only"},
            ],
        })
        out = mod.resolve(raw, self._full_aws(), existing_env={})
        assert out == {
            "DESIGN_LEAD_RUNTIME_ARN":    "arn:status:design",
            "RACE_ENGINEER_RUNTIME_ARN":  "arn:aws:race",
            "BUILD_INSIGHTS_RUNTIME_ARN": "arn:aws:build",
        }

    def test_missing_agent_omitted(self):
        """If AWS doesn't have the runtime either, the env var is
        omitted (not exported as empty) so the caller can detect it.
        """
        out = mod.resolve("", {"gpworkshop_design_lead": "arn:aws:design"}, existing_env={})
        assert out == {"DESIGN_LEAD_RUNTIME_ARN": "arn:aws:design"}
        assert "RACE_ENGINEER_RUNTIME_ARN" not in out

    def test_empty_inputs(self):
        assert mod.resolve("", {}, existing_env={}) == {}


# ── format_export_lines ─────────────────────────────────────────────────────


class TestFormatExportLines:

    def test_emits_export_per_var(self):
        lines = list(mod.format_export_lines({
            "DESIGN_LEAD_RUNTIME_ARN": "arn:1",
            "RACE_ENGINEER_RUNTIME_ARN": "arn:2",
        }))
        assert "export DESIGN_LEAD_RUNTIME_ARN=arn:1" in lines
        assert "export RACE_ENGINEER_RUNTIME_ARN=arn:2" in lines


# ── fetch_aws_runtime_arns ──────────────────────────────────────────────────


class TestFetchAwsRuntimeArns:

    def test_returns_empty_on_subprocess_error(self, monkeypatch):
        """If aws CLI is missing or call fails, return {} so callers
        can degrade gracefully (don't crash the deploy)."""
        import subprocess as sp

        def boom(*args, **kwargs):
            raise sp.CalledProcessError(1, "aws")

        monkeypatch.setattr(sp, "run", boom)
        assert mod.fetch_aws_runtime_arns() == {}

    def test_parses_aws_cli_output(self, monkeypatch):
        import subprocess as sp

        class FakeCompleted:
            stdout = json.dumps([
                ["gpworkshop_design_lead", "arn:aws:design"],
                ["gpworkshop_race_engineer", "arn:aws:race"],
            ])

        monkeypatch.setattr(sp, "run", lambda *a, **kw: FakeCompleted())
        out = mod.fetch_aws_runtime_arns()
        assert out == {
            "gpworkshop_design_lead": "arn:aws:design",
            "gpworkshop_race_engineer": "arn:aws:race",
        }
