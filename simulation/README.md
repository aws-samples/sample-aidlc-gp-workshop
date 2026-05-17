# Grand Prix Race Simulation

Deterministic race simulation engine that scores pit-stop strategies against race scenarios.

## Directory Structure

```
simulation/
  src/             # Python source code
    engine.py      # Core sim engine (dataclasses + simulate())
    validator.py   # Strategy validation against scenario rules
    runner.py      # CLI entry point
  scenarios/       # Race scenario JSON files
  strategies/      # Sample strategy JSON files
  schemas/         # JSON Schema definitions for scenario + strategy
```

## Running the Simulator

All commands are run from the project root.

### Basic run

```bash
python -m simulation \
  --scenario simulation/scenarios/practice_01_classic.json \
  --strategy simulation/strategies/classic_2stop_no_refuel.json
```

### Verbose output (lap-by-lap breakdown)

```bash
python -m simulation \
  --scenario simulation/scenarios/practice_01_classic.json \
  --strategy simulation/strategies/classic_2stop_no_refuel.json \
  --verbose
```

### JSON output

```bash
python -m simulation \
  --scenario simulation/scenarios/practice_01_classic.json \
  --strategy simulation/strategies/classic_2stop_no_refuel.json \
  --json
```

Combine `--verbose --json` for full lap detail in JSON format.

## Available Scenarios

### Practice Scenarios

| File | Track | Laps | Notes |
|---|---|---|---|
| `practice_01_classic.json` | Melbourne | 57 | Dry race, 3 compounds (S/M/H) |
| `practice_02_degradation.json` | Singapore | 61 | High tyre degradation |
| `practice_03_rain.json` | Spa | 44 | Rain window laps 18-30, WET compound available |

### Championship Scenarios (24 rounds)

The `round_01_bahrain.json` through `round_24_abu_dhabi.json` files represent the full Grand Prix championship calendar. Each scenario includes unique track characteristics: varying lap counts, tyre degradation rates, weather windows, safety car windows, and pit traffic windows. Several rounds feature rain (e.g., Britain, Brazil, Singapore), testing the strategy's weather response. These are the scenarios used during the build phase to score teams on the leaderboard.

## Sample Strategies

| File | Scenario | Stops | Notes |
|---|---|---|---|
| `classic_2stop_no_refuel.json` | practice_01 | 2 | Full fuel load, no refueling |
| `classic_1stop_refuel.json` | practice_01 | 1 | Partial fuel + refuel at pit |
| `degradation_3stop.json` | practice_02 | 3 | Short stints for high-deg track |
| `rain_2stop_wet.json` | practice_03 | 2 | WET tyres during rain window |

## Strategy Format

```json
{
  "team_name": "Hallucination Racing",
  "starting_fuel_kg": 108.3,
  "pit_stops": 2,
  "strategy": [
    {"compound": "SOFT", "start_lap": 1, "end_lap": 14},
    {"compound": "MEDIUM", "start_lap": 15, "end_lap": 40},
    {"compound": "HARD", "start_lap": 41, "end_lap": 57, "refuel_kg": 0}
  ]
}
```

- `starting_fuel_kg` -- fuel loaded at race start (must be > 0)
- `pit_stops` -- must equal number of stints minus 1
- `refuel_kg` -- fuel added at the pit stop entering this stint (must be 0 for first stint, optional/defaults to 0)

## Fuel Model

The car burns `fuel_kg_per_lap` kg each lap. Heavier fuel load adds a time penalty:

```
fuel_effect = fuel_remaining_kg * fuel_effect_per_kg
```

Fuel decreases each lap and can increase at pit stops via `refuel_kg`. If the car runs out of fuel mid-race, the simulation raises an error.

## Validation Rules

The validator checks:

- Stints cover every lap 1 to total_laps (no gaps, no overlaps)
- At least 2 different compounds used
- All compounds exist in the scenario
- `pit_stops` matches `len(stints) - 1`
- First stint `refuel_kg` is 0
- `starting_fuel_kg` > 0
- Sufficient fuel to finish the race

## Running Tests

```bash
python -m pytest tests/test_unit_simulation.py -v
```
