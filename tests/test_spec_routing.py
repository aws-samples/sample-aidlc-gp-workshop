"""Tests for agent routing during spec phase — ensures Design Lead handles
spec messages even after a previous build cycle."""
import sys
import types
from unittest.mock import MagicMock

# Snapshot sys.modules BEFORE any stubbing
_snapshot = dict(sys.modules)

# Stub heavy deps so we can import the handler module
for mod_name in ("boto3", "botocore", "botocore.config"):
    if mod_name not in sys.modules:
        sys.modules[mod_name] = MagicMock()

# Stub shared modules
_shared = types.ModuleType("shared")
_shared.db = MagicMock()
_shared.agentcore = MagicMock()
sys.modules["shared"] = _shared
sys.modules["shared.db"] = _shared.db
sys.modules["shared.agentcore"] = _shared.agentcore

sys.path.insert(0, "lambda/message_process")
from handler import _agent_type_for_phase  # noqa: E402

# Restore sys.modules to pre-stub state — remove EVERYTHING that wasn't there before
for key in list(sys.modules.keys()):
    if key not in _snapshot:
        del sys.modules[key]
for key, val in _snapshot.items():
    sys.modules[key] = val


class TestAgentTypeForPhase:
    def test_formation_lap_routes_to_design_lead(self):
        assert _agent_type_for_phase("formation_lap") == "design-lead"

    def test_product_discovery_routes_to_design_lead(self):
        assert _agent_type_for_phase("product_discovery") == "design-lead"

    def test_build_routes_to_race_engineer(self):
        assert _agent_type_for_phase("build") == "race-engineer"

    def test_build_insights_routes_to_build_insights(self):
        assert _agent_type_for_phase("build-insights") == "build-insights"

    def test_build_qa_routes_to_build_insights(self):
        assert _agent_type_for_phase("build-qa") == "build-insights"

    def test_unknown_phase_defaults_to_design_lead(self):
        assert _agent_type_for_phase("whatever") == "design-lead"

    def test_spec_after_build_routes_to_design_lead(self):
        assert _agent_type_for_phase("product_discovery") == "design-lead"
