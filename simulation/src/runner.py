"""CLI runner: simulate a strategy against a scenario.

Usage:
    python -m simulation --scenario simulation/scenarios/practice_01_classic.json --strategy simulation/strategies/classic_2stop_no_refuel.json
    python -m simulation --scenario simulation/scenarios/practice_01_classic.json --strategy simulation/strategies/classic_2stop_no_refuel.json --verbose
"""

from __future__ import annotations

import argparse
import json
import sys

from .engine import Scenario, Strategy, simulate
from .validator import validate


def main() -> None:
    parser = argparse.ArgumentParser(description="Grand Prix Strategy Race Simulator")
    parser.add_argument("--scenario", required=True, help="Path to scenario JSON file")
    parser.add_argument("--strategy", required=True, help="Path to strategy JSON file")
    parser.add_argument("--verbose", "-v", action="store_true", help="Print lap-by-lap breakdown")
    parser.add_argument("--json", action="store_true", help="Output results as JSON")
    args = parser.parse_args()

    scenario = Scenario.from_json(args.scenario)
    strategy = Strategy.from_json(args.strategy)

    # Validate first
    validation = validate(scenario, strategy)
    if not validation.valid:
        print(f"VALIDATION FAILED for {strategy.team_name}:", file=sys.stderr)
        for error in validation.errors:
            print(f"  - {error}", file=sys.stderr)
        sys.exit(1)

    # Simulate
    result = simulate(scenario, strategy)

    if args.json:
        output = {
            "team_name": result.team_name,
            "scenario_name": result.scenario_name,
            "total_time": round(result.total_time, 3),
            "total_time_formatted": result.total_time_formatted,
            "pit_stops": result.pit_stops,
            "laps": len(result.lap_results),
        }
        if args.verbose:
            output["lap_details"] = [
                {
                    "lap": lr.lap,
                    "compound": lr.compound,
                    "laps_on_tire": lr.laps_on_tire,
                    "degradation": round(lr.degradation, 3),
                    "fuel_remaining_kg": round(lr.fuel_remaining_kg, 2),
                    "fuel_effect": round(lr.fuel_effect, 3),
                    "weather_penalty": lr.weather_penalty,
                    "pit_stop": lr.pit_stop,
                    "total": round(lr.total, 3),
                }
                for lr in result.lap_results
            ]
        print(json.dumps(output, indent=2))
    else:
        print(f"{'=' * 50}")
        print(f"  Race Simulation: {result.scenario_name}")
        print(f"  Team: {result.team_name}")
        print(f"{'=' * 50}")
        print(f"  Total Race Time: {result.total_time_formatted}")
        print(f"  Total Time (s):  {result.total_time:.3f}")
        print(f"  Pit Stops:       {result.pit_stops}")
        print(f"  Laps:            {len(result.lap_results)}")
        print(f"{'=' * 50}")

        if args.verbose:
            print(f"\n{'Lap':>4} {'Compound':>10} {'TireAge':>8} {'Deg':>8} {'FuelKg':>8} {'FuelEff':>8} {'Weather':>8} {'Pit':>8} {'Total':>10}")
            print("-" * 82)
            for lr in result.lap_results:
                print(
                    f"{lr.lap:>4} {lr.compound:>10} {lr.laps_on_tire:>8} "
                    f"{lr.degradation:>8.3f} {lr.fuel_remaining_kg:>8.2f} {lr.fuel_effect:>8.3f} "
                    f"{lr.weather_penalty:>8.1f} {lr.pit_stop:>8.1f} {lr.total:>10.3f}"
                )


if __name__ == "__main__":
    main()
