"""Deterministic Grand Prix race simulation engine.

Calculates total race time for a given strategy against a scenario.
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass, field


@dataclass
class CompoundSpec:
    deg_per_lap: float
    cliff_lap: int
    cliff_deg_seconds: float
    base_delta: float = 0.0


@dataclass
class WeatherWindow:
    type: str  # "rain" or "dry"
    start_lap: int
    end_lap: int
    probability: float  # Not used in deterministic sim — always applies


@dataclass
class PitTrafficWindow:
    lap_start: int
    lap_end: int
    penalty: float


@dataclass
class SafetyCarWindow:
    start_lap: int
    end_lap: int
    lap_time: float


@dataclass
class Scenario:
    scenario_name: str
    total_laps: int
    base_lap_time: float
    pit_lane_time_loss: float
    car_delta: float
    fuel_kg_per_lap: float
    fuel_effect_per_kg: float
    available_compounds: dict[str, CompoundSpec]
    weather_windows: list[WeatherWindow]
    pit_traffic_windows: list[PitTrafficWindow] = field(default_factory=list)
    safety_car_windows: list[SafetyCarWindow] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict) -> "Scenario":
        compounds = {}
        for name, spec in data["available_compounds"].items():
            compounds[name] = CompoundSpec(
                deg_per_lap=spec["deg_per_lap"],
                cliff_lap=spec["cliff_lap"],
                cliff_deg_seconds=spec["cliff_deg_seconds"],
                base_delta=spec.get("base_delta", 0.0),
            )
        windows = []
        for w in data.get("weather_windows", []):
            windows.append(WeatherWindow(
                type=w["type"],
                start_lap=w["start_lap"],
                end_lap=w["end_lap"],
                probability=w.get("probability", 1.0),
            ))
        pit_traffic = []
        for p in data.get("pit_traffic_windows", []):
            pit_traffic.append(PitTrafficWindow(
                lap_start=p["lap_start"],
                lap_end=p["lap_end"],
                penalty=p["penalty"],
            ))
        safety_cars = []
        for sc in data.get("safety_car_windows", []):
            safety_cars.append(SafetyCarWindow(
                start_lap=sc["start_lap"],
                end_lap=sc["end_lap"],
                lap_time=sc["lap_time"],
            ))
        return cls(
            scenario_name=data["scenario_name"],
            total_laps=data["total_laps"],
            base_lap_time=data["base_lap_time"],
            pit_lane_time_loss=data["pit_lane_time_loss"],
            car_delta=data.get("car_delta", 0.0),
            fuel_kg_per_lap=data["fuel_kg_per_lap"],
            fuel_effect_per_kg=data["fuel_effect_per_kg"],
            available_compounds=compounds,
            weather_windows=windows,
            pit_traffic_windows=pit_traffic,
            safety_car_windows=safety_cars,
        )

    @classmethod
    def from_json(cls, path: str) -> "Scenario":
        with open(path) as f:
            return cls.from_dict(json.load(f))


@dataclass
class Stint:
    compound: str
    start_lap: int
    end_lap: int
    refuel_kg: float = 0.0


@dataclass
class Strategy:
    team_name: str
    starting_fuel_kg: float
    stints: list[Stint]

    @classmethod
    def from_dict(cls, data: dict) -> "Strategy":
        stints = []
        for s in data["strategy"]:
            stints.append(Stint(
                compound=s["compound"],
                start_lap=s["start_lap"],
                end_lap=s["end_lap"],
                refuel_kg=s.get("refuel_kg", 0.0),
            ))
        return cls(
            team_name=data["team_name"],
            starting_fuel_kg=data["starting_fuel_kg"],
            stints=stints,
        )

    @classmethod
    def from_json(cls, path: str) -> "Strategy":
        with open(path) as f:
            return cls.from_dict(json.load(f))


@dataclass
class LapResult:
    lap: int
    compound: str
    laps_on_tire: int
    base: float
    degradation: float
    fuel_remaining_kg: float
    fuel_effect: float
    weather_penalty: float
    car_delta: float
    pit_stop: float
    total: float
    compound_base_delta: float = 0.0
    safety_car: bool = False


@dataclass
class RaceResult:
    team_name: str
    scenario_name: str
    total_time: float
    lap_results: list[LapResult]
    pit_stops: int
    dnf: bool = False
    dnf_lap: int | None = None

    @property
    def total_time_formatted(self) -> str:
        if self.dnf:
            return "DNF"
        minutes = int(self.total_time // 60)
        seconds = self.total_time % 60
        return f"{minutes}:{seconds:06.3f}"


def _is_wet(scenario: Scenario, lap: int) -> bool:
    """Check if it's raining on a given lap (deterministic: probability ignored)."""
    for w in scenario.weather_windows:
        if w.type == "rain" and w.start_lap <= lap <= w.end_lap:
            return True
    return False


def _is_wet_compound(compound: str) -> bool:
    return compound.upper() in ("WET", "INTERMEDIATE", "INTER")


def _is_safety_car(scenario: Scenario, lap: int) -> SafetyCarWindow | None:
    """Return the active safety car window for a lap, or None."""
    for sc in scenario.safety_car_windows:
        if sc.start_lap <= lap <= sc.end_lap:
            return sc
    return None


def _pit_traffic_penalty(scenario: Scenario, lap: int) -> float:
    """Return the pit traffic penalty for pitting on a given lap."""
    for p in scenario.pit_traffic_windows:
        if p.lap_start <= lap <= p.lap_end:
            return p.penalty
    return 0.0


def simulate(scenario: Scenario, strategy: Strategy) -> RaceResult:
    """Run a deterministic race simulation. Returns lap-by-lap results."""
    lap_results: list[LapResult] = []
    pit_stops = 0
    fuel_remaining = strategy.starting_fuel_kg

    # Seeded PRNG for crash rolls — deterministic per team+scenario
    seed = hashlib.md5(
        f"{strategy.team_name}|{scenario.scenario_name}".encode(),
        usedforsecurity=False,
    ).digest()
    rng = random.Random(seed)

    consecutive_wet_laps_on_dry = 0

    for stint_idx, stint in enumerate(strategy.stints):
        compound_spec = scenario.available_compounds[stint.compound]
        is_wet_tyre = _is_wet_compound(stint.compound)

        if stint_idx > 0:
            fuel_remaining += stint.refuel_kg

        for lap in range(stint.start_lap, stint.end_lap + 1):
            laps_on_tire = lap - stint.start_lap + 1

            # Check for safety car
            sc_window = _is_safety_car(scenario, lap)

            if sc_window:
                # Safety car: flat lap time, reduced pit cost
                compound_base_delta = 0.0
                degradation = 0.0
                fuel_effect = 0.0
                weather_penalty = 0.0

                pit_stop = 0.0
                if stint_idx > 0 and lap == stint.start_lap:
                    pit_stop = scenario.pit_lane_time_loss * 0.4
                    pit_stop += _pit_traffic_penalty(scenario, lap)
                    pit_stops += 1

                total = sc_window.lap_time + pit_stop

                lap_results.append(LapResult(
                    lap=lap,
                    compound=stint.compound,
                    laps_on_tire=laps_on_tire,
                    base=sc_window.lap_time,
                    degradation=degradation,
                    fuel_remaining_kg=fuel_remaining,
                    fuel_effect=fuel_effect,
                    weather_penalty=weather_penalty,
                    car_delta=0.0,
                    pit_stop=pit_stop,
                    total=total,
                    compound_base_delta=compound_base_delta,
                    safety_car=True,
                ))

                fuel_remaining -= scenario.fuel_kg_per_lap
                continue

            # Normal lap
            # Degradation: cliff replaces normal rate
            if laps_on_tire < compound_spec.cliff_lap:
                degradation = compound_spec.deg_per_lap * laps_on_tire
            else:
                degradation = compound_spec.cliff_deg_seconds

            # Compound base delta
            compound_base_delta = compound_spec.base_delta

            # Fuel effect: heavier car = slower
            fuel_effect = fuel_remaining * scenario.fuel_effect_per_kg

            # Weather penalty
            wet_track = _is_wet(scenario, lap)
            weather_penalty = 0.0
            if wet_track and not is_wet_tyre:
                weather_penalty = 5.0  # Dry tyres in rain
            elif not wet_track and is_wet_tyre:
                weather_penalty = 3.0  # Wet tyres on dry

            # Crash/DNF check: dry tyres on wet track
            if wet_track and not is_wet_tyre:
                consecutive_wet_laps_on_dry += 1
                crash_prob = min(0.05 * consecutive_wet_laps_on_dry, 0.50)
                if rng.random() < crash_prob:
                    return RaceResult(
                        team_name=strategy.team_name,
                        scenario_name=scenario.scenario_name,
                        total_time=float("inf"),
                        lap_results=lap_results,
                        pit_stops=pit_stops,
                        dnf=True,
                        dnf_lap=lap,
                    )
            else:
                consecutive_wet_laps_on_dry = 0

            # Pit stop: applied on the first lap of each stint after the first
            pit_stop = 0.0
            if stint_idx > 0 and lap == stint.start_lap:
                pit_stop = scenario.pit_lane_time_loss
                pit_stop += _pit_traffic_penalty(scenario, lap)
                pit_stops += 1

            total = (
                scenario.base_lap_time
                + compound_base_delta
                + degradation
                + scenario.car_delta
                + fuel_effect
                + weather_penalty
                + pit_stop
            )

            lap_results.append(LapResult(
                lap=lap,
                compound=stint.compound,
                laps_on_tire=laps_on_tire,
                base=scenario.base_lap_time,
                degradation=degradation,
                fuel_remaining_kg=fuel_remaining,
                fuel_effect=fuel_effect,
                weather_penalty=weather_penalty,
                car_delta=scenario.car_delta,
                pit_stop=pit_stop,
                total=total,
                compound_base_delta=compound_base_delta,
            ))

            fuel_remaining -= scenario.fuel_kg_per_lap

        if fuel_remaining < -0.001:
            raise ValueError(
                f"Ran out of fuel during stint {stint_idx + 1} "
                f"({stint.compound}, laps {stint.start_lap}-{stint.end_lap}). "
                f"Fuel remaining: {fuel_remaining:.2f} kg"
            )

    total_time = sum(lr.total for lr in lap_results)

    return RaceResult(
        team_name=strategy.team_name,
        scenario_name=scenario.scenario_name,
        total_time=total_time,
        lap_results=lap_results,
        pit_stops=pit_stops,
    )
