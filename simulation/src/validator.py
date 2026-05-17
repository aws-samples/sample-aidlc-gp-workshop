"""Validates strategy JSON against a scenario's rules."""

from __future__ import annotations

from dataclasses import dataclass

from .engine import Scenario, Strategy


@dataclass
class ValidationResult:
    valid: bool
    errors: list[str]

    def __str__(self) -> str:
        if self.valid:
            return "Strategy is valid."
        return "Strategy is INVALID:\n" + "\n".join(f"  - {e}" for e in self.errors)


def validate(scenario: Scenario, strategy: Strategy) -> ValidationResult:
    """Validate a strategy against scenario rules. Returns all errors found."""
    errors: list[str] = []

    # 1. Check lap coverage: every lap from 1 to total_laps must be covered
    covered_laps = set()
    for stint in strategy.stints:
        for lap in range(stint.start_lap, stint.end_lap + 1):
            if lap in covered_laps:
                errors.append(f"Lap {lap} is covered by multiple stints (overlap).")
            covered_laps.add(lap)

    expected_laps = set(range(1, scenario.total_laps + 1))
    missing = expected_laps - covered_laps
    extra = covered_laps - expected_laps

    if missing:
        sorted_missing = sorted(missing)
        errors.append(f"Laps not covered: {sorted_missing}")
    if extra:
        sorted_extra = sorted(extra)
        errors.append(f"Laps outside race range: {sorted_extra}")

    # 2. Check stint ordering: stints must be sequential with no gaps
    for i in range(1, len(strategy.stints)):
        prev = strategy.stints[i - 1]
        curr = strategy.stints[i]
        if curr.start_lap != prev.end_lap + 1:
            errors.append(
                f"Gap or overlap between stint {i} (ends lap {prev.end_lap}) "
                f"and stint {i + 1} (starts lap {curr.start_lap})."
            )

    # 3. First stint must start at lap 1
    if strategy.stints and strategy.stints[0].start_lap != 1:
        errors.append(f"First stint starts at lap {strategy.stints[0].start_lap}, expected lap 1.")

    # 4. Last stint must end at total_laps
    if strategy.stints and strategy.stints[-1].end_lap != scenario.total_laps:
        errors.append(
            f"Last stint ends at lap {strategy.stints[-1].end_lap}, "
            f"expected lap {scenario.total_laps}."
        )

    # 5. At least 2 different DRY compounds (mandatory in dry races only)
    #    In wet races (scenario has rain weather windows), the rule is waived.
    has_rain = any(w.type == "rain" for w in scenario.weather_windows)
    compounds_used = {s.compound for s in strategy.stints}
    dry_compounds_used = {c for c in compounds_used if c.upper() not in ("WET", "INTERMEDIATE", "INTER")}
    if not has_rain and len(dry_compounds_used) < 2:
        errors.append(
            f"Only {len(dry_compounds_used)} dry compound(s) used ({dry_compounds_used}). "
            "At least 2 different dry compounds (SOFT/MEDIUM/HARD) are mandatory in dry races."
        )

    # 6. All compounds must be in available_compounds
    available = set(scenario.available_compounds.keys())
    invalid_compounds = compounds_used - available
    if invalid_compounds:
        errors.append(
            f"Compounds not available in scenario: {invalid_compounds}. "
            f"Available: {available}"
        )

    # 7. No empty stints
    for i, stint in enumerate(strategy.stints):
        if stint.end_lap < stint.start_lap:
            errors.append(f"Stint {i + 1} has end_lap ({stint.end_lap}) < start_lap ({stint.start_lap}).")

    # 8. pit_stops must match len(stints) - 1
    len(strategy.stints) - 1
    # We don't have pit_stops on Strategy dataclass, but we validate via the dict if needed

    # 9. First stint must not have refuel_kg > 0
    if strategy.stints and strategy.stints[0].refuel_kg > 0:
        errors.append("First stint cannot have refuel_kg > 0 (no pit stop before race start).")

    # 10. starting_fuel_kg must be > 0
    if strategy.starting_fuel_kg <= 0:
        errors.append(f"starting_fuel_kg must be > 0, got {strategy.starting_fuel_kg}.")

    # 11. Check fuel sufficiency lap-by-lap
    fuel_remaining = strategy.starting_fuel_kg
    for stint_idx, stint in enumerate(strategy.stints):
        if stint_idx > 0:
            fuel_remaining += stint.refuel_kg
        laps_in_stint = stint.end_lap - stint.start_lap + 1
        fuel_remaining -= scenario.fuel_kg_per_lap * laps_in_stint
        if fuel_remaining < -0.001:
            errors.append(
                f"Insufficient fuel: runs out during stint {stint_idx + 1} "
                f"({stint.compound}, laps {stint.start_lap}-{stint.end_lap}). "
                f"Deficit: {abs(fuel_remaining):.2f} kg."
            )
            break

    return ValidationResult(valid=len(errors) == 0, errors=errors)


def validate_dict(scenario: Scenario, strategy_data: dict) -> ValidationResult:
    """Validate a strategy dict, including pit_stops field consistency."""
    from .engine import Strategy
    strategy = Strategy.from_dict(strategy_data)

    result = validate(scenario, strategy)
    errors = list(result.errors)

    expected_pit_stops = len(strategy.stints) - 1
    declared_pit_stops = strategy_data.get("pit_stops")
    if declared_pit_stops is not None and declared_pit_stops != expected_pit_stops:
        errors.append(
            f"pit_stops ({declared_pit_stops}) does not match "
            f"number of stints - 1 ({expected_pit_stops})."
        )

    return ValidationResult(valid=len(errors) == 0, errors=errors)
