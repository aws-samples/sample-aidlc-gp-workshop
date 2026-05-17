#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
SCENARIOS_DIR="$SCRIPT_DIR/scenarios"
STRATEGIES_DIR="$SCRIPT_DIR/strategies"

usage() {
  cat <<EOF
Grand Prix Race Simulator

Usage:
  $(basename "$0") <scenario> <strategy> [options]
  $(basename "$0") --list
  $(basename "$0") --all

Arguments:
  scenario    Scenario filename (without path), e.g. practice_01_classic.json
  strategy    Strategy filename (without path), e.g. classic_2stop_no_refuel.json

Options:
  -v, --verbose   Show lap-by-lap breakdown
  -j, --json      Output as JSON
  --list          List available scenarios and strategies
  --all           Run all matching scenario/strategy pairs

Examples:
  $(basename "$0") practice_01_classic.json classic_2stop_no_refuel.json
  $(basename "$0") practice_01_classic.json classic_1stop_refuel.json --verbose
  $(basename "$0") --all
  $(basename "$0") --list
EOF
  exit 0
}

list_files() {
  echo "Scenarios:"
  for f in "$SCENARIOS_DIR"/*.json; do
    echo "  $(basename "$f")"
  done
  echo ""
  echo "Strategies:"
  for f in "$STRATEGIES_DIR"/*.json; do
    echo "  $(basename "$f")"
  done
}

run_all() {
  local pairs=(
    "practice_01_classic.json:classic_2stop_no_refuel.json"
    "practice_01_classic.json:classic_1stop_refuel.json"
    "practice_02_degradation.json:degradation_3stop.json"
    "practice_03_rain.json:rain_2stop_wet.json"
  )
  for pair in "${pairs[@]}"; do
    scenario="${pair%%:*}"
    strategy="${pair##*:}"
    echo "--- $scenario + $strategy ---"
    cd "$PROJECT_ROOT" && python -m simulation \
      --scenario "$SCENARIOS_DIR/$scenario" \
      --strategy "$STRATEGIES_DIR/$strategy"
    echo ""
  done
}

[[ $# -eq 0 ]] && usage

case "$1" in
  -h|--help) usage ;;
  --list) list_files; exit 0 ;;
  --all) run_all; exit 0 ;;
esac

[[ $# -lt 2 ]] && { echo "Error: need both scenario and strategy filenames"; exit 1; }

SCENARIO="$SCENARIOS_DIR/$1"
STRATEGY="$STRATEGIES_DIR/$2"
shift 2

[[ ! -f "$SCENARIO" ]] && { echo "Error: scenario not found: $SCENARIO"; exit 1; }
[[ ! -f "$STRATEGY" ]] && { echo "Error: strategy not found: $STRATEGY"; exit 1; }

EXTRA_ARGS=()
for arg in "$@"; do
  case "$arg" in
    -v|--verbose) EXTRA_ARGS+=("--verbose") ;;
    -j|--json)    EXTRA_ARGS+=("--json") ;;
    *)            echo "Unknown option: $arg"; exit 1 ;;
  esac
done

cd "$PROJECT_ROOT" && python -m simulation \
  --scenario "$SCENARIO" \
  --strategy "$STRATEGY" \
  "${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"}"
