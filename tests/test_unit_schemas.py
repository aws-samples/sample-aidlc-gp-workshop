"""Unit tests for JSON schema validation of scenarios and strategies."""

from pathlib import Path

import pytest
from jsonschema import validate, ValidationError

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class TestScenarioSchema:
    def test_classic_validates(self, scenario_classic, scenario_schema):
        validate(instance=scenario_classic, schema=scenario_schema)

    def test_degradation_validates(self, scenario_degradation, scenario_schema):
        validate(instance=scenario_degradation, schema=scenario_schema)

    def test_rain_validates(self, scenario_rain, scenario_schema):
        validate(instance=scenario_rain, schema=scenario_schema)

    def test_missing_required_field(self, scenario_schema):
        with pytest.raises(ValidationError):
            validate(instance={"scenario_name": "X"}, schema=scenario_schema)

    def test_negative_laps(self, scenario_schema):
        bad = {
            "scenario_name": "Bad",
            "total_laps": -1,
            "base_lap_time": 80.0,
            "pit_lane_time_loss": 22.0,
            "available_compounds": {
                "SOFT": {"deg_per_lap": 0.1, "cliff_lap": 10, "cliff_deg_seconds": 2.0},
                "HARD": {"deg_per_lap": 0.04, "cliff_lap": 40, "cliff_deg_seconds": 1.0},
            },
        }
        with pytest.raises(ValidationError):
            validate(instance=bad, schema=scenario_schema)

    def test_single_compound_fails(self, scenario_schema):
        bad = {
            "scenario_name": "Bad",
            "total_laps": 50,
            "base_lap_time": 80.0,
            "pit_lane_time_loss": 22.0,
            "available_compounds": {
                "SOFT": {"deg_per_lap": 0.1, "cliff_lap": 10, "cliff_deg_seconds": 2.0},
            },
        }
        with pytest.raises(ValidationError):
            validate(instance=bad, schema=scenario_schema)


class TestStrategySchema:
    def test_valid_strategy(self, valid_strategy_classic, strategy_schema):
        validate(instance=valid_strategy_classic, schema=strategy_schema)

    def test_empty_stints(self, strategy_schema):
        with pytest.raises(ValidationError):
            validate(
                instance={"team_name": "Test", "strategy": []},
                schema=strategy_schema,
            )

    def test_missing_team_name(self, strategy_schema):
        with pytest.raises(ValidationError):
            validate(
                instance={"strategy": [{"compound": "SOFT", "start_lap": 1, "end_lap": 10}]},
                schema=strategy_schema,
            )

    def test_stint_missing_compound(self, strategy_schema):
        with pytest.raises(ValidationError):
            validate(
                instance={"team_name": "T", "strategy": [{"start_lap": 1, "end_lap": 10}]},
                schema=strategy_schema,
            )
