"""Unit tests for infra.env_config — CDK context resolution."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "infra"))

from env_config import resolve_cf_suffix  # noqa: E402


def _ctx(mapping: dict):
    """Build a `context_get` callable from a dict."""
    return lambda k: mapping.get(k)


class TestResolveCfSuffix:
    def test_returns_context_value(self):
        ctx = _ctx({"cf_distribution_suffix": "20260101000000"})
        assert resolve_cf_suffix(ctx) == "20260101000000"

    def test_returns_empty_string_when_not_set(self):
        ctx = _ctx({})
        assert resolve_cf_suffix(ctx) == ""


class TestCdkJson:
    def test_cf_distribution_suffix_key_present(self):
        cdk_json = Path(__file__).resolve().parent.parent / "infra" / "cdk.json"
        cfg = json.loads(cdk_json.read_text())
        assert "cf_distribution_suffix" in cfg["context"]
