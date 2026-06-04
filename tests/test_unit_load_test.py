"""Unit tests for scripts/load_test.py pure logic (no AWS).

Covers the build-distribution algorithm, launch schedule, stats/percentiles,
and pass/fail verdict. The AWS-touching functions (discover_teams,
run_single_build, run_load_test) are operator-validated against a live stack,
like the @pytest.mark.perf tests.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from load_test import (  # noqa: E402
    assign_builds,
    compute_launch_schedule,
    compute_stats,
    check_pass_fail,
    percentile,
    RAMP_WINDOW_S,
)


def _teams(n: int) -> list[dict]:
    return [{"id": f"team-{i}", "name": f"Team {i}"} for i in range(n)]


# ================================================================
# assign_builds
# ================================================================

class TestAssignBuilds:
    def test_single_build_single_team(self):
        result = assign_builds(_teams(1), 1)
        assert len(result) == 1
        assert result[0]["team_id"] == "team-0"
        assert result[0]["slot"] == 0

    def test_n_equals_team_count_one_per_team(self):
        result = assign_builds(_teams(5), 5)
        assert len(result) == 5
        team_ids = [a["team_id"] for a in result]
        assert sorted(team_ids) == sorted(t["id"] for t in _teams(5))
        # every team exactly once
        assert len(set(team_ids)) == 5

    def test_n_less_than_teams_spreads_one_each(self):
        result = assign_builds(_teams(5), 3)
        assert len(result) == 3
        team_ids = [a["team_id"] for a in result]
        assert len(set(team_ids)) == 3  # no team doubled when N < team_count

    def test_n_exceeds_teams_doubles_up(self):
        result = assign_builds(_teams(3), 5)
        assert len(result) == 5
        counts = {}
        for a in result:
            counts[a["team_id"]] = counts.get(a["team_id"], 0) + 1
        assert max(counts.values()) == 2
        assert sum(counts.values()) == 5

    def test_spread_one_per_team_before_doubling(self):
        # 3 teams, 4 builds: first 3 must be distinct teams, only the 4th doubles
        result = assign_builds(_teams(3), 4)
        first_three = [a["team_id"] for a in result[:3]]
        assert len(set(first_three)) == 3

    def test_full_capacity_two_per_team(self):
        result = assign_builds(_teams(3), 6)
        assert len(result) == 6
        counts = {}
        for a in result:
            counts[a["team_id"]] = counts.get(a["team_id"], 0) + 1
        assert all(c == 2 for c in counts.values())

    def test_cap_exceeded_raises(self):
        with pytest.raises(ValueError):
            assign_builds(_teams(3), 7)  # > 2 * 3

    def test_custom_max_per_team_cap(self):
        with pytest.raises(ValueError):
            assign_builds(_teams(3), 4, max_per_team=1)  # > 1 * 3
        # exactly at cap is fine
        result = assign_builds(_teams(3), 3, max_per_team=1)
        assert len(result) == 3

    def test_assignment_keys_and_unique_slots(self):
        result = assign_builds(_teams(4), 6)
        slots = [a["slot"] for a in result]
        assert slots == list(range(6))
        for a in result:
            assert set(a.keys()) >= {"team_id", "team_name", "slot"}

    def test_no_teams_raises(self):
        with pytest.raises(ValueError):
            assign_builds([], 1)


# ================================================================
# compute_launch_schedule
# ================================================================

class TestComputeLaunchSchedule:
    def test_returns_n_offsets(self):
        assert len(compute_launch_schedule(7)) == 7

    def test_first_offset_is_zero(self):
        assert compute_launch_schedule(5)[0] == 0

    def test_stagger_is_window_over_n(self):
        sched = compute_launch_schedule(6)
        stagger = RAMP_WINDOW_S / 6
        assert sched[1] - sched[0] == pytest.approx(stagger)
        assert sched[2] - sched[1] == pytest.approx(stagger)

    def test_n_equals_one_single_zero_offset(self):
        assert compute_launch_schedule(1) == [0]

    def test_last_offset_within_window(self):
        sched = compute_launch_schedule(10)
        assert sched[-1] < RAMP_WINDOW_S


# ================================================================
# percentile
# ================================================================

class TestPercentile:
    def test_p50_odd(self):
        assert percentile([1, 2, 3], 50) == 2

    def test_p0_and_p100(self):
        data = [10, 20, 30, 40]
        assert percentile(data, 0) == 10
        assert percentile(data, 100) == 40

    def test_interpolation(self):
        # p50 of [1,2,3,4] -> index 1.5 -> 2.5
        assert percentile([1, 2, 3, 4], 50) == pytest.approx(2.5)

    def test_single_value(self):
        assert percentile([42], 95) == 42


# ================================================================
# compute_stats
# ================================================================

class TestComputeStats:
    def test_all_complete(self):
        results = [
            {"status": "complete", "duration_s": 100},
            {"status": "complete", "duration_s": 200},
            {"status": "completed", "duration_s": 300},
        ]
        stats = compute_stats(results)
        assert stats["total"] == 3
        assert stats["completed"] == 3
        assert stats["failed"] == 0
        assert stats["timed_out"] == 0
        assert stats["success_rate_pct"] == pytest.approx(100.0)
        assert stats["max_s"] == 300

    def test_mixed_statuses(self):
        results = [
            {"status": "complete", "duration_s": 100},
            {"status": "failed", "duration_s": 50},
            {"status": "error", "duration_s": 0},
            {"status": "timeout", "duration_s": 600},
        ]
        stats = compute_stats(results)
        assert stats["total"] == 4
        assert stats["completed"] == 1
        assert stats["failed"] == 2  # failed + error
        assert stats["timed_out"] == 1
        assert stats["success_rate_pct"] == pytest.approx(25.0)

    def test_latency_uses_completed_only(self):
        # failed/timeout durations must not pollute latency percentiles
        results = [
            {"status": "complete", "duration_s": 100},
            {"status": "complete", "duration_s": 200},
            {"status": "timeout", "duration_s": 9999},
        ]
        stats = compute_stats(results)
        assert stats["max_s"] == 200
        assert stats["p50_s"] == pytest.approx(150.0)

    def test_empty_results(self):
        stats = compute_stats([])
        assert stats["total"] == 0
        assert stats["success_rate_pct"] == 0
        assert stats["p50_s"] == 0
        assert stats["max_s"] == 0

    def test_no_completed_zero_latency(self):
        stats = compute_stats([{"status": "failed", "duration_s": 10}])
        assert stats["completed"] == 0
        assert stats["p50_s"] == 0
        assert stats["max_s"] == 0


# ================================================================
# check_pass_fail
# ================================================================

class TestCheckPassFail:
    def test_all_complete_100_threshold_passes(self):
        stats = {"total": 3, "completed": 3, "failed": 0, "timed_out": 0,
                 "success_rate_pct": 100.0}
        passed, reason = check_pass_fail(stats, 100.0)
        assert passed is True

    def test_below_threshold_fails(self):
        stats = {"total": 4, "completed": 3, "failed": 1, "timed_out": 0,
                 "success_rate_pct": 75.0}
        passed, reason = check_pass_fail(stats, 100.0)
        assert passed is False
        assert "75" in reason and "100" in reason

    def test_custom_threshold_passes(self):
        stats = {"total": 4, "completed": 3, "failed": 1, "timed_out": 0,
                 "success_rate_pct": 75.0}
        passed, _ = check_pass_fail(stats, 70.0)
        assert passed is True

    def test_timeout_fails_even_at_threshold(self):
        # a timed-out build means it did not complete within the window
        stats = {"total": 2, "completed": 1, "failed": 0, "timed_out": 1,
                 "success_rate_pct": 50.0}
        passed, reason = check_pass_fail(stats, 50.0)
        assert passed is False

    def test_zero_total_fails(self):
        stats = {"total": 0, "completed": 0, "failed": 0, "timed_out": 0,
                 "success_rate_pct": 0}
        passed, _ = check_pass_fail(stats, 100.0)
        assert passed is False
