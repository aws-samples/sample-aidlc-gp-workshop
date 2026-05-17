"""Tests for admin portal: game config, admin handler, gate checks.

All mocks use @patch at handler/module level to avoid CI module-cache issues.
"""

import json
import os
import sys
from unittest.mock import patch, MagicMock

import pytest

# Ensure lambda/ is on path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lambda"))


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "test-table")
    monkeypatch.setenv("AWS_REGION", "us-west-2")
    monkeypatch.setenv("PROCESS_FUNCTION_NAME", "test-process-fn")


# ---------------------------------------------------------------------------
# 1. get_game_config — unit tests via shared.db._get_table patch
# ---------------------------------------------------------------------------

class TestGetGameConfig:
    @patch("shared.db._get_table")
    def test_returns_defaults_when_no_item(self, mock_get_table):
        tbl = MagicMock()
        mock_get_table.return_value = tbl
        tbl.get_item.return_value = {}

        from shared.db import get_game_config
        config = get_game_config()

        assert config == {"game_locked": False, "leaderboard_locked": False}
        tbl.get_item.assert_called_once_with(Key={"pk": "GAME", "sk": "CONFIG"})

    @patch("shared.db._get_table")
    def test_returns_existing_config(self, mock_get_table):
        tbl = MagicMock()
        mock_get_table.return_value = tbl
        tbl.get_item.return_value = {
            "Item": {
                "pk": "GAME", "sk": "CONFIG",
                "game_locked": True, "leaderboard_locked": False,
            }
        }

        from shared.db import get_game_config
        config = get_game_config()

        assert config == {"game_locked": True, "leaderboard_locked": False}

    @patch("shared.db._get_table")
    def test_returns_snapshot_when_leaderboard_locked(self, mock_get_table):
        tbl = MagicMock()
        mock_get_table.return_value = tbl
        tbl.get_item.return_value = {
            "Item": {
                "pk": "GAME", "sk": "CONFIG",
                "game_locked": False, "leaderboard_locked": True,
                "leaderboard_locked_at": "2026-04-05T10:00:00Z",
                "standings_snapshot": '[{"team_id":"t1"}]',
            }
        }

        from shared.db import get_game_config
        config = get_game_config()

        assert config["leaderboard_locked"] is True
        assert config["leaderboard_locked_at"] == "2026-04-05T10:00:00Z"
        assert config["standings_snapshot"] == '[{"team_id":"t1"}]'


# ---------------------------------------------------------------------------
# 2. set_game_config — unit tests
# ---------------------------------------------------------------------------

class TestSetGameConfig:
    @patch("shared.db._get_table")
    def test_sets_both_flags(self, mock_get_table):
        tbl = MagicMock()
        mock_get_table.return_value = tbl
        tbl.get_item.return_value = {}

        from shared.db import set_game_config
        result = set_game_config(game_locked=True, leaderboard_locked=True)

        assert result["game_locked"] is True
        assert result["leaderboard_locked"] is True
        tbl.put_item.assert_called_once()

    @patch("shared.db._get_table")
    def test_sets_single_flag(self, mock_get_table):
        tbl = MagicMock()
        mock_get_table.return_value = tbl
        tbl.get_item.return_value = {
            "Item": {
                "pk": "GAME", "sk": "CONFIG",
                "game_locked": False, "leaderboard_locked": False,
            }
        }

        from shared.db import set_game_config
        result = set_game_config(game_locked=True, leaderboard_locked=None)

        assert result["game_locked"] is True
        assert result["leaderboard_locked"] is False

    @patch("shared.db._get_table")
    def test_locking_leaderboard_stores_snapshot(self, mock_get_table):
        """Snapshot must contain championship points computed from race_results.

        META items don't store championship_points directly — they store
        race_results + token_purchases. Championship is computed on the fly.
        The snapshot must capture the computed values, not raw META fields.
        """
        tbl = MagicMock()
        mock_get_table.return_value = tbl
        tbl.get_item.return_value = {
            "Item": {
                "pk": "GAME", "sk": "CONFIG",
                "game_locked": False, "leaderboard_locked": False,
            }
        }
        # Realistic META items: t1 wins round 1, t2 is 2nd, t1 bought 1 token.
        t1_results = json.dumps([
            {"round": 1, "name": "Monaco", "time": 5000.0, "valid": True},
        ])
        t2_results = json.dumps([
            {"round": 1, "name": "Monaco", "time": 5100.0, "valid": True},
        ])
        tbl.scan.return_value = {
            "Items": [
                {
                    "pk": "TEAM#t1", "sk": "META",
                    "team_id": "t1", "team_name": "Team 1",
                    "race_results": t1_results, "token_purchases": 1,
                },
                {
                    "pk": "TEAM#t2", "sk": "META",
                    "team_id": "t2", "team_name": "Team 2",
                    "race_results": t2_results, "token_purchases": 0,
                },
            ]
        }

        from shared.db import set_game_config
        result = set_game_config(leaderboard_locked=True)

        assert result["leaderboard_locked"] is True
        assert "leaderboard_locked_at" in result
        assert "standings_snapshot" in result

        snap = json.loads(result["standings_snapshot"])
        by_id = {s["team_id"]: s for s in snap}
        # t1: won round 1 = 25 pts, 1 token purchase = 5 pt penalty → 20
        assert by_id["t1"]["championship_points"] == 20
        assert by_id["t1"]["token_point_penalty"] == 5
        assert by_id["t1"]["races_completed"] == 1
        assert by_id["t1"]["position_counts"] == [1]
        # t2: 2nd = 18 pts, no penalty
        assert by_id["t2"]["championship_points"] == 18
        assert by_id["t2"]["token_point_penalty"] == 0
        assert by_id["t2"]["races_completed"] == 1
        assert by_id["t2"]["position_counts"] == [0, 1]

        put_call = tbl.put_item.call_args
        item = put_call[1]["Item"]
        assert "leaderboard_locked_at" in item
        assert "standings_snapshot" in item

    @patch("shared.db._get_table")
    def test_unlocking_leaderboard_clears_snapshot(self, mock_get_table):
        tbl = MagicMock()
        mock_get_table.return_value = tbl
        tbl.get_item.return_value = {
            "Item": {
                "pk": "GAME", "sk": "CONFIG",
                "game_locked": False, "leaderboard_locked": True,
                "leaderboard_locked_at": "2026-04-05T10:00:00Z",
                "standings_snapshot": "[]",
            }
        }

        from shared.db import set_game_config
        result = set_game_config(leaderboard_locked=False)

        assert result["leaderboard_locked"] is False
        assert "leaderboard_locked_at" not in result
        assert "standings_snapshot" not in result


# ---------------------------------------------------------------------------
# 3. Admin handler — GET returns config
# ---------------------------------------------------------------------------

class TestAdminHandlerGet:
    @patch("admin_game.handler.get_game_config")
    def test_get_returns_config_without_auth(self, mock_config):
        mock_config.return_value = {"game_locked": True, "leaderboard_locked": False}

        from admin_game.handler import handler
        event = {
            "requestContext": {
                "http": {"method": "GET"},
                "authorizer": {"iam": {"cognitoIdentity": {"amr": ["unauthenticated"]}}},
            },
        }

        result = handler(event, None)
        assert result["statusCode"] == 200
        body = json.loads(result["body"])
        assert body["game_locked"] is True
        assert body["leaderboard_locked"] is False


# ---------------------------------------------------------------------------
# 4. Admin handler — POST updates config
# ---------------------------------------------------------------------------

class TestAdminHandlerPost:
    @patch("admin_game.handler.set_game_config")
    def test_post_updates_config(self, mock_set_config):
        mock_set_config.return_value = {"game_locked": True, "leaderboard_locked": False}

        from admin_game.handler import handler
        event = {
            "requestContext": {
                "http": {"method": "POST"},
                "authorizer": {"iam": {"cognitoIdentity": {
                    "amr": ["authenticated", "cognito-idp.us-west-2.amazonaws.com/us-west-2_abc123"]
                }}},
            },
            "body": json.dumps({"game_locked": True}),
        }

        result = handler(event, None)
        assert result["statusCode"] == 200
        body = json.loads(result["body"])
        assert body["game_locked"] is True


# ---------------------------------------------------------------------------
# 5. Admin handler — rejects unauthenticated callers
# ---------------------------------------------------------------------------

class TestAdminHandlerAuth:
    def test_post_rejects_unauthenticated(self):
        from admin_game.handler import handler
        event = {
            "requestContext": {
                "http": {"method": "POST"},
                "authorizer": {"iam": {"cognitoIdentity": {"amr": ["unauthenticated"]}}},
            },
            "body": json.dumps({"game_locked": True}),
        }

        result = handler(event, None)
        assert result["statusCode"] == 403
        assert json.loads(result["body"])["error"] == "admin_required"

    def test_post_rejects_missing_amr(self):
        from admin_game.handler import handler
        event = {
            "requestContext": {"http": {"method": "POST"}, "authorizer": {}},
            "body": json.dumps({"game_locked": True}),
        }

        result = handler(event, None)
        assert result["statusCode"] == 403


# ---------------------------------------------------------------------------
# 6. Join handler — blocked when game_locked
# ---------------------------------------------------------------------------

class TestJoinGameLock:
    @patch("join.handler.get_team_meta")
    @patch("join.handler.get_game_config")
    def test_join_blocked_when_game_locked(self, mock_config, mock_meta):
        mock_config.return_value = {"game_locked": True, "leaderboard_locked": False}

        from join.handler import handler
        event = {
            "requestContext": {"connectionId": "conn123"},
            "body": json.dumps({"team_id": "test", "nickname": "player1"}),
        }

        result = handler(event, None)
        assert result["statusCode"] == 403
        assert json.loads(result["body"])["error"] == "game_locked"
        mock_meta.assert_not_called()

    @patch("join.handler.boto3")
    @patch("join.handler._cw")
    @patch("join.handler.get_lock")
    @patch("join.handler.acquire_lock")
    @patch("join.handler.get_team_members")
    @patch("join.handler.add_member")
    @patch("join.handler.get_team_meta")
    @patch("join.handler.get_game_config")
    def test_join_allowed_when_game_unlocked(self, mock_config, mock_meta, mock_add,
                                              mock_members, mock_acquire, mock_lock,
                                              mock_cw, mock_boto):
        mock_config.return_value = {"game_locked": False, "leaderboard_locked": False}
        mock_meta.return_value = {"team_id": "test", "team_name": "Test Team", "phase": "formation_lap"}
        mock_members.return_value = [{"sk": "MEMBER#player1", "connection_id": "conn123"}]
        mock_lock.return_value = None
        mock_acquire.return_value = True
        mock_boto.client.return_value = MagicMock()

        from join.handler import handler
        event = {
            "requestContext": {
                "connectionId": "conn123",
                "domainName": "test.execute-api.us-west-2.amazonaws.com",
                "stage": "prod",
            },
            "body": json.dumps({"team_id": "test", "nickname": "player1"}),
        }

        result = handler(event, None)
        assert result["statusCode"] == 200


# ---------------------------------------------------------------------------
# 7. Generate handler — builds always allowed
# ---------------------------------------------------------------------------

class TestGenerateBuildAlwaysAllowed:
    @patch("generate.handler.presign_stream_url")
    @patch("generate.handler.put_generation")
    @patch("generate.handler.get_generation_count")
    @patch("generate.handler.get_team_meta")
    def test_generate_allowed_even_when_leaderboard_locked(self, mock_meta,
                                                             mock_count, mock_put_gen,
                                                             mock_presign):
        mock_meta.return_value = {
            "team_id": "test", "prd_locked": True,
            "token_budget": 50000, "spec_decisions": "[]", "prd_content": "",
        }
        mock_count.return_value = 0
        mock_put_gen.return_value = "GEN#2026-01-01T00:00:00.000000#abc123"
        mock_presign.return_value = "https://stream.example.com"

        with patch("shared.db._get_table") as mock_get_table:
            mock_tbl = MagicMock()
            mock_get_table.return_value = mock_tbl
            mock_tbl.query.return_value = {"Items": []}

            from generate.handler import handler
            event = {"pathParameters": {"team_id": "test"}, "body": None}

            result = handler(event, None)
            assert result["statusCode"] == 200


# ---------------------------------------------------------------------------
# 8. Alltime handler — filters by lock timestamp
# ---------------------------------------------------------------------------

class TestAlltimeLeaderboardLockFilter:
    @patch("alltime.handler.get_game_config")
    @patch("alltime.handler._get_table")
    def test_alltime_filters_when_locked(self, mock_get_table, mock_config):
        mock_config.return_value = {
            "game_locked": False, "leaderboard_locked": True,
            "leaderboard_locked_at": "2026-04-05T10:00:00Z",
        }
        tbl = MagicMock()
        mock_get_table.return_value = tbl
        tbl.query.return_value = {
            "Items": [
                {"sk": "RUN#1", "team_id": "t1", "team_name": "Team 1",
                 "total_time_s": 1000, "dnf_count": 0, "approach": "TDD",
                 "completed_at": "2026-04-05T09:00:00Z"},
                {"sk": "RUN#2", "team_id": "t2", "team_name": "Team 2",
                 "total_time_s": 900, "dnf_count": 0, "approach": "Heuristic",
                 "completed_at": "2026-04-05T11:00:00Z"},
            ]
        }

        from alltime.handler import handler
        result = handler({}, None)
        assert result["statusCode"] == 200
        body = json.loads(result["body"])
        assert len(body) == 1
        assert body[0]["team_id"] == "t1"

    @patch("alltime.handler.get_game_config")
    @patch("alltime.handler._get_table")
    def test_alltime_shows_all_when_unlocked(self, mock_get_table, mock_config):
        mock_config.return_value = {"game_locked": False, "leaderboard_locked": False}
        tbl = MagicMock()
        mock_get_table.return_value = tbl
        tbl.query.return_value = {
            "Items": [
                {"sk": "RUN#1", "team_id": "t1", "team_name": "Team 1",
                 "total_time_s": 1000, "dnf_count": 0, "approach": "TDD",
                 "completed_at": "2026-04-05T09:00:00Z"},
                {"sk": "RUN#2", "team_id": "t2", "team_name": "Team 2",
                 "total_time_s": 900, "dnf_count": 0, "approach": "Heuristic",
                 "completed_at": "2026-04-05T11:00:00Z"},
            ]
        }

        from alltime.handler import handler
        result = handler({}, None)
        body = json.loads(result["body"])
        assert len(body) == 2


# ---------------------------------------------------------------------------
# 9. Reset game — clears game config
# ---------------------------------------------------------------------------

class TestResetGameClearsConfig:
    @patch("reset_game.handler._delete_alltime_records")
    @patch("reset_game.handler.reset_team")
    @patch("reset_game.handler.list_teams")
    @patch("reset_game.handler.set_game_config")
    def test_reset_clears_config(self, mock_set_config, mock_list, mock_reset, mock_alltime):
        mock_list.return_value = [{"team_id": "team1", "sk": "META"}]
        mock_reset.return_value = None
        mock_alltime.return_value = 0

        from reset_game.handler import handler
        result = handler({}, None)
        assert result["statusCode"] == 200
        mock_set_config.assert_called_once_with(game_locked=False, leaderboard_locked=False)


# ---------------------------------------------------------------------------
# 10. Poll handler — exposes game_locked to all clients
# ---------------------------------------------------------------------------

class TestPollExposesGameLocked:
    """Players already in-game need to see a pause overlay when the admin locks.

    The overlay relies on the existing 1-second poll carrying the game_locked flag
    from GAME#CONFIG. Keep these assertions narrow: field presence + value mirrors
    get_game_config + fail-open on exception.
    """

    def _base_event(self, team_id: str = "test-team") -> dict:
        return {
            "pathParameters": {"team_id": team_id},
            "queryStringParameters": {},
            "requestContext": {"http": {"method": "GET"}},
        }

    @patch("poll.handler.get_generations")
    @patch("poll.handler.get_queue")
    @patch("poll.handler.get_lock")
    @patch("poll.handler.get_messages_since")
    @patch("poll.handler.get_message_count")
    @patch("poll.handler.get_team_members")
    @patch("poll.handler.get_team_meta_consistent")
    @patch("poll.handler.get_game_config")
    def test_poll_includes_game_locked_true(self, mock_config, mock_meta,
                                             mock_members, mock_msg_count,
                                             mock_since, mock_lock, mock_queue,
                                             mock_gens):
        mock_config.return_value = {"game_locked": True, "leaderboard_locked": False}
        mock_meta.return_value = {
            "team_id": "test-team", "team_name": "Test",
            "phase": "formation_lap", "welcome_triggered": True,
        }
        mock_members.return_value = []
        mock_msg_count.return_value = 1
        mock_since.return_value = []
        mock_lock.return_value = None
        mock_queue.return_value = []
        mock_gens.return_value = []

        from poll.handler import handler
        result = handler(self._base_event(), None)
        assert result["statusCode"] == 200
        body = json.loads(result["body"])
        assert body["game_locked"] is True

    @patch("poll.handler.get_generations")
    @patch("poll.handler.get_queue")
    @patch("poll.handler.get_lock")
    @patch("poll.handler.get_messages_since")
    @patch("poll.handler.get_message_count")
    @patch("poll.handler.get_team_members")
    @patch("poll.handler.get_team_meta_consistent")
    @patch("poll.handler.get_game_config")
    def test_poll_includes_game_locked_false(self, mock_config, mock_meta,
                                              mock_members, mock_msg_count,
                                              mock_since, mock_lock, mock_queue,
                                              mock_gens):
        mock_config.return_value = {"game_locked": False, "leaderboard_locked": False}
        mock_meta.return_value = {
            "team_id": "test-team", "team_name": "Test",
            "phase": "formation_lap", "welcome_triggered": True,
        }
        mock_members.return_value = []
        mock_msg_count.return_value = 1
        mock_since.return_value = []
        mock_lock.return_value = None
        mock_queue.return_value = []
        mock_gens.return_value = []

        from poll.handler import handler
        result = handler(self._base_event(), None)
        assert result["statusCode"] == 200
        body = json.loads(result["body"])
        assert body["game_locked"] is False

    @patch("poll.handler.get_generations")
    @patch("poll.handler.get_queue")
    @patch("poll.handler.get_lock")
    @patch("poll.handler.get_messages_since")
    @patch("poll.handler.get_message_count")
    @patch("poll.handler.get_team_members")
    @patch("poll.handler.get_team_meta_consistent")
    @patch("poll.handler.get_game_config")
    def test_poll_fails_open_when_config_raises(self, mock_config, mock_meta,
                                                 mock_members, mock_msg_count,
                                                 mock_since, mock_lock, mock_queue,
                                                 mock_gens):
        # A transient DDB blip must NOT kick everyone to a pause screen.
        mock_config.side_effect = RuntimeError("ddb unavailable")
        mock_meta.return_value = {
            "team_id": "test-team", "team_name": "Test",
            "phase": "formation_lap", "welcome_triggered": True,
        }
        mock_members.return_value = []
        mock_msg_count.return_value = 1
        mock_since.return_value = []
        mock_lock.return_value = None
        mock_queue.return_value = []
        mock_gens.return_value = []

        from poll.handler import handler
        result = handler(self._base_event(), None)
        assert result["statusCode"] == 200
        body = json.loads(result["body"])
        assert body["game_locked"] is False
