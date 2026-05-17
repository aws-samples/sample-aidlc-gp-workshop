"""Pre-baked sim_engine.py and test_strategy.py written to disk before the build.

These are deterministic — identical every build. Writing them before the LLM
runs eliminates 2 LLM turns (~80s) and removes ~4K tokens of scenarios from
the prompt.
"""

SIM_ENGINE_PY = '''\
"""Self-contained race simulation engine + strategy validator."""

import hashlib
import json
import random


def validate_strategy(scenario, strategy):
    """Validate strategy dict against scenario rules. Returns (valid, errors)."""
    errors = []
    stints = strategy["strategy"]
    total_laps = scenario["total_laps"]
    available = set(scenario["available_compounds"].keys())

    # Lap coverage
    covered = set()
    for stint in stints:
        for lap in range(stint["start_lap"], stint["end_lap"] + 1):
            if lap in covered:
                errors.append(f"Lap {lap} covered by multiple stints")
            covered.add(lap)

    expected = set(range(1, total_laps + 1))
    missing = expected - covered
    extra = covered - expected
    if missing:
        errors.append(f"Laps not covered: {sorted(missing)}")
    if extra:
        errors.append(f"Laps outside range: {sorted(extra)}")

    # Sequential stints
    for i in range(1, len(stints)):
        if stints[i]["start_lap"] != stints[i - 1]["end_lap"] + 1:
            errors.append(f"Gap between stint {i} and {i + 1}")

    if stints and stints[0]["start_lap"] != 1:
        errors.append(f"First stint starts at {stints[0][\'start_lap\']}, expected 1")

    if stints and stints[-1]["end_lap"] != total_laps:
        errors.append(f"Last stint ends at {stints[-1][\'end_lap\']}, expected {total_laps}")

    # At least 2 different DRY compounds (dry races only — waived if rain)
    has_rain = any(w.get("type") == "rain" for w in scenario.get("weather_windows", []))
    compounds_used = {s["compound"] for s in stints}
    dry_compounds = {c for c in compounds_used if c.upper() not in ("WET", "INTERMEDIATE", "INTER")}
    if not has_rain and len(dry_compounds) < 2:
        errors.append(f"Only {len(dry_compounds)} dry compound(s) used, need >= 2 different dry compounds")

    # Valid compounds
    invalid = compounds_used - available
    if invalid:
        errors.append(f"Invalid compounds: {invalid}")

    # No empty stints
    for i, s in enumerate(stints):
        if s["end_lap"] < s["start_lap"]:
            errors.append(f"Stint {i + 1} has end_lap < start_lap")

    # pit_stops field matches
    expected_pits = len(stints) - 1
    if strategy.get("pit_stops") is not None and strategy["pit_stops"] != expected_pits:
        errors.append(f"pit_stops ({strategy[\'pit_stops\']}) != stints-1 ({expected_pits})")

    # First stint refuel_kg must be 0
    if stints and stints[0].get("refuel_kg", 0) > 0:
        errors.append("First stint cannot have refuel_kg > 0")

    # starting_fuel_kg > 0
    if strategy.get("starting_fuel_kg", 0) <= 0:
        errors.append("starting_fuel_kg must be > 0")

    # Fuel sufficiency
    fuel = strategy["starting_fuel_kg"]
    for idx, stint in enumerate(stints):
        if idx > 0:
            fuel += stint.get("refuel_kg", 0)
        laps = stint["end_lap"] - stint["start_lap"] + 1
        fuel -= scenario["fuel_kg_per_lap"] * laps
        if fuel < -0.001:
            errors.append(f"Ran out of fuel during stint {idx + 1}")
            break

    return len(errors) == 0, errors


def simulate_race(scenario, strategy):
    """Simulate a race. Returns dict with total_time, pit_stops, dnf, dnf_lap."""
    team_name = strategy["team_name"]
    stints = strategy["strategy"]
    fuel_remaining = strategy["starting_fuel_kg"]

    seed = hashlib.md5(
        f"{team_name}|{scenario[\'scenario_name\']}".encode(),
        usedforsecurity=False,
    ).digest()
    rng = random.Random(seed)

    total_time = 0.0
    pit_stops = 0
    consecutive_wet_on_dry = 0
    weather_windows = scenario.get("weather_windows", [])
    pit_traffic_windows = scenario.get("pit_traffic_windows", [])
    safety_car_windows = scenario.get("safety_car_windows", [])

    def is_wet(lap):
        for w in weather_windows:
            if w["type"] == "rain" and w["start_lap"] <= lap <= w["end_lap"]:
                return True
        return False

    def is_wet_compound(compound):
        return compound.upper() in ("WET", "INTERMEDIATE", "INTER")

    def get_safety_car(lap):
        for sc in safety_car_windows:
            if sc["start_lap"] <= lap <= sc["end_lap"]:
                return sc
        return None

    def get_pit_traffic_penalty(lap):
        for p in pit_traffic_windows:
            if p["lap_start"] <= lap <= p["lap_end"]:
                return p["penalty"]
        return 0.0

    for stint_idx, stint in enumerate(stints):
        compound = stint["compound"]
        spec = scenario["available_compounds"][compound]
        wet_tyre = is_wet_compound(compound)

        if stint_idx > 0:
            fuel_remaining += stint.get("refuel_kg", 0)

        for lap in range(stint["start_lap"], stint["end_lap"] + 1):
            laps_on_tire = lap - stint["start_lap"] + 1

            sc_window = get_safety_car(lap)

            if sc_window:
                pit_cost = 0.0
                if stint_idx > 0 and lap == stint["start_lap"]:
                    pit_cost = scenario["pit_lane_time_loss"] * 0.4
                    pit_cost += get_pit_traffic_penalty(lap)
                    pit_stops += 1
                total_time += sc_window["lap_time"] + pit_cost
                fuel_remaining -= scenario["fuel_kg_per_lap"]
                continue

            if laps_on_tire < spec["cliff_lap"]:
                degradation = spec["deg_per_lap"] * laps_on_tire
            else:
                degradation = spec["cliff_deg_seconds"]

            compound_base_delta = spec.get("base_delta", 0.0)
            fuel_effect = fuel_remaining * scenario["fuel_effect_per_kg"]

            wet_track = is_wet(lap)
            weather_penalty = 0.0
            if wet_track and not wet_tyre:
                weather_penalty = 5.0
            elif not wet_track and wet_tyre:
                weather_penalty = 3.0

            if wet_track and not wet_tyre:
                consecutive_wet_on_dry += 1
                crash_prob = min(0.05 * consecutive_wet_on_dry, 0.50)
                if rng.random() < crash_prob:
                    return {"total_time": float("inf"), "pit_stops": pit_stops, "dnf": True, "dnf_lap": lap}
            else:
                consecutive_wet_on_dry = 0

            pit_cost = 0.0
            if stint_idx > 0 and lap == stint["start_lap"]:
                pit_cost = scenario["pit_lane_time_loss"]
                pit_cost += get_pit_traffic_penalty(lap)
                pit_stops += 1

            lap_time = (
                scenario["base_lap_time"]
                + compound_base_delta
                + degradation
                + scenario.get("car_delta", 0.0)
                + fuel_effect
                + weather_penalty
                + pit_cost
            )
            total_time += lap_time
            fuel_remaining -= scenario["fuel_kg_per_lap"]

    return {"total_time": total_time, "pit_stops": pit_stops, "dnf": False, "dnf_lap": None}
'''

TEST_STRATEGY_PY = '''\
"""Championship test runner — validates and simulates all 24 Grand Prix."""

import json
import sys

from smart_strategy import generate_strategy
from sim_engine import validate_strategy, simulate_race

SCENARIOS = [
  {"round": 1, "scenario_name": "Bahrain GP", "total_laps": 57, "base_lap_time": 90.5, "pit_lane_time_loss": 23.0, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.14, "cliff_lap": 13, "cliff_deg_seconds": 2.8, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.08, "cliff_lap": 28, "cliff_deg_seconds": 2.0, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.05, "cliff_lap": 42, "cliff_deg_seconds": 1.4, "base_delta": 0.2}}, "weather_windows": [], "pit_traffic_windows": [{"lap_start": 11, "lap_end": 15, "penalty": 3.0}], "safety_car_windows": [{"start_lap": 22, "end_lap": 25, "lap_time": 110.0}]},
  {"round": 2, "scenario_name": "Saudi Arabian GP", "total_laps": 50, "base_lap_time": 88.0, "pit_lane_time_loss": 22.5, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.11, "cliff_lap": 16, "cliff_deg_seconds": 2.3, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.06, "cliff_lap": 32, "cliff_deg_seconds": 1.6, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.035, "cliff_lap": 46, "cliff_deg_seconds": 1.1, "base_delta": 0.2}}, "weather_windows": [], "pit_traffic_windows": [{"lap_start": 14, "lap_end": 18, "penalty": 3.0}], "safety_car_windows": [{"start_lap": 30, "end_lap": 33, "lap_time": 108.0}]},
  {"round": 3, "scenario_name": "Australian GP", "total_laps": 58, "base_lap_time": 78.5, "pit_lane_time_loss": 22.0, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.12, "cliff_lap": 15, "cliff_deg_seconds": 2.5, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.07, "cliff_lap": 30, "cliff_deg_seconds": 1.8, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.04, "cliff_lap": 45, "cliff_deg_seconds": 1.2, "base_delta": 0.2}}, "weather_windows": [], "pit_traffic_windows": [{"lap_start": 13, "lap_end": 17, "penalty": 3.0}], "safety_car_windows": []},
  {"round": 4, "scenario_name": "Japanese GP", "total_laps": 53, "base_lap_time": 91.0, "pit_lane_time_loss": 22.0, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.13, "cliff_lap": 14, "cliff_deg_seconds": 2.6, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.075, "cliff_lap": 29, "cliff_deg_seconds": 1.9, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.045, "cliff_lap": 43, "cliff_deg_seconds": 1.3, "base_delta": 0.2}}, "weather_windows": [], "pit_traffic_windows": [{"lap_start": 12, "lap_end": 16, "penalty": 3.0}], "safety_car_windows": [{"start_lap": 15, "end_lap": 18, "lap_time": 112.0}]},
  {"round": 5, "scenario_name": "Chinese GP", "total_laps": 56, "base_lap_time": 94.0, "pit_lane_time_loss": 24.0, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.11, "cliff_lap": 17, "cliff_deg_seconds": 2.4, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.065, "cliff_lap": 33, "cliff_deg_seconds": 1.7, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.04, "cliff_lap": 48, "cliff_deg_seconds": 1.2, "base_delta": 0.2}, "WET": {"deg_per_lap": 0.05, "cliff_lap": 35, "cliff_deg_seconds": 1.5, "base_delta": 1.0}}, "weather_windows": [{"type": "rain", "start_lap": 28, "end_lap": 38}], "pit_traffic_windows": [{"lap_start": 15, "lap_end": 19, "penalty": 3.0}], "safety_car_windows": []},
  {"round": 6, "scenario_name": "Miami GP", "total_laps": 57, "base_lap_time": 89.5, "pit_lane_time_loss": 23.5, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.15, "cliff_lap": 12, "cliff_deg_seconds": 3.0, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.09, "cliff_lap": 26, "cliff_deg_seconds": 2.2, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.055, "cliff_lap": 40, "cliff_deg_seconds": 1.5, "base_delta": 0.2}}, "weather_windows": [], "pit_traffic_windows": [{"lap_start": 10, "lap_end": 14, "penalty": 3.0}], "safety_car_windows": [{"start_lap": 35, "end_lap": 38, "lap_time": 110.0}]},
  {"round": 7, "scenario_name": "Emilia Romagna GP", "total_laps": 63, "base_lap_time": 75.5, "pit_lane_time_loss": 21.5, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.12, "cliff_lap": 15, "cliff_deg_seconds": 2.5, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.07, "cliff_lap": 30, "cliff_deg_seconds": 1.8, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.04, "cliff_lap": 45, "cliff_deg_seconds": 1.2, "base_delta": 0.2}, "WET": {"deg_per_lap": 0.045, "cliff_lap": 38, "cliff_deg_seconds": 1.4, "base_delta": 1.0}}, "weather_windows": [{"type": "rain", "start_lap": 40, "end_lap": 55}], "pit_traffic_windows": [{"lap_start": 13, "lap_end": 17, "penalty": 3.0}], "safety_car_windows": []},
  {"round": 8, "scenario_name": "Monaco GP", "total_laps": 78, "base_lap_time": 73.0, "pit_lane_time_loss": 25.0, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.08, "cliff_lap": 22, "cliff_deg_seconds": 2.0, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.045, "cliff_lap": 40, "cliff_deg_seconds": 1.4, "base_delta": 0.0}, "WET": {"deg_per_lap": 0.04, "cliff_lap": 36, "cliff_deg_seconds": 1.3, "base_delta": 1.0}}, "weather_windows": [{"type": "rain", "start_lap": 50, "end_lap": 65}], "pit_traffic_windows": [{"lap_start": 20, "lap_end": 24, "penalty": 3.0}], "safety_car_windows": []},
  {"round": 9, "scenario_name": "Spanish GP", "total_laps": 66, "base_lap_time": 77.5, "pit_lane_time_loss": 22.0, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.13, "cliff_lap": 14, "cliff_deg_seconds": 2.6, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.075, "cliff_lap": 29, "cliff_deg_seconds": 1.9, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.045, "cliff_lap": 44, "cliff_deg_seconds": 1.3, "base_delta": 0.2}, "WET": {"deg_per_lap": 0.05, "cliff_lap": 35, "cliff_deg_seconds": 1.5, "base_delta": 1.0}}, "weather_windows": [{"type": "rain", "start_lap": 30, "end_lap": 42}], "pit_traffic_windows": [{"lap_start": 12, "lap_end": 16, "penalty": 3.0}], "safety_car_windows": []},
  {"round": 10, "scenario_name": "Canadian GP", "total_laps": 70, "base_lap_time": 73.5, "pit_lane_time_loss": 21.0, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.11, "cliff_lap": 16, "cliff_deg_seconds": 2.4, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.065, "cliff_lap": 31, "cliff_deg_seconds": 1.7, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.04, "cliff_lap": 45, "cliff_deg_seconds": 1.2, "base_delta": 0.2}, "WET": {"deg_per_lap": 0.05, "cliff_lap": 35, "cliff_deg_seconds": 1.5, "base_delta": 1.0}}, "weather_windows": [{"type": "rain", "start_lap": 52, "end_lap": 70}], "pit_traffic_windows": [{"lap_start": 14, "lap_end": 18, "penalty": 3.0}], "safety_car_windows": []},
  {"round": 11, "scenario_name": "Austrian GP", "total_laps": 71, "base_lap_time": 65.5, "pit_lane_time_loss": 20.0, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.14, "cliff_lap": 13, "cliff_deg_seconds": 2.7, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.08, "cliff_lap": 27, "cliff_deg_seconds": 2.0, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.05, "cliff_lap": 42, "cliff_deg_seconds": 1.4, "base_delta": 0.2}, "WET": {"deg_per_lap": 0.045, "cliff_lap": 37, "cliff_deg_seconds": 1.4, "base_delta": 1.0}}, "weather_windows": [{"type": "rain", "start_lap": 20, "end_lap": 35}], "pit_traffic_windows": [{"lap_start": 11, "lap_end": 15, "penalty": 3.0}], "safety_car_windows": []},
  {"round": 12, "scenario_name": "British GP", "total_laps": 52, "base_lap_time": 87.5, "pit_lane_time_loss": 22.5, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.12, "cliff_lap": 15, "cliff_deg_seconds": 2.5, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.07, "cliff_lap": 30, "cliff_deg_seconds": 1.8, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.04, "cliff_lap": 44, "cliff_deg_seconds": 1.2, "base_delta": 0.2}, "WET": {"deg_per_lap": 0.045, "cliff_lap": 38, "cliff_deg_seconds": 1.4, "base_delta": 1.0}}, "weather_windows": [{"type": "rain", "start_lap": 18, "end_lap": 30}], "pit_traffic_windows": [{"lap_start": 13, "lap_end": 17, "penalty": 3.0}], "safety_car_windows": []},
  {"round": 13, "scenario_name": "Belgian GP", "total_laps": 44, "base_lap_time": 105.0, "pit_lane_time_loss": 23.0, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.13, "cliff_lap": 14, "cliff_deg_seconds": 2.6, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.075, "cliff_lap": 28, "cliff_deg_seconds": 1.9, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.045, "cliff_lap": 41, "cliff_deg_seconds": 1.3, "base_delta": 0.2}}, "weather_windows": [], "pit_traffic_windows": [{"lap_start": 12, "lap_end": 16, "penalty": 3.0}], "safety_car_windows": [{"start_lap": 18, "end_lap": 21, "lap_time": 125.0}]},
  {"round": 14, "scenario_name": "Hungarian GP", "total_laps": 70, "base_lap_time": 77.0, "pit_lane_time_loss": 22.5, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.15, "cliff_lap": 12, "cliff_deg_seconds": 3.0, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.085, "cliff_lap": 25, "cliff_deg_seconds": 2.1, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.05, "cliff_lap": 38, "cliff_deg_seconds": 1.4, "base_delta": 0.2}, "WET": {"deg_per_lap": 0.05, "cliff_lap": 34, "cliff_deg_seconds": 1.5, "base_delta": 1.0}}, "weather_windows": [{"type": "rain", "start_lap": 55, "end_lap": 70}], "pit_traffic_windows": [{"lap_start": 10, "lap_end": 14, "penalty": 3.0}], "safety_car_windows": []},
  {"round": 15, "scenario_name": "Dutch GP", "total_laps": 72, "base_lap_time": 71.0, "pit_lane_time_loss": 20.5, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.13, "cliff_lap": 14, "cliff_deg_seconds": 2.6, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.07, "cliff_lap": 29, "cliff_deg_seconds": 1.8, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.04, "cliff_lap": 43, "cliff_deg_seconds": 1.2, "base_delta": 0.2}}, "weather_windows": [], "pit_traffic_windows": [{"lap_start": 12, "lap_end": 16, "penalty": 3.0}], "safety_car_windows": [{"start_lap": 40, "end_lap": 43, "lap_time": 92.0}]},
  {"round": 16, "scenario_name": "Italian GP", "total_laps": 53, "base_lap_time": 80.0, "pit_lane_time_loss": 24.5, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.09, "cliff_lap": 20, "cliff_deg_seconds": 2.0, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.05, "cliff_lap": 35, "cliff_deg_seconds": 1.5, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.03, "cliff_lap": 50, "cliff_deg_seconds": 1.0, "base_delta": 0.2}}, "weather_windows": [], "pit_traffic_windows": [{"lap_start": 18, "lap_end": 22, "penalty": 3.0}], "safety_car_windows": [{"start_lap": 28, "end_lap": 31, "lap_time": 100.0}]},
  {"round": 17, "scenario_name": "Azerbaijan GP", "total_laps": 51, "base_lap_time": 102.0, "pit_lane_time_loss": 25.5, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.10, "cliff_lap": 18, "cliff_deg_seconds": 2.2, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.06, "cliff_lap": 34, "cliff_deg_seconds": 1.6, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.035, "cliff_lap": 48, "cliff_deg_seconds": 1.1, "base_delta": 0.2}, "WET": {"deg_per_lap": 0.04, "cliff_lap": 36, "cliff_deg_seconds": 1.3, "base_delta": 1.0}}, "weather_windows": [{"type": "rain", "start_lap": 25, "end_lap": 38}], "pit_traffic_windows": [{"lap_start": 16, "lap_end": 20, "penalty": 3.0}], "safety_car_windows": []},
  {"round": 18, "scenario_name": "Singapore GP", "total_laps": 62, "base_lap_time": 97.0, "pit_lane_time_loss": 26.0, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.12, "cliff_lap": 15, "cliff_deg_seconds": 2.5, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.07, "cliff_lap": 30, "cliff_deg_seconds": 1.8, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.04, "cliff_lap": 44, "cliff_deg_seconds": 1.3, "base_delta": 0.2}, "WET": {"deg_per_lap": 0.05, "cliff_lap": 35, "cliff_deg_seconds": 1.5, "base_delta": 1.0}}, "weather_windows": [{"type": "rain", "start_lap": 45, "end_lap": 62}], "pit_traffic_windows": [{"lap_start": 13, "lap_end": 17, "penalty": 3.0}], "safety_car_windows": []},
  {"round": 19, "scenario_name": "United States GP", "total_laps": 56, "base_lap_time": 95.5, "pit_lane_time_loss": 23.0, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.12, "cliff_lap": 15, "cliff_deg_seconds": 2.5, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.07, "cliff_lap": 30, "cliff_deg_seconds": 1.8, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.04, "cliff_lap": 44, "cliff_deg_seconds": 1.2, "base_delta": 0.2}}, "weather_windows": [], "pit_traffic_windows": [{"lap_start": 13, "lap_end": 17, "penalty": 3.0}], "safety_car_windows": []},
  {"round": 20, "scenario_name": "Mexico GP", "total_laps": 71, "base_lap_time": 78.0, "pit_lane_time_loss": 22.0, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.14, "cliff_lap": 13, "cliff_deg_seconds": 2.8, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.08, "cliff_lap": 26, "cliff_deg_seconds": 2.0, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.05, "cliff_lap": 40, "cliff_deg_seconds": 1.4, "base_delta": 0.2}, "WET": {"deg_per_lap": 0.045, "cliff_lap": 36, "cliff_deg_seconds": 1.4, "base_delta": 1.0}}, "weather_windows": [{"type": "rain", "start_lap": 45, "end_lap": 60}], "pit_traffic_windows": [{"lap_start": 11, "lap_end": 15, "penalty": 3.0}], "safety_car_windows": []},
  {"round": 21, "scenario_name": "Brazilian GP", "total_laps": 71, "base_lap_time": 70.5, "pit_lane_time_loss": 20.5, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.13, "cliff_lap": 14, "cliff_deg_seconds": 2.6, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.075, "cliff_lap": 28, "cliff_deg_seconds": 1.9, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.045, "cliff_lap": 42, "cliff_deg_seconds": 1.3, "base_delta": 0.2}, "WET": {"deg_per_lap": 0.04, "cliff_lap": 40, "cliff_deg_seconds": 1.3, "base_delta": 1.0}}, "weather_windows": [{"type": "rain", "start_lap": 1, "end_lap": 71}], "pit_traffic_windows": [{"lap_start": 12, "lap_end": 16, "penalty": 3.0}], "safety_car_windows": []},
  {"round": 22, "scenario_name": "Las Vegas GP", "total_laps": 50, "base_lap_time": 93.0, "pit_lane_time_loss": 24.0, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.09, "cliff_lap": 19, "cliff_deg_seconds": 2.0, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.05, "cliff_lap": 36, "cliff_deg_seconds": 1.4, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.03, "cliff_lap": 48, "cliff_deg_seconds": 1.0, "base_delta": 0.2}}, "weather_windows": [], "pit_traffic_windows": [{"lap_start": 17, "lap_end": 21, "penalty": 3.0}], "safety_car_windows": [{"start_lap": 25, "end_lap": 28, "lap_time": 113.0}]},
  {"round": 23, "scenario_name": "Qatar GP", "total_laps": 57, "base_lap_time": 82.5, "pit_lane_time_loss": 22.0, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.16, "cliff_lap": 11, "cliff_deg_seconds": 3.2, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.09, "cliff_lap": 24, "cliff_deg_seconds": 2.2, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.055, "cliff_lap": 38, "cliff_deg_seconds": 1.5, "base_delta": 0.2}}, "weather_windows": [], "pit_traffic_windows": [{"lap_start": 9, "lap_end": 13, "penalty": 3.0}], "safety_car_windows": []},
  {"round": 24, "scenario_name": "Abu Dhabi GP", "total_laps": 58, "base_lap_time": 86.0, "pit_lane_time_loss": 23.0, "car_delta": 0.0, "fuel_kg_per_lap": 1.9, "fuel_effect_per_kg": 0.025, "available_compounds": {"SOFT": {"deg_per_lap": 0.11, "cliff_lap": 16, "cliff_deg_seconds": 2.3, "base_delta": -0.3}, "MEDIUM": {"deg_per_lap": 0.065, "cliff_lap": 31, "cliff_deg_seconds": 1.7, "base_delta": 0.0}, "HARD": {"deg_per_lap": 0.04, "cliff_lap": 45, "cliff_deg_seconds": 1.2, "base_delta": 0.2}}, "weather_windows": [], "pit_traffic_windows": [{"lap_start": 14, "lap_end": 18, "penalty": 3.0}], "safety_car_windows": []}
]


def run_scenario(scenario):
    round_num = scenario["round"]
    name = scenario["scenario_name"]
    try:
        strategy = generate_strategy(scenario)
        valid, errors = validate_strategy(scenario, strategy)
        if not valid:
            return {"round": round_num, "name": name, "time": 0, "pit_stops": 0, "fuel_start": 0, "valid": False, "_err": f"INVALID - {errors}"}
        fuel_start = round(strategy.get("starting_fuel_kg", 0), 1)
        result = simulate_race(scenario, strategy)
        if result["dnf"]:
            return {"round": round_num, "name": name, "time": 0, "pit_stops": result["pit_stops"], "fuel_start": fuel_start, "valid": False, "_err": f"DNF on lap {result['dnf_lap']}"}
        time_val = round(result["total_time"], 3)
        return {"round": round_num, "name": name, "time": time_val, "pit_stops": result["pit_stops"], "fuel_start": fuel_start, "valid": True, "_err": None}
    except Exception as e:
        return {"round": round_num, "name": name, "time": 0, "pit_stops": 0, "fuel_start": 0, "valid": False, "_err": f"ERROR - {e}"}


def main():
    from concurrent.futures import ThreadPoolExecutor, as_completed

    results = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(run_scenario, s): s for s in SCENARIOS}
        for future in as_completed(futures):
            results.append(future.result())
    results.sort(key=lambda r: r["round"])

    for r in results:
        if r["valid"]:
            print(f"Round {r['round']} ({r['name']}): {r['time']:.3f}s, {r['pit_stops']} stops")
        elif r.get("_err"):
            print(f"Round {r['round']} ({r['name']}): {r['_err']}", file=sys.stderr)

    # Strip internal _err key from output
    clean = [{k: v for k, v in r.items() if k != "_err"} for r in results]

    print()
    print("---RACE_RESULTS_START---")
    print(json.dumps(clean))
    print("---RACE_RESULTS_END---")

    valid_count = sum(1 for r in results if r["valid"])
    total_time = sum(r["time"] for r in results if r["valid"])
    print(f"\\nChampionship Summary: {valid_count}/24 valid, total time {total_time:.3f}s")
    print(f"  {\'Round\':<6} {\'Name\':<25} {\'Time\':>12} {\'Stops\':>6} {\'Valid\':>6}")
    print(f"  {\'-\' * 6} {\'-\' * 25} {\'-\' * 12} {\'-\' * 6} {\'-\' * 6}")
    for r in results:
        time_str = f"{r[\'time\']:.3f}" if r["valid"] else "DNF/ERR"
        valid_str = "Y" if r["valid"] else "N"
        print(f"  {r[\'round\']:<6} {r[\'name\']:<25} {time_str:>12} {r[\'pit_stops\']:>6} {valid_str:>6}")


if __name__ == "__main__":
    main()
'''
