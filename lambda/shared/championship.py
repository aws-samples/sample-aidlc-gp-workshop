"""Championship scoring — computes points from per-team race_results + token_purchases.

META items in DynamoDB store the raw race_results JSON string and token_purchases count,
NOT precomputed championship fields. Any caller that wants championship data must run this
computation (teams/handler.py for GET /teams, shared/db.py for standings snapshots).
"""

import json


CHAMPIONSHIP_POINTS = {1: 25, 2: 18, 3: 15, 4: 12, 5: 10, 6: 8, 7: 6, 8: 4, 9: 2, 10: 1}
TOKEN_PURCHASE_POINT_PENALTY = 5


def compute_championship(teams_data: list[dict]) -> dict[str, dict]:
    """Compute championship points by comparing per-round times across all teams.

    Returns dict of team_id -> {
        "championship_points": N (after token purchase penalty),
        "token_point_penalty": N,
        "races_completed": N,
        "race_rankings": [{"round": 1, "name": "...", "position": 2, "points": 18, "time": 5234.5}, ...],
        "position_counts": [wins, 2nds, 3rds, ...],
    }.
    """
    # Collect per-team race results and token purchases
    team_results: dict[str, list[dict]] = {}
    team_purchases: dict[str, int] = {}
    for t in teams_data:
        team_id = t.get("team_id", "")
        raw = t.get("race_results", "")
        if not raw:
            continue
        try:
            results = json.loads(raw)
            team_results[team_id] = results
            team_purchases[team_id] = int(t.get("token_purchases", 0))
        except (json.JSONDecodeError, TypeError):
            continue

    # For each round, rank teams by time and award points
    points: dict[str, int] = {}
    races_completed: dict[str, int] = {}
    race_rankings: dict[str, list[dict]] = {}
    position_counts: dict[str, list[int]] = {}
    for team_id in team_results:
        points[team_id] = 0
        races_completed[team_id] = 0
        race_rankings[team_id] = []
        position_counts[team_id] = []

    all_rounds: set[int] = set()
    for results in team_results.values():
        for r in results:
            all_rounds.add(r.get("round", 0))

    round_names: dict[int, str] = {}
    for results in team_results.values():
        for r in results:
            rn = r.get("round", 0)
            if rn and rn not in round_names:
                round_names[rn] = r.get("name", f"Round {rn}")

    for round_num in sorted(all_rounds):
        entries: list[tuple[str, float, dict]] = []
        invalid_entries: list[tuple[str, dict]] = []
        for team_id, results in team_results.items():
            for r in results:
                if r.get("round") == round_num:
                    if r.get("valid", False) and isinstance(r.get("time"), (int, float)):
                        entries.append((team_id, float(r["time"]), r))
                        races_completed[team_id] = races_completed.get(team_id, 0) + 1
                    else:
                        invalid_entries.append((team_id, r))
                        races_completed[team_id] = races_completed.get(team_id, 0) + 1
                    break

        entries.sort(key=lambda x: x[1])
        num_entries = len(entries)
        for pos, (team_id, time_val, raw) in enumerate(entries, 1):
            pts = CHAMPIONSHIP_POINTS.get(pos, 0)
            points[team_id] = points.get(team_id, 0) + pts
            counts = position_counts[team_id]
            idx = pos - 1
            while len(counts) <= idx:
                counts.append(0)
            counts[idx] += 1
            race_rankings[team_id].append({
                "round": round_num,
                "name": round_names.get(round_num, f"Round {round_num}"),
                "position": pos,
                "of": num_entries,
                "points": pts,
                "time": round(time_val, 1),
                "pit_stops": raw.get("pit_stops", 0),
                "fuel_start": raw.get("fuel_start", 0),
            })
        for team_id, raw in invalid_entries:
            race_rankings[team_id].append({
                "round": round_num,
                "name": round_names.get(round_num, f"Round {round_num}"),
                "position": 0,
                "of": num_entries,
                "points": 0,
                "time": 0,
                "pit_stops": raw.get("pit_stops", 0),
                "fuel_start": raw.get("fuel_start", 0),
            })

    result = {}
    for tid in team_results:
        penalty = team_purchases.get(tid, 0) * TOKEN_PURCHASE_POINT_PENALTY
        result[tid] = {
            "championship_points": points.get(tid, 0) - penalty,
            "token_point_penalty": penalty,
            "races_completed": races_completed.get(tid, 0),
            "race_rankings": race_rankings.get(tid, []),
            "position_counts": position_counts.get(tid, []),
        }
    return result
