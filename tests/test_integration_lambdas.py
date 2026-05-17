"""Integration tests for Lambda handlers.

These test handler functions directly with mock events, hitting real DynamoDB.
Requires AWS credentials and the GPGameTable to exist.
Skip with: pytest -m "not integration"
"""

import json
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lambda"))

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def _set_table_name():
    """Ensure integration tests use the real DynamoDB table."""
    import shared.db as db_mod
    old = os.environ.get("TABLE_NAME")
    if not old:
        os.environ["TABLE_NAME"] = "GPGameTable"
    db_mod._table = None
    db_mod._table_name = None
    yield
    if old is None:
        os.environ.pop("TABLE_NAME", None)
    else:
        os.environ["TABLE_NAME"] = old
    db_mod._table = None
    db_mod._table_name = None


def _make_ws_event(route_key: str, connection_id: str, body: dict) -> dict:
    return {
        "requestContext": {
            "routeKey": route_key,
            "connectionId": connection_id,
            "domainName": "test.execute-api.us-west-2.amazonaws.com",
            "stage": "prod",
        },
        "body": json.dumps(body),
    }


@pytest.fixture
def unique_team_id():
    """Use an existing team for integration tests."""
    return "hallucination"


@pytest.fixture
def unique_nickname():
    return f"test-{uuid.uuid4().hex[:6]}"


@pytest.fixture
def connection_id():
    return f"test-conn-{uuid.uuid4().hex[:8]}"


class TestConnectHandler:
    def test_returns_200(self):
        from connect.handler import handler

        event = {"requestContext": {"connectionId": "test-conn-001"}}
        result = handler(event, None)
        assert result["statusCode"] == 200


class TestJoinHandler:
    def test_join_valid_team(self, unique_team_id, unique_nickname, connection_id):
        from join.handler import handler

        event = _make_ws_event("join", connection_id, {
            "team_id": unique_team_id,
            "nickname": unique_nickname,
        })
        result = handler(event, None)
        assert result["statusCode"] == 200
        body = json.loads(result["body"])
        assert body["action"] == "joined"
        assert body["team_id"] == unique_team_id

        # Cleanup
        from shared.db import remove_member
        remove_member(unique_team_id, unique_nickname)

    def test_join_nonexistent_team(self, connection_id):
        from join.handler import handler

        event = _make_ws_event("join", connection_id, {
            "team_id": "nonexistent-team-xyz",
            "nickname": "test",
        })
        result = handler(event, None)
        assert result["statusCode"] == 400
        assert "not found" in json.loads(result["body"])["error"]

    def test_join_missing_fields(self, connection_id):
        from join.handler import handler

        event = _make_ws_event("join", connection_id, {})
        result = handler(event, None)
        assert result["statusCode"] == 400

    def test_rejoin_same_nickname(self, unique_team_id, unique_nickname, connection_id):
        """Rejoining with same nickname should succeed (reconnect)."""
        from join.handler import handler

        event = _make_ws_event("join", connection_id, {
            "team_id": unique_team_id,
            "nickname": unique_nickname,
        })
        result1 = handler(event, None)
        assert result1["statusCode"] == 200

        # Rejoin with different connection
        conn2 = f"test-conn-{uuid.uuid4().hex[:8]}"
        event2 = _make_ws_event("join", conn2, {
            "team_id": unique_team_id,
            "nickname": unique_nickname,
        })
        result2 = handler(event2, None)
        assert result2["statusCode"] == 200

        from shared.db import remove_member
        remove_member(unique_team_id, unique_nickname)


class TestDisconnectHandler:
    def test_disconnect_unknown_connection(self):
        from disconnect.handler import handler

        event = {"requestContext": {"connectionId": "unknown-conn-xyz"}}
        result = handler(event, None)
        assert result["statusCode"] == 200


class TestHandRaiseHandler:
    def test_raise_hand_not_joined(self, connection_id):
        from hand_raise.handler import handler

        event = _make_ws_event("raiseHand", connection_id, {})
        result = handler(event, None)
        assert result["statusCode"] == 400

    def test_raise_and_release_flow(self, unique_team_id, connection_id):
        """Join, raise hand, get lock, release."""
        from join.handler import handler as join_handler
        from hand_raise.handler import handler as hr_handler

        nick = f"test-hr-{uuid.uuid4().hex[:6]}"

        # Join
        join_event = _make_ws_event("join", connection_id, {
            "team_id": unique_team_id,
            "nickname": nick,
        })
        join_handler(join_event, None)

        # Raise hand — should acquire lock (no one else holds it)
        raise_event = _make_ws_event("raiseHand", connection_id, {})
        result = hr_handler(raise_event, None)
        assert result["statusCode"] == 200
        body = json.loads(result["body"])
        assert body["status"] in ("lock_acquired", "queued")

        # Release
        release_event = {
            "requestContext": {"routeKey": "releaseHand", "connectionId": connection_id, "domainName": "test.execute-api.us-west-2.amazonaws.com", "stage": "prod"},
            "body": "{}",
        }
        release_result = hr_handler(release_event, None)
        assert release_result["statusCode"] == 200

        from shared.db import remove_member, force_release_lock
        force_release_lock(unique_team_id)
        remove_member(unique_team_id, nick)


class TestMessageValidateHandler:
    def test_not_joined(self, connection_id):
        from message_validate.handler import handler

        event = _make_ws_event("sendMessage", connection_id, {"message": "hello"})
        result = handler(event, None)
        assert result["statusCode"] == 400
        assert "Not joined" in json.loads(result["body"])["error"]

    def test_empty_message(self, connection_id):
        from message_validate.handler import handler

        event = _make_ws_event("sendMessage", connection_id, {"message": ""})
        result = handler(event, None)
        assert result["statusCode"] == 400


class TestTeamsHandler:
    def test_returns_teams(self):
        from teams.handler import handler

        result = handler({}, None)
        assert result["statusCode"] == 200
        teams = json.loads(result["body"])
        assert isinstance(teams, list)
        assert len(teams) == 13
        names = {t["team_name"] for t in teams}
        assert "Hallucination Racing" in names
        assert "Fine-Tuned Motors" in names


class TestPollHandler:
    def test_poll_valid_team(self, unique_team_id):
        from poll.handler import handler

        event = {
            "pathParameters": {"team_id": unique_team_id},
            "queryStringParameters": {},
        }
        result = handler(event, None)
        assert result["statusCode"] == 200
        body = json.loads(result["body"])
        assert "messages" in body
        assert "lock" in body
        assert "queue" in body
        assert "phase" in body

    def test_poll_nonexistent_team(self):
        from poll.handler import handler

        event = {
            "pathParameters": {"team_id": "nonexistent-xyz"},
            "queryStringParameters": {},
        }
        result = handler(event, None)
        assert result["statusCode"] == 404

    def test_poll_with_since(self, unique_team_id):
        from poll.handler import handler

        event = {
            "pathParameters": {"team_id": unique_team_id},
            "queryStringParameters": {"since": "MSG#2000-01-01T00:00:00.000000#0000"},
        }
        result = handler(event, None)
        assert result["statusCode"] == 200
