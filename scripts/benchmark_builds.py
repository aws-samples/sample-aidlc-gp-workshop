#!/usr/bin/env python3
"""Benchmark all 8 approach × methodology combinations.

Runs builds SEQUENTIALLY on a single team to avoid AgentCore concurrency issues.
Collects timing, tokens, race results, retry patterns for analysis.

Usage: python scripts/benchmark_builds.py [--team hallucination] [--runs 5] [--profile NAME]
"""

import argparse
import json
import os
import time
import uuid
from datetime import datetime, timezone

import boto3
from boto3.dynamodb.conditions import Key

TABLE_NAME = "GPGameTable"
REGION = "us-west-2"

APPROACHES = ["Heuristic", "Dynamic Programming", "Enumerate & Simulate", "LLM-based"]
METHODOLOGIES = ["Diff & Review", "TDD"]

PRD_TEMPLATE = """\
# PRD: AI Race Strategist — {team_name}

## 1. Overview & Purpose
You are building an AI Race Strategist that reads live race conditions and decides when to pit and which tyres to fit.

## 2. Objectives & Success Metrics
- Minimise total race time across 24 championship scenarios
- Produce valid strategy JSON for every scenario

## 3. Constraints & Assumptions
- Strategy output must conform to the fixed JSON schema
- Available compounds per scenario
- Each pit stop costs 20-26 seconds (track-dependent)
- Fuel load affects lap time (~0.025s per kg, ~1.9 kg/lap burn rate)
- Dry tyres in rain: +5s/lap + escalating crash probability
- Wet tyres on dry: +3s/lap penalty

## 4. Features & Requirements
### Risk Profile
Conservative — protect points, minimise DNFs, favour safe strategies.

### Tyre Selection Logic
Start on MEDIUM compound for balanced pace and durability. Switch to HARD for the second stint. Pit 3 laps before the tyre cliff.

### Pit Stop Rules
Default to a one-stop strategy. Two stops only when the race exceeds 60 laps or when weather forces an additional stop.

### Fuel Load Strategy
Always start with a full fuel tank. No refuelling stops.

### Weather Response
Switch to WET tyres immediately when rain starts. Zero tolerance for crash risk.

### Implementation Approach
The Race Engineer should use the **{approach}** approach to build the strategy code.{approach_detail}

### Coding Methodology
The Race Engineer should use the **{methodology}** methodology.{methodology_detail}

## 5. Release Criteria
- Valid JSON output for all 24 race scenarios
- No runtime errors or exceptions during simulation
- Handles weather transitions without DNF
"""

APPROACH_DETAILS = {
    "Heuristic": "\nUse rule-based if/then logic driven by the spec decisions above.",
    "Dynamic Programming": "\nUse a dynamic programming shortest-path algorithm across all lap/compound states.",
    "Enumerate & Simulate": "\nEnumerate all valid strategy combinations, simulate each, and keep the fastest.",
    "LLM-based": "\nSend each scenario to an LLM via Bedrock invoke_model and parse the response.",
}

METHODOLOGY_DETAILS = {
    "TDD": "\nWrite tests first (TDD) — create validation tests before strategy code.",
    "Diff & Review": "\nUse Diff & Review — write code, test, fix iteratively.",
}


def get_table():
    return boto3.resource("dynamodb", region_name=REGION).Table(TABLE_NAME)


def reset_team_for_build(table, team_id):
    """Reset META for a clean build. GEN# items are preserved for post-analysis."""
    table.update_item(
        Key={"pk": f"TEAM#{team_id}", "sk": "META"},
        UpdateExpression="SET prd_locked = :locked, prd_content = :prd, design_revealed = :dr, phase = :ph, prd_sections_complete = :pc, token_budget = :tb, race_results = :rr, build_session_id = :bs",
        ExpressionAttributeValues={
            ":locked": False,
            ":prd": "",
            ":dr": False,
            ":ph": "lobby",
            ":pc": 0,
            ":tb": 50000,
            ":rr": "",
            ":bs": "",
        },
    )


def setup_prd(table, team_id, team_name, approach, methodology):
    """Write PRD with approach + methodology keywords and lock it."""
    prd = PRD_TEMPLATE.format(
        team_name=team_name,
        approach=approach,
        approach_detail=APPROACH_DETAILS[approach],
        methodology=methodology,
        methodology_detail=METHODOLOGY_DETAILS[methodology],
    )
    build_sid = uuid.uuid4().hex + uuid.uuid4().hex[:2]
    table.update_item(
        Key={"pk": f"TEAM#{team_id}", "sk": "META"},
        UpdateExpression="SET prd_locked = :locked, prd_content = :prd, design_revealed = :dr, phase = :ph, prd_sections_complete = :pc, build_session_id = :bs",
        ExpressionAttributeValues={
            ":locked": True,
            ":prd": prd,
            ":dr": True,
            ":ph": "product_discovery",
            ":pc": 6,
            ":bs": build_sid,
        },
    )


def trigger_build(table, team_id, approach, methodology):
    """Create GEN# item and async-invoke message_process Lambda."""
    resp = table.query(
        KeyConditionExpression=Key("pk").eq(f"TEAM#{team_id}") & Key("sk").begins_with("GEN#"),
        Select="COUNT",
    )
    version = resp.get("Count", 0) + 1

    now = datetime.now(timezone.utc)
    ts = now.strftime("%Y-%m-%dT%H:%M:%S.%f")
    uid = uuid.uuid4().hex[:8]
    gen_sk = f"GEN#{ts}#{uid}"
    table.put_item(Item={
        "pk": f"TEAM#{team_id}",
        "sk": gen_sk,
        "version": version,
        "status": "running",
        "tokens_used": 0,
        "started_at": ts,
        "completed_at": "",
        "summary": "",
        "response": "",
        "error": "",
        "build_events": [],
        "current_output": "Race Engineer is working...",
        "tokens_estimated": 0,
        "approach": approach,
        "methodology": methodology,
    })

    lam = boto3.client("lambda", region_name=REGION)
    lam.invoke(
        FunctionName="gp-game-message-process",
        InvocationType="Event",
        Payload=json.dumps({
            "team_id": team_id,
            "message": "__BUILD__",
            "nickname": "__system__",
            "gen_sk": gen_sk,
        }),
    )
    return gen_sk


def poll_build(table, team_id, gen_sk, timeout=600):
    """Poll a single build until completion or timeout.

    Builds run asynchronously in message_process Lambda → Race Engineer
    AgentCore runtime, which writes progress back to DynamoDB as it streams.
    There is no push channel available to this script, so we poll the GEN#
    item's `status` field. 10 s matches the cadence of meaningful state
    transitions (build_events append roughly every 5-15 s); shorter intervals
    just burn read-capacity units without surfacing new information.
    """
    start = time.time()
    while (time.time() - start) < timeout:
        # Intentional poll interval — DynamoDB has no change stream exposed
        # here, so we back off between reads. See docstring.
        time.sleep(10)  # nosemgrep: arbitrary-sleep -- poll interval, see docstring
        elapsed = int(time.time() - start)

        resp = table.get_item(Key={"pk": f"TEAM#{team_id}", "sk": gen_sk})
        item = resp.get("Item", {})
        status = item.get("status", "unknown")
        tokens = int(item.get("tokens_estimated", 0))

        if status in ("complete", "completed", "failed", "error"):
            return parse_build_result(item, elapsed)
        print(f"    [{elapsed:>3d}s] status={status}  tokens={tokens:,}")

    return {"status": "timeout", "duration_s": timeout}


def parse_build_result(item, poll_elapsed):
    """Parse a completed GEN# item into a result dict."""
    status = item.get("status", "unknown")
    tokens = int(item.get("tokens_estimated", 0) or item.get("tokens_used", 0))
    events = item.get("build_events", [])
    started_at = item.get("started_at", "")
    completed_at = item.get("completed_at", "")

    # Compute real duration from timestamps
    duration_s = poll_elapsed
    if started_at and completed_at:
        try:
            s = datetime.fromisoformat(started_at)
            c = datetime.fromisoformat(completed_at)
            duration_s = max(0, int((c - s).total_seconds()))
        except (ValueError, TypeError):
            pass

    # Parse race results — check build_events first (most reliable), then GEN# fields, then response text
    response_text = item.get("response", "") or item.get("current_output", "")
    valid_count = 0
    total_time = 0.0
    dnf_count = int(item.get("dnf_count", 0))

    # Source 1: build_events race_results event (set by early_exit in main.py)
    for e in events:
        if e.get("event_type") == "race_results":
            try:
                race_results = json.loads(e.get("results_json", "[]"))
                valid_count = sum(1 for r in race_results if r.get("valid"))
                dnf_count = sum(1 for r in race_results if not r.get("valid"))
                total_time = sum(r.get("time", 0) for r in race_results if r.get("valid"))
            except Exception:
                pass
            break

    # Source 2: GEN# item fields set by _handle_build_response
    if not valid_count:
        gen_race_time = float(item.get("total_race_time_s", 0))
        if gen_race_time > 0:
            total_time = gen_race_time
            valid_count = 24 - dnf_count  # approximate

    # Source 3: response text markers (fallback)
    if not valid_count and "RACE_RESULTS_START" in response_text:
        try:
            rj = response_text.split("RACE_RESULTS_START---")[1].split("---RACE_RESULTS_END")[0].strip()
            race_results = json.loads(rj)
            valid_count = sum(1 for r in race_results if r.get("valid"))
            dnf_count = sum(1 for r in race_results if not r.get("valid"))
            total_time = sum(r.get("time", 0) for r in race_results if r.get("valid"))
        except Exception:
            pass

    # Count retries: how many Bash events (test runs) occurred
    test_runs = sum(1 for e in events if e.get("event_type") == "code_exec" and "test_strategy" in str(e.get("snippet", "")))
    file_writes = sum(1 for e in events if e.get("event_type") == "file_write")

    # Extract num_turns and duration_api_ms from timing events
    num_turns = 0
    duration_api_ms = 0
    for e in events:
        if e.get("event_type") == "timing" and e.get("step") == "result":
            num_turns = int(e.get("num_turns", 0))
            duration_api_ms = int(e.get("duration_api_ms", 0))

    # Check for common error patterns in response + current_output
    all_text = response_text + " " + (item.get("current_output", "") or "")
    error_patterns = {
        "weather_key_bug": "condition" in all_text.lower() and "'type'" in all_text.lower(),
        "compound_missing": "keyerror" in all_text.lower() or "not in available" in all_text.lower(),
        "fuel_error": "fuel" in all_text.lower() and "error" in all_text.lower(),
        "validation_fail": "INVALID" in all_text or "FAIL" in all_text,
        "import_error": "importerror" in all_text.lower() or "modulenotfounderror" in all_text.lower(),
    }

    return {
        "status": status,
        "duration_s": duration_s,
        "duration_api_ms": duration_api_ms,
        "tokens": tokens,
        "valid_races": valid_count,
        "dnf_count": dnf_count,
        "total_time": round(total_time, 1),
        "test_runs": test_runs,
        "file_writes": file_writes,
        "num_turns": num_turns,
        "events_count": len(events),
        "error_patterns": {k: v for k, v in error_patterns.items() if v},
        "error": item.get("error", ""),
    }


def main():
    parser = argparse.ArgumentParser(description="Benchmark 8 build combinations")
    parser.add_argument("--team", default="hallucination", help="Team ID to use")
    parser.add_argument("--timeout", type=int, default=600, help="Per-build timeout in seconds")
    parser.add_argument("--runs", type=int, default=1, help="Number of runs per combination")
    parser.add_argument("--profile", default=None, help="AWS CLI profile (default: AWS_PROFILE env var, or default credential chain)")
    args = parser.parse_args()

    if args.profile:
        os.environ["AWS_PROFILE"] = args.profile
        os.environ.pop("AWS_DEFAULT_PROFILE", None)

    team_id = args.team
    table = get_table()
    num_runs = args.runs

    # Get team name from META
    meta = table.get_item(Key={"pk": f"TEAM#{team_id}", "sk": "META"}).get("Item", {})
    team_name = meta.get("team_name", team_id)

    combinations = [(a, m) for a in APPROACHES for m in METHODOLOGIES]
    total_builds = len(combinations) * num_runs

    print("=" * 80)
    print(f"GP Game — Benchmark: {len(combinations)} Combinations × {num_runs} Runs = {total_builds} Builds")
    print(f"Team: {team_id} ({team_name})")
    print(f"Started: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 80)

    results = []
    build_num = 0
    for run in range(1, num_runs + 1):
        for i, (approach, methodology) in enumerate(combinations):
            build_num += 1
            label = f"{approach} + {methodology}"
            print(f"\n[{build_num}/{total_builds}] Run {run}/{num_runs} — {label}")
            print("-" * 60)

            # Reset team
            print("  Resetting team...")
            reset_team_for_build(table, team_id)

            # Setup PRD
            print("  Setting up PRD...")
            setup_prd(table, team_id, team_name, approach, methodology)

            # Trigger build
            print("  Triggering build...")
            gen_sk = trigger_build(table, team_id, approach, methodology)
            print(f"  gen_sk: {gen_sk}")

            # Poll for completion
            result = poll_build(table, team_id, gen_sk, timeout=args.timeout)
            result["approach"] = approach
            result["methodology"] = methodology
            result["gen_sk"] = gen_sk
            result["run"] = run
            results.append(result)

            print(f"  RESULT: status={result['status']}  duration={result['duration_s']}s  "
                  f"tokens={result['tokens']:,}  races={result['valid_races']}/24  "
                  f"test_runs={result['test_runs']}  turns={result['num_turns']}")
            if result.get("total_time"):
                print(f"  RACE TIME: {result['total_time']:.1f}s ({result['total_time']/3600:.1f}h)")
            if result.get("error_patterns"):
                print(f"  ERRORS: {result['error_patterns']}")
            if result.get("error"):
                print(f"  ERROR: {result['error'][:200]}")

    # Summary
    print("\n" + "=" * 80)
    print("BENCHMARK SUMMARY")
    print("=" * 80)
    print(f"\n{'#':<3} {'Run':<4} {'Approach':<25} {'Method':<14} {'Time':>6} {'Tokens':>10} {'Races':>7} {'Runs':>5} {'Turns':>6} {'ChampTime':>12} {'Status'}")
    print("-" * 110)
    for i, r in enumerate(results):
        dur = f"{r['duration_s']}s"
        tok = f"{r['tokens']:,}"
        races = f"{r['valid_races']}/24"
        runs = str(r['test_runs'])
        turns = str(r['num_turns'])
        champ = f"{r['total_time']:.1f}s" if r['total_time'] else "N/A"
        print(f"{i+1:<3} {r.get('run',1):<4} {r['approach']:<25} {r['methodology']:<14} {dur:>6} {tok:>10} {races:>7} {runs:>5} {turns:>6} {champ:>12} {r['status']}")

    # Aggregated analysis
    completed = [r for r in results if r["status"] in ("complete", "completed")]
    if completed:
        avg_duration = sum(r["duration_s"] for r in completed) / len(completed)
        avg_tokens = sum(r["tokens"] for r in completed) / len(completed)
        avg_test_runs = sum(r["test_runs"] for r in completed) / len(completed)
        avg_turns = sum(r["num_turns"] for r in completed) / len(completed)
        perfect = sum(1 for r in completed if r["valid_races"] == 24)

        print(f"\n--- Aggregated ({len(completed)} completed) ---")
        print(f"Avg duration:   {avg_duration:.0f}s ({avg_duration/60:.1f}m)")
        print(f"Avg tokens:     {avg_tokens:,.0f}")
        print(f"Avg test runs:  {avg_test_runs:.1f}")
        print(f"Avg turns:      {avg_turns:.1f}")
        print(f"Perfect (24/24): {perfect}/{len(completed)}")

        # By combination (approach × methodology)
        print(f"\n--- By Combination (avg of {num_runs} runs) ---")
        print(f"  {'Approach':<25} {'Method':<14} {'AvgBuild':>9} {'AvgRaceTime':>14} {'Success':>8}")
        print(f"  {'-'*70}")
        for approach in APPROACHES:
            for meth in METHODOLOGIES:
                subset = [r for r in completed if r["approach"] == approach and r["methodology"] == meth]
                if subset:
                    avg_d = sum(r["duration_s"] for r in subset) / len(subset)
                    avg_t = sum(r["total_time"] for r in subset if r["total_time"]) / max(1, sum(1 for r in subset if r["total_time"]))
                    success = sum(1 for r in subset if r["valid_races"] == 24)
                    print(f"  {approach:<25} {meth:<14} {avg_d:>7.0f}s {avg_t:>12.1f}s {success}/{len(subset):>5}")

        # By approach
        print("\n--- By Approach ---")
        for approach in APPROACHES:
            subset = [r for r in completed if r["approach"] == approach]
            if subset:
                avg_d = sum(r["duration_s"] for r in subset) / len(subset)
                avg_r = sum(r["valid_races"] for r in subset) / len(subset)
                print(f"  {approach:<25} avg={avg_d:.0f}s  races={avg_r:.1f}/24")

        # By methodology
        print("\n--- By Methodology ---")
        for meth in METHODOLOGIES:
            subset = [r for r in completed if r["methodology"] == meth]
            if subset:
                avg_d = sum(r["duration_s"] for r in subset) / len(subset)
                avg_r = sum(r["valid_races"] for r in subset) / len(subset)
                print(f"  {meth:<14} avg={avg_d:.0f}s  races={avg_r:.1f}/24")

        # Common error patterns
        all_errors = {}
        for r in results:
            for pattern in r.get("error_patterns", {}):
                all_errors[pattern] = all_errors.get(pattern, 0) + 1
        if all_errors:
            print("\n--- Common Error Patterns ---")
            for pattern, count in sorted(all_errors.items(), key=lambda x: -x[1]):
                print(f"  {pattern}: {count}/{len(results)} builds")

    # Save raw results to JSON
    out_file = f"scripts/benchmark_results_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    with open(out_file, "w") as f:
        json.dump(results, f, indent=2, default=str)
    print(f"\nRaw results saved to: {out_file}")
    print("Done.")


if __name__ == "__main__":
    main()
