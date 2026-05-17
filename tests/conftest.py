"""Shared fixtures for all test types."""

import json
import os
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Make simulation and lambda importable
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "lambda"))

REGION = os.environ.get("AWS_DEFAULT_REGION", "us-west-2")
STACK_NAME = os.environ.get("STACK_NAME", "GPGameStack")

# Lazy-loaded stack outputs (shared across fixtures)
_stack_outputs: dict | None = None


def _get_stack_outputs() -> dict:
    """Fetch CloudFormation stack outputs. Cached for the session."""
    global _stack_outputs
    if _stack_outputs is None:
        import boto3
        cfn = boto3.client("cloudformation", region_name=REGION)
        resp = cfn.describe_stacks(StackName=STACK_NAME)
        outputs = resp["Stacks"][0]["Outputs"]
        _stack_outputs = {o["OutputKey"]: o["OutputValue"] for o in outputs}
    return _stack_outputs


@pytest.fixture
def scenario_classic():
    with open(PROJECT_ROOT / "simulation" / "scenarios" / "practice_01_classic.json") as f:
        return json.load(f)


@pytest.fixture
def scenario_degradation():
    with open(PROJECT_ROOT / "simulation" / "scenarios" / "practice_02_degradation.json") as f:
        return json.load(f)


@pytest.fixture
def scenario_rain():
    with open(PROJECT_ROOT / "simulation" / "scenarios" / "practice_03_rain.json") as f:
        return json.load(f)


@pytest.fixture
def scenario_schema():
    with open(PROJECT_ROOT / "simulation" / "schemas" / "scenario.json") as f:
        return json.load(f)


@pytest.fixture
def strategy_schema():
    with open(PROJECT_ROOT / "simulation" / "schemas" / "strategy.json") as f:
        return json.load(f)


@pytest.fixture
def valid_strategy_classic():
    """A known-valid 2-stop strategy for practice_01_classic."""
    return {
        "team_name": "TestTeam",
        "starting_fuel_kg": 108.3,
        "pit_stops": 2,
        "strategy": [
            {"compound": "SOFT", "start_lap": 1, "end_lap": 14},
            {"compound": "MEDIUM", "start_lap": 15, "end_lap": 40},
            {"compound": "HARD", "start_lap": 41, "end_lap": 57},
        ],
    }


@pytest.fixture
def api_url():
    """HTTP API URL from env or CloudFormation stack outputs."""
    url = os.environ.get("GP_API_URL")
    if not url:
        url = _get_stack_outputs()["HttpUrl"]
    return url.rstrip("/")


@pytest.fixture
def ws_url():
    """WebSocket API URL from env or CloudFormation stack outputs."""
    url = os.environ.get("GP_WS_URL")
    if not url:
        url = _get_stack_outputs()["WsUrl"]
    return url
