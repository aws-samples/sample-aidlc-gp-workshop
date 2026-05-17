"""Unit tests for token purchase championship points penalty."""

import json
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lambda"))

from teams.handler import _compute_championship


def _make_team_data(team_id: str, times: list[float], token_purchases: int = 0) -> dict:
    """Build a minimal META-like dict with race_results and token_purchases."""
    results = []
    for i, t in enumerate(times, 1):
        results.append({
            "round": i,
            "name": f"Round {i}",
            "time": t,
            "pit_stops": 2,
            "valid": t > 0,
        })
    d = {"team_id": team_id, "race_results": json.dumps(results)}
    if token_purchases:
        d["token_purchases"] = token_purchases
    return d


class TestTokenPurchasePointsPenalty:
    def test_no_purchases_no_penalty(self):
        """Teams without purchases get full points."""
        teams = [
            _make_team_data("t1", [100.0]),
            _make_team_data("t2", [110.0]),
        ]
        champ = _compute_championship(teams)
        assert champ["t1"]["championship_points"] == 25
        assert champ["t2"]["championship_points"] == 18
        assert champ["t1"].get("token_point_penalty", 0) == 0

    def test_single_purchase_deducts_5_points(self):
        """One token purchase = -5 championship points."""
        teams = [
            _make_team_data("t1", [100.0], token_purchases=1),
            _make_team_data("t2", [110.0]),
        ]
        champ = _compute_championship(teams)
        # t1 won the round (25 pts) but has 1 purchase (-5 pts) = 20
        assert champ["t1"]["championship_points"] == 20
        assert champ["t1"]["token_point_penalty"] == 5
        assert champ["t2"]["championship_points"] == 18

    def test_multiple_purchases_cumulative(self):
        """Multiple purchases stack: 3 purchases = -15 points."""
        teams = [
            _make_team_data("t1", [100.0], token_purchases=3),
        ]
        champ = _compute_championship(teams)
        # 25 - 15 = 10
        assert champ["t1"]["championship_points"] == 10
        assert champ["t1"]["token_point_penalty"] == 15

    def test_penalty_can_make_points_negative(self):
        """If penalty exceeds earned points, total can go negative."""
        teams = [
            _make_team_data("t1", [100.0], token_purchases=10),
        ]
        champ = _compute_championship(teams)
        # 25 - 50 = -25
        assert champ["t1"]["championship_points"] == -25
        assert champ["t1"]["token_point_penalty"] == 50

    def test_penalty_affects_ranking_order(self):
        """A team with more raw points but a penalty can rank below a team with fewer raw points."""
        # t1 wins every round but has 5 purchases (-25 pts)
        # t2 comes 2nd every round, no purchases
        times_t1 = [100.0] * 3
        times_t2 = [110.0] * 3
        teams = [
            _make_team_data("t1", times_t1, token_purchases=5),
            _make_team_data("t2", times_t2),
        ]
        champ = _compute_championship(teams)
        # t1: 25*3 = 75 raw, -25 penalty = 50
        # t2: 18*3 = 54 raw, no penalty
        assert champ["t1"]["championship_points"] == 50
        assert champ["t2"]["championship_points"] == 54
        # t2 now has more points than t1
        assert champ["t2"]["championship_points"] > champ["t1"]["championship_points"]

    def test_penalty_included_in_response(self):
        """token_point_penalty field is always present in the response."""
        teams = [
            _make_team_data("t1", [100.0]),
            _make_team_data("t2", [100.0], token_purchases=2),
        ]
        champ = _compute_championship(teams)
        assert "token_point_penalty" in champ["t1"]
        assert "token_point_penalty" in champ["t2"]
        assert champ["t1"]["token_point_penalty"] == 0
        assert champ["t2"]["token_point_penalty"] == 10


class TestPitStopsAndFuelPassthrough:
    """Verify _compute_championship passes pit_stops and fuel_start through to race_rankings."""

    def test_pit_stops_passed_through_valid(self):
        results = [{"round": 1, "name": "Bahrain GP", "time": 5000.0, "pit_stops": 3, "fuel_start": 105.5, "valid": True}]
        teams = [{"team_id": "t1", "race_results": json.dumps(results)}]
        champ = _compute_championship(teams)
        rr = champ["t1"]["race_rankings"][0]
        assert rr["pit_stops"] == 3

    def test_fuel_start_passed_through_valid(self):
        results = [{"round": 1, "name": "Bahrain GP", "time": 5000.0, "pit_stops": 2, "fuel_start": 109.1, "valid": True}]
        teams = [{"team_id": "t1", "race_results": json.dumps(results)}]
        champ = _compute_championship(teams)
        rr = champ["t1"]["race_rankings"][0]
        assert rr["fuel_start"] == 109.1

    def test_pit_stops_and_fuel_for_dnf(self):
        results = [{"round": 1, "name": "Bahrain GP", "time": 0, "pit_stops": 1, "fuel_start": 80.0, "valid": False}]
        teams = [{"team_id": "t1", "race_results": json.dumps(results)}]
        champ = _compute_championship(teams)
        rr = champ["t1"]["race_rankings"][0]
        assert rr["pit_stops"] == 1
        assert rr["fuel_start"] == 80.0

    def test_missing_fields_default_to_zero(self):
        """Old data without pit_stops/fuel_start should default to 0."""
        results = [{"round": 1, "name": "Bahrain GP", "time": 5000.0, "valid": True}]
        teams = [{"team_id": "t1", "race_results": json.dumps(results)}]
        champ = _compute_championship(teams)
        rr = champ["t1"]["race_rankings"][0]
        assert rr["pit_stops"] == 0
        assert rr["fuel_start"] == 0
