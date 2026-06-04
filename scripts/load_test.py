#!/usr/bin/env python3
"""Load-test parallel builds to validate concurrent capacity.

Launches N builds spread evenly across a 60-second window, simulating the most
extreme realistic condition where all teams kick off their build around the same
time. Builds are distributed across the existing seeded teams, at most 2 per team
(mirrors real app behaviour). Reports per-build status, success rate, and latency
(p50/p95/max build duration), then emits a PASS/FAIL verdict.

This script only touches normal build state (the same DynamoDB fields the app
writes during a build) and never auto-resets. After a run, restore a clean slate
with ./scripts/reset_game.sh — a single reset fully restores the game.

Usage:
    python scripts/load_test.py <N> [--timeout 600] [--success-threshold 100]
                                     [--max-per-team 2] [--profile NAME]

Exit code: 0 on PASS, 1 on FAIL.
"""

import argparse
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

# Reuse the proven build-trigger helpers and PRD constants from the benchmark
# tool — direct import, no refactor (both live in scripts/).
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from benchmark_builds import (  # noqa: E402
    APPROACHES,
    METHODOLOGIES,
    get_table,
    poll_build,
    reset_team_for_build,
    setup_prd,
    trigger_build,
)

from boto3.dynamodb.conditions import Attr  # noqa: E402

RAMP_WINDOW_S = 60  # spread all launches evenly across this window
DEFAULT_TIMEOUT = 600  # seconds per build
DEFAULT_SUCCESS_THRESHOLD = 100.0  # percent
DEFAULT_MAX_PER_TEAM = 2
PROGRESS_INTERVAL_S = 30

_COMPLETED_STATUSES = ("complete", "completed")
_FAILED_STATUSES = ("failed", "error")


# ================================================================
# Pure logic (unit-tested without AWS)
# ================================================================

def assign_builds(teams: list[dict], n: int, max_per_team: int = DEFAULT_MAX_PER_TEAM) -> list[dict]:
    """Distribute n builds across teams, at most max_per_team per team.

    Fills one build per team before assigning a second slot, so that when
    N <= team_count no team is doubled up. Two concurrent builds on the same
    team share one AgentCore session (via the META build_session_id), so
    spreading first minimises container contention.

    Raises ValueError if there are no teams, or if n exceeds the capacity
    (max_per_team * len(teams)).
    """
    if not teams:
        raise ValueError("No teams found — seed teams before running the load test.")
    capacity = max_per_team * len(teams)
    if n > capacity:
        raise ValueError(
            f"N={n} exceeds capacity ({max_per_team} builds × {len(teams)} teams "
            f"= {capacity}). Reduce N, raise --max-per-team, or seed more teams."
        )

    assignments: list[dict] = []
    counts: dict[str, int] = {t["id"]: 0 for t in teams}
    while len(assignments) < n:
        for team in teams:
            if len(assignments) >= n:
                break
            if counts[team["id"]] < max_per_team:
                assignments.append({
                    "team_id": team["id"],
                    "team_name": team.get("name", team["id"]),
                    "slot": len(assignments),
                })
                counts[team["id"]] += 1
    return assignments


def compute_launch_schedule(n: int) -> list[float]:
    """Return per-build launch offsets (seconds from t0), spread over the ramp."""
    if n <= 1:
        return [0.0] * max(n, 0)
    stagger = RAMP_WINDOW_S / n
    return [i * stagger for i in range(n)]


def percentile(data: list[float], p: float) -> float:
    """Linear-interpolation percentile, no external deps. p in [0, 100]."""
    if not data:
        return 0.0
    ordered = sorted(data)
    if len(ordered) == 1:
        return float(ordered[0])
    k = (len(ordered) - 1) * (p / 100.0)
    lo = int(k)
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (k - lo) * (ordered[hi] - ordered[lo])


def compute_stats(results: list[dict]) -> dict:
    """Aggregate build results into counts, success rate, and latency stats.

    Latency percentiles are computed over completed builds only — failed and
    timed-out durations are not meaningful build times.
    """
    total = len(results)
    completed = [r for r in results if r.get("status") in _COMPLETED_STATUSES]
    failed = [r for r in results if r.get("status") in _FAILED_STATUSES]
    timed_out = [r for r in results if r.get("status") == "timeout"]

    durations = [float(r.get("duration_s", 0) or 0) for r in completed]
    success_rate = (100.0 * len(completed) / total) if total else 0.0

    return {
        "total": total,
        "completed": len(completed),
        "failed": len(failed),
        "timed_out": len(timed_out),
        "success_rate_pct": success_rate,
        "p50_s": percentile(durations, 50),
        "p95_s": percentile(durations, 95),
        "max_s": max(durations) if durations else 0,
    }


def check_pass_fail(stats: dict, success_threshold_pct: float) -> tuple[bool, str]:
    """Verdict: PASS only if every build completed within timeout AND the
    success rate meets the threshold."""
    if stats["total"] == 0:
        return False, "No builds were run."
    if stats["timed_out"] > 0:
        return False, (
            f"{stats['timed_out']}/{stats['total']} build(s) timed out — "
            "instance could not complete all builds within the timeout."
        )
    if stats["success_rate_pct"] < success_threshold_pct:
        return False, (
            f"Success rate {stats['success_rate_pct']:.1f}% is below the "
            f"required threshold of {success_threshold_pct:.1f}% "
            f"({stats['failed']}/{stats['total']} failed)."
        )
    return True, (
        f"All {stats['completed']}/{stats['total']} builds completed; "
        f"success rate {stats['success_rate_pct']:.1f}% >= {success_threshold_pct:.1f}%."
    )


# ================================================================
# AWS-touching (operator-validated against a live stack)
# ================================================================

def discover_teams(table) -> list[dict]:
    """Scan GPGameTable for all seeded team META items (paginated)."""
    teams: list[dict] = []
    kwargs = {
        "FilterExpression": Attr("sk").eq("META"),
        "ProjectionExpression": "pk, team_id, team_name",
    }
    while True:
        resp = table.scan(**kwargs)
        for item in resp.get("Items", []):
            team_id = item.get("team_id") or item.get("pk", "").replace("TEAM#", "")
            if not team_id:
                continue
            teams.append({"id": team_id, "name": item.get("team_name", team_id)})
        if "LastEvaluatedKey" not in resp:
            break
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
    teams.sort(key=lambda t: t["id"])
    return teams


def run_single_build(table, assignment: dict, approach: str, methodology: str,
                     timeout: int, offset: float) -> dict:
    """Run one build's full lifecycle after waiting out its ramp offset.

    reset → setup_prd → trigger_build → poll_build. All exceptions are caught
    and returned as an error result so one failure never kills the pool.
    """
    slot = assignment["slot"]
    team_id = assignment["team_id"]
    team_name = assignment["team_name"]
    label = f"slot {slot:02d}/{team_id}"

    if offset > 0:
        time.sleep(offset)

    try:
        print(f"  [{label}] launching ({approach} + {methodology})")
        reset_team_for_build(table, team_id)
        setup_prd(table, team_id, team_name, approach, methodology)
        gen_sk = trigger_build(table, team_id, approach, methodology)
        result = poll_build(table, team_id, gen_sk, timeout=timeout)
        result["gen_sk"] = gen_sk
    except Exception as exc:  # noqa: BLE001 - surface any failure as a result
        result = {"status": "error", "duration_s": 0, "error": str(exc)[:300]}

    result.update({
        "slot": slot,
        "team_id": team_id,
        "team_name": team_name,
        "approach": approach,
        "methodology": methodology,
    })
    return result


def run_load_test(n: int, timeout: int, success_threshold_pct: float,
                  max_per_team: int, table) -> tuple[list[dict], dict, bool, str]:
    """Discover teams, assign and launch N staggered builds, poll to completion."""
    teams = discover_teams(table)
    assignments = assign_builds(teams, n, max_per_team)
    schedule = compute_launch_schedule(n)

    doubled = sorted({a["team_id"] for a in assignments
                      if sum(1 for x in assignments if x["team_id"] == a["team_id"]) > 1})
    if doubled:
        print(f"WARNING: {len(doubled)} team(s) get 2 concurrent builds and will "
              f"share one AgentCore session: {', '.join(doubled)}")
        print()

    results: list[dict] = []
    results_lock = threading.Lock()
    done = threading.Event()

    def _monitor():
        start = time.monotonic()
        while not done.wait(PROGRESS_INTERVAL_S):
            with results_lock:
                finished = len(results)
            elapsed = int(time.monotonic() - start)
            print(f"  ... progress: {finished}/{n} finished ({elapsed}s elapsed)")

    monitor = threading.Thread(target=_monitor, daemon=True)
    monitor.start()

    with ThreadPoolExecutor(max_workers=n) as executor:
        futures = []
        for i, assignment in enumerate(assignments):
            approach = APPROACHES[i % len(APPROACHES)]
            methodology = METHODOLOGIES[i % len(METHODOLOGIES)]
            futures.append(executor.submit(
                run_single_build, table, assignment, approach, methodology,
                timeout, schedule[i],
            ))
        for future in as_completed(futures):
            result = future.result()
            with results_lock:
                results.append(result)
            print(f"  [slot {result['slot']:02d}/{result['team_id']}] "
                  f"status={result['status']} duration={result.get('duration_s', 0)}s "
                  f"tokens={result.get('tokens', 0):,}")

    done.set()

    results.sort(key=lambda r: r["slot"])
    stats = compute_stats(results)
    passed, reason = check_pass_fail(stats, success_threshold_pct)
    return results, stats, passed, reason


# ================================================================
# Reporting + CLI
# ================================================================

def print_report(results: list[dict], stats: dict, passed: bool, reason: str, *,
                 n: int, team_count: int, timeout: int, threshold: float) -> None:
    stagger = RAMP_WINDOW_S / n if n else 0
    print("\n" + "=" * 78)
    print("GP Grand Prix — Load Test Report")
    print("=" * 78)
    print(f"Target builds: {n}   Teams: {team_count}   Stagger: {stagger:.1f}s   "
          f"Timeout: {timeout}s   Threshold: {threshold:.0f}%")

    print("\n--- Per-Build Results ---")
    print(f"{'Slot':<5} {'Team':<22} {'Status':<10} {'Duration':>9} {'Tokens':>10}")
    print("-" * 60)
    for r in results:
        dur = f"{r.get('duration_s', 0)}s"
        tok = f"{r.get('tokens', 0):,}"
        print(f"{r['slot']:<5} {r['team_id']:<22} {r['status']:<10} {dur:>9} {tok:>10}")
        if r.get("error"):
            print(f"      error: {r['error'][:120]}")

    print("\n--- Aggregate ---")
    print(f"Total:        {stats['total']}")
    print(f"Completed:    {stats['completed']}")
    print(f"Failed:       {stats['failed']}")
    print(f"Timed out:    {stats['timed_out']}")
    print(f"Success rate: {stats['success_rate_pct']:.1f}%")
    print(f"Build time:   p50={stats['p50_s']:.0f}s  p95={stats['p95_s']:.0f}s  "
          f"max={stats['max_s']:.0f}s")

    print("\n--- Verdict ---")
    print(f"{'PASS' if passed else 'FAIL'}: {reason}")

    print("\nNOTE: game state has been modified by this run. Restore a clean "
          "slate with:\n  ./scripts/reset_game.sh")
    print("=" * 78)


def main():
    parser = argparse.ArgumentParser(
        description="Load-test N parallel builds across the seeded teams.")
    parser.add_argument("n", type=int, help="Number of parallel builds to launch")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT,
                        help=f"Per-build timeout in seconds (default: {DEFAULT_TIMEOUT})")
    parser.add_argument("--success-threshold", type=float, default=DEFAULT_SUCCESS_THRESHOLD,
                        help="Required success rate percentage (default: 100)")
    parser.add_argument("--max-per-team", type=int, default=DEFAULT_MAX_PER_TEAM,
                        help=f"Max concurrent builds per team (default: {DEFAULT_MAX_PER_TEAM})")
    parser.add_argument("--profile", default=None,
                        help="AWS CLI profile (default: AWS_PROFILE env var, or default chain)")
    args = parser.parse_args()

    if args.n < 1:
        sys.exit("ERROR: N must be >= 1")

    if args.profile:
        os.environ["AWS_PROFILE"] = args.profile
        os.environ.pop("AWS_DEFAULT_PROFILE", None)

    table = get_table()

    # Pre-flight: validate capacity before mutating any state.
    teams = discover_teams(table)
    try:
        assign_builds(teams, args.n, args.max_per_team)
    except ValueError as exc:
        sys.exit(f"ERROR: {exc}")

    stagger = RAMP_WINDOW_S / args.n
    print("=" * 78)
    print("GP Grand Prix — Load Test")
    print("=" * 78)
    print(f"N={args.n} builds | {len(teams)} teams | stagger={stagger:.1f}s | "
          f"timeout={args.timeout}s | threshold={args.success_threshold:.0f}%")
    print(f"Launching all builds over the next ~{RAMP_WINDOW_S}s, then polling to "
          f"completion (builds take minutes).\n")

    results, stats, passed, reason = run_load_test(
        n=args.n,
        timeout=args.timeout,
        success_threshold_pct=args.success_threshold,
        max_per_team=args.max_per_team,
        table=table,
    )
    print_report(results, stats, passed, reason,
                 n=args.n, team_count=len(teams), timeout=args.timeout,
                 threshold=args.success_threshold)

    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
