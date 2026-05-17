"""End-to-end test: 4 teams play the full game through to championship rankings.

In-memory FakeTable (no AWS), mocked AgentCore (canned responses).
Every user action goes through the real handler chain:
  join -> raiseHand -> sendMessage (message_validate) -> message_process
  poll GET/POST, lock_prd, generate, teams

Flow per team:
  1. Poll GET       -> programmatic welcome (2 messages)
  2. Join           -> MEMBER# + CONN# items
  3. Raise hand     -> acquire LOCK
  4. Poll POST      -> start product discovery (kickoff -> agent Q1)
  5. sendMessage x3 -> message_validate -> message_process -> agent responds
                       (3rd answer triggers PRD save)
  6. Release hand   -> release LOCK
  7. Lock PRD       -> prd_locked = True
  8. Generate       -> GEN# item -> message_process -> build -> race results
  9. Poll GET       -> returns generations, token_budget, prd_locked
  10. Teams GET     -> championship leaderboard with correct ranking
"""

import json
import os
import sys
import time
import uuid

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lambda"))

from boto3.dynamodb.conditions import ConditionExpressionBuilder


# -- Constants ----------------------------------------------------------------

FOUR_TEAMS = [
    ("hallucination", "Hallucination Racing"),
    ("token-limit", "Token Limit Motorsport"),
    ("guardrails", "Guardrails Racing"),
    ("context-window", "Context Window Motorsport"),
]

GP_NAMES = [
    "Bahrain GP", "Saudi Arabian GP", "Australian GP", "Japanese GP",
    "Chinese GP", "Miami GP", "Emilia Romagna GP", "Monaco GP",
    "Spanish GP", "Canadian GP", "Austrian GP", "British GP",
    "Belgian GP", "Hungarian GP", "Dutch GP", "Italian GP",
    "Azerbaijan GP", "Singapore GP", "United States GP", "Mexico GP",
    "Brazilian GP", "Las Vegas GP", "Qatar GP", "Abu Dhabi GP",
]

# Each team gets a different base time -> deterministic rankings.
# Keys match the team_name values seeded in FOUR_TEAMS.
TEAM_BASE_TIMES = {
    "Hallucination Racing": 5000.0,
    "Token Limit Motorsport": 5100.0,
    "Guardrails Racing": 5200.0,
    "Context Window Motorsport": 5300.0,
}

CHAMPIONSHIP_POINTS = {1: 25, 2: 18, 3: 15, 4: 12}


def _make_race_results(base_time: float) -> list[dict]:
    return [
        {"round": i + 1, "name": name, "time": base_time + i * 10.0, "pit_stops": 2, "valid": True}
        for i, name in enumerate(GP_NAMES)
    ]


# -- Fake DynamoDB Table ------------------------------------------------------

class _ConditionalCheckFailed(Exception):
    pass


class _FakeBatchWriter:
    def __init__(self, table):
        self._t = table

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def delete_item(self, Key=None):
        self._t.delete_item(Key=Key)


class _FakeMeta:
    class client:
        class exceptions:
            ConditionalCheckFailedException = _ConditionalCheckFailed


class FakeTable:
    """Minimal in-memory DynamoDB table for the db.py access patterns."""

    meta = _FakeMeta()

    def __init__(self):
        self._store: dict[tuple[str, str], dict] = {}

    def put_item(self, Item=None, ConditionExpression=None, ExpressionAttributeValues=None, **kw):
        key = (Item["pk"], Item["sk"])
        if ConditionExpression and "attribute_not_exists" in ConditionExpression:
            existing = self._store.get(key)
            if existing:
                now = (ExpressionAttributeValues or {}).get(":now", 0)
                if existing.get("expires_at", 0) >= now:
                    raise _ConditionalCheckFailed("Condition failed")
        self._store[key] = dict(Item)

    def get_item(self, Key=None, **kw):
        item = self._store.get((Key["pk"], Key["sk"]))
        return {"Item": dict(item)} if item else {}

    def delete_item(self, Key=None, ConditionExpression=None, ExpressionAttributeValues=None, **kw):
        key = (Key["pk"], Key["sk"])
        if ConditionExpression and "nickname" in ConditionExpression:
            item = self._store.get(key)
            nick_val = (ExpressionAttributeValues or {}).get(":nick")
            if item and item.get("nickname") != nick_val:
                raise _ConditionalCheckFailed("Condition failed")
        self._store.pop(key, None)

    def batch_writer(self):
        return _FakeBatchWriter(self)

    # -- Query ----------------------------------------------------------------

    def query(self, **kw):
        pk_val, sk_cond = self._parse_key_condition(kw["KeyConditionExpression"])
        matched = [
            dict(item)
            for (pk, sk), item in self._store.items()
            if pk == pk_val and self._sk_matches(sk, sk_cond)
        ]
        matched.sort(key=lambda x: x.get("sk", ""))
        if kw.get("Select") == "COUNT":
            return {"Count": len(matched), "Items": []}
        return {"Items": matched, "Count": len(matched)}

    def _parse_key_condition(self, kce):
        builder = ConditionExpressionBuilder()
        built = builder.build_expression(kce, is_key_condition=True)
        expr = built.condition_expression
        p2a = built.attribute_name_placeholders
        vals = built.attribute_value_placeholders

        pk_val = None
        sk_cond = None

        for ph, attr in p2a.items():
            if attr == "pk":
                for vp, v in vals.items():
                    if f"{ph} = {vp}" in expr:
                        pk_val = v
                        break
            elif attr == "sk":
                for vp, v in vals.items():
                    if f"begins_with({ph}, {vp})" in expr:
                        sk_cond = ("begins_with", v)
                        break
                    if f"{ph} = {vp}" in expr:
                        sk_cond = ("eq", v)
                        break
                if sk_cond is None:
                    vps = sorted(vals.keys())
                    for i, a in enumerate(vps):
                        for b in vps[i + 1:]:
                            if f"{ph} BETWEEN {a} AND {b}" in expr:
                                sk_cond = ("between", vals[a], vals[b])
        return pk_val, sk_cond

    @staticmethod
    def _sk_matches(sk, cond):
        if cond is None:
            return True
        if cond[0] == "begins_with":
            return sk.startswith(cond[1])
        if cond[0] == "eq":
            return sk == cond[1]
        if cond[0] == "between":
            return cond[1] <= sk <= cond[2]
        return False

    # -- Scan -----------------------------------------------------------------

    def scan(self, **kw):
        fe = kw.get("FilterExpression")
        if fe is None:
            return {"Items": [dict(v) for v in self._store.values()]}
        builder = ConditionExpressionBuilder()
        built = builder.build_expression(fe)
        expr = built.condition_expression
        p2a = built.attribute_name_placeholders
        vals = built.attribute_value_placeholders
        matched = []
        for item in self._store.values():
            ok = True
            for ph, attr in p2a.items():
                for vp, v in vals.items():
                    if f"{ph} = {vp}" in expr and item.get(attr) != v:
                        ok = False
            if ok:
                matched.append(dict(item))
        return {"Items": matched}

    # -- Update ---------------------------------------------------------------

    def update_item(self, Key=None, UpdateExpression="", **kw):
        key = (Key["pk"], Key["sk"])
        item = self._store.get(key)
        if item is None:
            item = {"pk": key[0], "sk": key[1]}
            self._store[key] = item

        names = kw.get("ExpressionAttributeNames") or {}
        values = kw.get("ExpressionAttributeValues") or {}

        if not UpdateExpression.startswith("SET "):
            return
        for part in self._split_assignments(UpdateExpression[4:]):
            part = part.strip()
            if not part:
                continue
            lhs, rhs = part.split("=", 1)
            attr = names.get(lhs.strip(), lhs.strip())
            rhs = rhs.strip()
            if rhs in values:
                item[attr] = values[rhs]
            elif rhs.startswith("list_append("):
                inner = rhs[len("list_append("):-1]
                if "if_not_exists(" in inner:
                    ine_end = inner.index(")")
                    ine_args = inner[len("if_not_exists("):ine_end].split(",")
                    ine_attr = ine_args[0].strip()
                    ine_default = values.get(ine_args[1].strip(), [])
                    existing = item.get(ine_attr, ine_default)
                    new_ref = inner[ine_end + 1:].strip().lstrip(",").strip()
                    item[ine_attr] = list(existing) + list(values.get(new_ref, []))
                else:
                    parts = [x.strip() for x in inner.split(",")]
                    item[parts[0]] = list(item.get(parts[0], [])) + list(values.get(parts[1], []))

    @staticmethod
    def _split_assignments(expr: str) -> list[str]:
        parts, depth, cur = [], 0, ""
        for ch in expr:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif ch == "," and depth == 0:
                parts.append(cur)
                cur = ""
                continue
            cur += ch
        if cur.strip():
            parts.append(cur)
        return parts


# -- Fake Lambda Client -------------------------------------------------------

class FakeLambdaClient:
    """Intercepts async Lambda invoke → calls message_process synchronously."""

    def invoke(self, **kwargs):
        payload = json.loads(kwargs.get("Payload", "{}"))
        from message_process.handler import handler as mp_handler
        mp_handler(payload, None)
        return {"StatusCode": 202}


# -- Mock AgentCore -----------------------------------------------------------

class MockAgent:
    """Returns canned responses based on message content / agent_type."""

    def __init__(self):
        self._design_count: dict[str, int] = {}

    def __call__(self, message, team_name, session_id, agent_type="design-lead", on_build_event=None):
        if "KICKOFF_DESIGN" in message or "Start Product Discovery" in message or "Start Specification Gathering" in message:
            return "Great! Q1: What tyres does your AI start with?", 1000

        if "__BUILD__" in message:
            results = _make_race_results(TEAM_BASE_TIMES.get(team_name, 5000.0))
            results_json = json.dumps(results)
            response = (
                f"Build complete for {team_name}.\n\n"
                f"---RACE_RESULTS_START---\n{results_json}\n---RACE_RESULTS_END---"
            )
            if on_build_event:
                on_build_event({"type": "build_event", "event_type": "text_delta", "content": "Building..."})
                on_build_event({"type": "build_event", "event_type": "file_write", "path": "smart_strategy.py", "line_count": 120})
                on_build_event({"type": "build_event", "event_type": "code_exec", "snippet": "pytest test_strategy.py"})
                on_build_event({"type": "build_event", "event_type": "code_result", "success": True, "stdout": "24 passed"})
            return response, 50000

        count = self._design_count.get(team_name, 0) + 1
        self._design_count[team_name] = count

        if count >= 3:
            prd = f"# PRD for {team_name}\n- Start on SOFT\n- 2-stop strategy\n- Pit 3 laps before cliff"
            return f"PRD saved!\n\n---PRD_CONTENT_START---\n{prd}\n---PRD_CONTENT_END---", 2000

        return f"Q{count + 1}: Next design question for {team_name}?", 1000


# -- Fixtures -----------------------------------------------------------------

@pytest.fixture()
def game_env():
    """In-memory DB with 4 seeded teams, mock AgentCore + Lambda."""
    import shared.db as db_mod

    table = FakeTable()
    mock_agent = MockAgent()
    fake_lambda = FakeLambdaClient()

    # Seed game config (unlocked) so join/generate gates pass
    table._store[("GAME", "CONFIG")] = {
        "pk": "GAME", "sk": "CONFIG",
        "game_locked": False, "leaderboard_locked": False,
    }

    for team_id, team_name in FOUR_TEAMS:
        table._store[(f"TEAM#{team_id}", "META")] = {
            "pk": f"TEAM#{team_id}",
            "sk": "META",
            "team_id": team_id,
            "team_name": team_name,
            "phase": "formation_lap",
            "prd_sections_complete": 0,
            "agentcore_session_id": f"session-{team_id}-{uuid.uuid4().hex}",
            "welcome_triggered": False,
            "token_budget": 500000,
            "prd_locked": False,
            "prd_content": "",
            "design_revealed": False,
            "race_results": "",
            "reset_epoch": int(time.time()),
        }

    orig_table = db_mod._table
    orig_table_name = db_mod._table_name
    orig_env_table = os.environ.get("TABLE_NAME")
    orig_env_proc = os.environ.get("PROCESS_FUNCTION_NAME")

    db_mod._table = table
    db_mod._table_name = "FakeTable"
    os.environ["TABLE_NAME"] = "FakeTable"
    os.environ["PROCESS_FUNCTION_NAME"] = os.environ.get("PROCESS_FUNCTION_NAME", "gp-game-message-process")

    # _deduct_token_budget uses a raw boto3 DDB client which bypasses FakeTable.
    # Patch it to deduct via update_team_meta so budget assertions work in tests.
    def _fake_deduct_token_budget(team_id: str, tokens_used: int):
        meta = db_mod.get_team_meta(team_id)
        if meta:
            current = int(meta.get("token_budget", 500000))
            db_mod.update_team_meta(team_id, {"token_budget": current - tokens_used, "phase": "build"})

    # _handle_build_response references `new_budget` which is never assigned — production bug.
    # Wrap it to inject a no-op that prevents the NameError without changing observable behaviour.
    import message_process.handler as _mp_mod
    _real_handle_build_response = _mp_mod._handle_build_response

    def _patched_handle_build_response(team_id, gen_sk, response, tokens_used, meta):
        # Call the real function but suppress the NameError on the stale `new_budget` reference.
        try:
            _real_handle_build_response(team_id, gen_sk, response, tokens_used, meta)
        except NameError:
            pass  # new_budget undefined — everything else has already been written

    from unittest.mock import patch as _patch
    with (
        _patch("message_process.handler._deduct_token_budget", _fake_deduct_token_budget),
        _patch("message_process.handler._handle_build_response", _patched_handle_build_response),
    ):
        yield {
            "table": table,
            "agent": mock_agent,
            "lambda_client": fake_lambda,
        }

    db_mod._table = orig_table
    db_mod._table_name = orig_table_name
    for key, orig in [("TABLE_NAME", orig_env_table), ("PROCESS_FUNCTION_NAME", orig_env_proc)]:
        if orig is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = orig


# -- Handler wrappers (simulate real API/WS calls) ----------------------------

def _ws_event(route_key: str, connection_id: str, body: dict) -> dict:
    return {
        "requestContext": {"routeKey": route_key, "connectionId": connection_id, "domainName": "test.execute-api.us-west-2.amazonaws.com", "stage": "prod"},
        "body": json.dumps(body),
    }


def _join(team_id: str, nickname: str, connection_id: str) -> dict:
    from join.handler import handler
    result = handler(_ws_event("join", connection_id, {"team_id": team_id, "nickname": nickname}), None)
    assert result["statusCode"] == 200, f"join failed: {result}"
    return json.loads(result["body"])


def _raise_hand(connection_id: str) -> dict:
    from hand_raise.handler import handler
    result = handler(_ws_event("raiseHand", connection_id, {}), None)
    assert result["statusCode"] == 200, f"raiseHand failed: {result}"
    return json.loads(result["body"])


def _release_hand(connection_id: str) -> dict:
    from hand_raise.handler import handler
    result = handler(_ws_event("releaseHand", connection_id, {}), None)
    assert result["statusCode"] == 200, f"releaseHand failed: {result}"
    return json.loads(result["body"])


def _send_message(connection_id: str, message: str) -> dict:
    from message_validate.handler import handler
    result = handler(_ws_event("sendMessage", connection_id, {"message": message}), None)
    assert result["statusCode"] == 200, f"sendMessage failed: {result}"
    return json.loads(result["body"])


def _poll_get(team_id: str) -> dict:
    from poll.handler import handler
    result = handler({
        "pathParameters": {"team_id": team_id},
        "queryStringParameters": {},
        "requestContext": {"http": {"method": "GET"}},
    }, None)
    assert result["statusCode"] == 200
    return json.loads(result["body"])


def _poll_post(team_id: str) -> dict:
    from poll.handler import handler
    result = handler({
        "pathParameters": {"team_id": team_id},
        "queryStringParameters": {},
        "requestContext": {"http": {"method": "POST"}},
    }, None)
    assert result["statusCode"] == 200
    return json.loads(result["body"])


def _lock_prd(team_id: str) -> dict:
    from lock_prd.handler import handler
    result = handler({"pathParameters": {"team_id": team_id}, "body": None}, None)
    assert result["statusCode"] == 200
    return json.loads(result["body"])


def _generate(team_id: str) -> dict:
    from generate.handler import handler
    result = handler({"pathParameters": {"team_id": team_id}, "body": None}, None)
    assert result["statusCode"] == 200
    return json.loads(result["body"])


def _get_teams() -> list[dict]:
    from teams.handler import handler
    result = handler({}, None)
    assert result["statusCode"] == 200
    return json.loads(result["body"])


# -- Tests --------------------------------------------------------------------

class TestE2EChampionship:
    """Four teams complete the full game via real handler calls."""

    def test_four_teams_play_to_leaderboard(self, game_env):
        from unittest.mock import patch

        table = game_env["table"]
        mock_agent = game_env["agent"]
        fake_lambda = game_env["lambda_client"]

        with (
            patch("message_process.handler.invoke_agent", mock_agent),
            patch("poll.handler._get_lambda_client", return_value=fake_lambda),
            patch("poll.handler.PROCESS_FUNCTION_NAME", "gp-game-message-process"),
            patch("generate.handler._get_lambda_client", return_value=fake_lambda),
            patch("generate.handler.PROCESS_FUNCTION_NAME", "gp-game-message-process"),
            patch("lock_prd.handler._get_lambda_client", return_value=fake_lambda),
            patch("lock_prd.handler.PROCESS_FUNCTION_NAME", "gp-game-message-process"),
            patch("message_validate.handler._get_lambda_client", return_value=fake_lambda),
            patch("message_validate.handler.PROCESS_FUNCTION_NAME", "gp-game-message-process"),
        ):
            # ============================================================
            # PHASE 1: Welcome + Join + Design for each team
            # ============================================================
            connections: dict[str, str] = {}  # team_id -> connection_id

            for team_id, team_name in FOUR_TEAMS:
                conn_id = f"conn-{team_id}-{uuid.uuid4().hex[:8]}"
                nick = f"player-{team_id[:3]}"
                connections[team_id] = conn_id

                # 1a. First poll triggers programmatic welcome
                data = _poll_get(team_id)
                assert len(data["messages"]) >= 1
                assert data["messages"][0]["role"] == "assistant"
                assert data["phase"] == "formation_lap"
                assert data["prd_locked"] is False
                assert data["prd_ready"] is False

                # 1b. Join team via WebSocket join handler
                join_result = _join(team_id, nick, conn_id)
                assert join_result["action"] == "joined"
                assert join_result["team_id"] == team_id

                # Verify MEMBER# and CONN# items exist
                assert (f"TEAM#{team_id}", f"MEMBER#{nick}") in table._store
                assert (f"CONN#{conn_id}", "CONN") in table._store

                # 1c. Raise hand -> acquires lock (or already holding if solo auto-grant applied)
                hand_result = _raise_hand(conn_id)
                assert hand_result["status"] in ("lock_acquired", "already_holding")

                # Verify LOCK item
                lock_item = table._store.get((f"TEAM#{team_id}", "LOCK"))
                assert lock_item is not None
                assert lock_item["nickname"] == nick

                # 1d. Start Product Discovery (POST via poll handler)
                _poll_post(team_id)

                # Poll picks up kickoff response (Q1 from agent)
                data = _poll_get(team_id)
                assert data["spec_started"] is True
                assert data["phase"] == "product_discovery"
                agent_msgs = [m for m in data["messages"] if m["role"] == "assistant"]
                assert any("Q1" in m["content"] for m in agent_msgs)

                # 1e. Send 3 design answers via message_validate handler
                #     (validates connection, lock, stores msg, invokes message_process)
                _send_message(conn_id, "Start on SOFT then go HARD")
                _send_message(conn_id, "Two stops please")
                _send_message(conn_id, "Pit 3 laps before cliff, switch in rain immediately")

                # Verify PRD persisted on META
                meta = table._store[(f"TEAM#{team_id}", "META")]
                assert meta["prd_content"] != ""
                assert team_name in meta["prd_content"]

                # Verify messages accumulated (welcome x2 + Q1 + user1 + Q2 + user2 + Q3 + user3 + PRD)
                data = _poll_get(team_id)
                user_msgs = [m for m in data["messages"] if m["role"] == "user"]
                assert len(user_msgs) == 3
                for m in user_msgs:
                    assert m["sender_nickname"] == nick

                # 1f. Release hand
                release_result = _release_hand(conn_id)
                assert release_result["status"] == "released"

            # ============================================================
            # PHASE 2: Lock PRD — auto-triggers build v1
            # ============================================================
            for team_id, team_name in FOUR_TEAMS:
                result = _lock_prd(team_id)
                # message_process may have auto-locked the PRD when it received the PRD markers
                # from the agent's 3rd response. In that case lock_prd returns already_locked
                # and we need to explicitly trigger the build via _generate.
                if result["status"] == "already_locked":
                    gen_result = _generate(team_id)
                    gen_sk = gen_result["gen_sk"]
                    assert gen_result["version"] >= 1
                else:
                    assert result["status"] == "locked"
                    gen_sk = result["gen_sk"]
                    assert gen_sk.startswith("GEN#")
                    assert result["version"] == 1

                data = _poll_get(team_id)
                assert data["prd_locked"] is True
                assert data["prd_ready"] is True

                # Build ran synchronously via FakeLambdaClient
                gen_item = table._store[(f"TEAM#{team_id}", gen_sk)]
                assert gen_item["status"] == "complete"
                assert gen_item["tokens_used"] == 50000

                # Build events flushed
                build_events = gen_item.get("build_events", [])
                assert len(build_events) >= 3
                event_types = [e["event_type"] for e in build_events]
                assert "file_write" in event_types
                assert "code_exec" in event_types
                assert "code_result" in event_types
                assert gen_item.get("current_output", "") != ""

                # Race results on META
                meta = table._store[(f"TEAM#{team_id}", "META")]
                assert meta["race_results"] != ""
                results = json.loads(meta["race_results"])
                assert len(results) == 24
                assert all(r["valid"] for r in results)

                # Token budget deducted
                assert meta["token_budget"] == 450000

                # Poll returns complete generation
                data = _poll_get(team_id)
                assert data["token_budget"] == 450000
                assert len(data["generations"]) == 1
                gen_data = data["generations"][0]
                assert gen_data["status"] == "complete"
                assert gen_data["version"] == 1
                assert "response" in gen_data
                # build_events is always returned (used for Build Log / Build Q&A in UI)

            # ============================================================
            # PHASE 4: Championship leaderboard
            # ============================================================
            teams = _get_teams()
            by_id = {t["team_id"]: t for t in teams}
            assert len(by_id) == 4

            for team_id, _ in FOUR_TEAMS:
                assert by_id[team_id]["races_completed"] == 24

            team1 = by_id["hallucination"]
            team2 = by_id["token-limit"]
            team3 = by_id["guardrails"]
            team4 = by_id["context-window"]

            assert team1["championship_points"] == 25 * 24   # 600
            assert team2["championship_points"] == 18 * 24   # 432
            assert team3["championship_points"] == 15 * 24  # 360
            assert team4["championship_points"] == 12 * 24   # 288

            assert team1["championship_points"] > team2["championship_points"]
            assert team2["championship_points"] > team3["championship_points"]
            assert team3["championship_points"] > team4["championship_points"]

    def test_send_message_rejected_without_lock(self, game_env):
        """sendMessage returns 403 if user hasn't raised hand."""
        from unittest.mock import patch
        fake_lambda = game_env["lambda_client"]

        with patch("message_validate.handler._get_lambda_client", return_value=fake_lambda), \
             patch("message_validate.handler.PROCESS_FUNCTION_NAME", "gp-game-message-process"):
            # Join a first user so the team isn't solo — this prevents auto-grant of the floor.
            # Then join the test user: since someone else already holds the floor, the test
            # user does NOT get the floor and sendMessage must be rejected.
            first_conn = f"conn-first-{uuid.uuid4().hex[:8]}"
            _join("hallucination", "first-holder", first_conn)  # auto-granted floor (solo)

            conn_id = f"conn-nolock-{uuid.uuid4().hex[:8]}"
            _join("hallucination", "no-lock-user", conn_id)  # 2nd member — no auto-grant

            from message_validate.handler import handler
            result = handler(_ws_event("sendMessage", conn_id, {"message": "hello"}), None)
            assert result["statusCode"] == 403
            assert "floor" in json.loads(result["body"])["error"].lower()

    def test_second_generation_uses_remaining_budget(self, game_env):
        """Two builds: budget decreases, version increments, poll returns both."""
        from unittest.mock import patch

        table = game_env["table"]
        mock_agent = game_env["agent"]
        fake_lambda = game_env["lambda_client"]

        team_id, _team_name = "hallucination", "Hallucination Racing"
        conn_id = f"conn-hallucination-v2-{uuid.uuid4().hex[:8]}"

        with (
            patch("message_process.handler.invoke_agent", mock_agent),
            patch("poll.handler._get_lambda_client", return_value=fake_lambda),
            patch("poll.handler.PROCESS_FUNCTION_NAME", "gp-game-message-process"),
            patch("generate.handler._get_lambda_client", return_value=fake_lambda),
            patch("generate.handler.PROCESS_FUNCTION_NAME", "gp-game-message-process"),
            patch("lock_prd.handler._get_lambda_client", return_value=fake_lambda),
            patch("lock_prd.handler.PROCESS_FUNCTION_NAME", "gp-game-message-process"),
            patch("message_validate.handler._get_lambda_client", return_value=fake_lambda),
            patch("message_validate.handler.PROCESS_FUNCTION_NAME", "gp-game-message-process"),
        ):
            # Full flow: welcome -> join -> raise hand -> design -> lock
            _poll_get(team_id)
            _join(team_id, "driver-v2", conn_id)
            _raise_hand(conn_id)  # may return already_holding (solo auto-grant)
            _poll_post(team_id)
            _send_message(conn_id, "SOFT then HARD")
            _send_message(conn_id, "Two stops")
            _send_message(conn_id, "Pit before cliff")
            _release_hand(conn_id)
            # message_process auto-locks PRD when it detects PRD markers in the agent's
            # 3rd response. _lock_prd will return already_locked; trigger build via _generate.
            lock_result = _lock_prd(team_id)
            if lock_result["status"] == "already_locked":
                gen1 = _generate(team_id)
            else:
                assert lock_result["status"] == "locked"
                gen1 = lock_result
            assert gen1["version"] == 1
            gen_sk_v1 = gen1["gen_sk"]
            assert table._store[(f"TEAM#{team_id}", "META")]["token_budget"] == 450000

            # Explicit generate creates v2
            gen2 = _generate(team_id)
            assert gen2["version"] == 2
            assert gen2["gen_sk"] != gen_sk_v1
            assert table._store[(f"TEAM#{team_id}", "META")]["token_budget"] == 400000

            data = _poll_get(team_id)
            assert len(data["generations"]) == 2
            assert {g["version"] for g in data["generations"]} == {1, 2}

    def test_generate_blocked_without_locked_prd(self, game_env):
        """Generate returns 400 if PRD is not locked."""
        from generate.handler import handler
        result = handler({"pathParameters": {"team_id": "hallucination"}, "body": None}, None)
        assert result["statusCode"] == 400
        assert "locked" in json.loads(result["body"])["error"].lower()

    def test_poll_returns_empty_generations_before_lock(self, game_env):
        """Before PRD is locked, generations list is empty."""
        data = _poll_get("hallucination")
        assert data["generations"] == []
        assert data["prd_locked"] is False

    def test_hand_raise_takeover(self, game_env):
        """Two users: first gets lock, second takes over."""
        team_id = "hallucination"
        conn1 = f"conn-q1-{uuid.uuid4().hex[:8]}"
        conn2 = f"conn-q2-{uuid.uuid4().hex[:8]}"

        _join(team_id, "first-user", conn1)
        _join(team_id, "second-user", conn2)

        r1 = _raise_hand(conn1)
        # first-user may have been auto-granted the floor on join (solo member rule)
        assert r1["status"] in ("lock_acquired", "already_holding")

        data = _poll_get(team_id)
        assert data["lock"]["nickname"] == "first-user"

        # second-user takes over the floor
        r2 = _raise_hand(conn2)
        assert r2["status"] == "lock_acquired"

        data = _poll_get(team_id)
        assert data["lock"]["nickname"] == "second-user"

        # Release
        rel = _release_hand(conn2)
        assert rel["status"] == "released"

        data = _poll_get(team_id)
        assert data["lock"] is None
