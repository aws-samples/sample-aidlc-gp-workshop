"""DynamoDB helpers for the GP Game single-table design."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key, Attr


class DecimalEncoder(json.JSONEncoder):
    """JSON encoder that converts Decimal to int/float and falls back to str."""

    def default(self, o):
        if isinstance(o, Decimal):
            return int(o) if o == int(o) else float(o)
        try:
            return super().default(o)
        except TypeError:
            return str(o)

LOCK_TTL_SECONDS = 300  # 5 minutes
TOKEN_BUDGET_INITIAL = 50_000

_table = None
_table_name = None


def _get_table():
    global _table, _table_name
    table_name = os.environ.get("TABLE_NAME")
    if not table_name:
        raise RuntimeError("TABLE_NAME environment variable is not set")
    if _table is None or _table_name != table_name:
        dynamodb = boto3.resource("dynamodb", region_name=os.environ.get("AWS_REGION", "us-west-2"))
        _table = dynamodb.Table(table_name)
        _table_name = table_name
    return _table


# -- Team Meta ----------------------------------------------------------------

def get_team_meta(team_id: str) -> dict | None:
    resp = _get_table().get_item(Key={"pk": f"TEAM#{team_id}", "sk": "META"})
    return resp.get("Item")


def get_team_meta_consistent(team_id: str) -> dict | None:
    resp = _get_table().get_item(Key={"pk": f"TEAM#{team_id}", "sk": "META"}, ConsistentRead=True)
    return resp.get("Item")


def list_teams() -> list[dict]:
    table = _get_table()
    items: list[dict] = []
    kwargs = {"FilterExpression": Attr("sk").eq("META")}
    while True:
        resp = table.scan(**kwargs)
        items.extend(resp.get("Items", []))
        if "LastEvaluatedKey" not in resp:
            break
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
    return items


def update_team_meta(team_id: str, updates: dict) -> None:
    expr_parts = []
    names = {}
    values = {}
    for i, (k, v) in enumerate(updates.items()):
        attr = f"#a{i}"
        val = f":v{i}"
        expr_parts.append(f"{attr} = {val}")
        names[attr] = k
        values[val] = v
    _get_table().update_item(
        Key={"pk": f"TEAM#{team_id}", "sk": "META"},
        UpdateExpression="SET " + ", ".join(expr_parts),
        ExpressionAttributeNames=names,
        ExpressionAttributeValues=values,
    )


# -- Members ------------------------------------------------------------------

def add_member(team_id: str, nickname: str, connection_id: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    # Clean up stale CONN item if this nickname was previously connected
    existing = _get_table().get_item(Key={"pk": f"TEAM#{team_id}", "sk": f"MEMBER#{nickname}"}).get("Item")
    if existing and existing.get("connection_id"):
        old_conn = existing["connection_id"]
        if old_conn != connection_id:
            _get_table().delete_item(Key={"pk": f"CONN#{old_conn}", "sk": "CONN"})
    _get_table().put_item(Item={
        "pk": f"TEAM#{team_id}",
        "sk": f"MEMBER#{nickname}",
        "connection_id": connection_id,
        "joined_at": now,
    })
    _get_table().put_item(Item={
        "pk": f"CONN#{connection_id}",
        "sk": "CONN",
        "team_id": team_id,
        "nickname": nickname,
    })


def remove_member(team_id: str, nickname: str) -> None:
    resp = _get_table().get_item(Key={"pk": f"TEAM#{team_id}", "sk": f"MEMBER#{nickname}"})
    item = resp.get("Item")
    if item:
        conn_id = item.get("connection_id")
        _get_table().delete_item(Key={"pk": f"TEAM#{team_id}", "sk": f"MEMBER#{nickname}"})
        if conn_id:
            _get_table().delete_item(Key={"pk": f"CONN#{conn_id}", "sk": "CONN"})


def get_connection_info(connection_id: str) -> dict | None:
    resp = _get_table().get_item(Key={"pk": f"CONN#{connection_id}", "sk": "CONN"})
    return resp.get("Item")


def get_team_members(team_id: str) -> list[dict]:
    resp = _get_table().query(
        KeyConditionExpression=Key("pk").eq(f"TEAM#{team_id}") & Key("sk").begins_with("MEMBER#"),
    )
    return resp.get("Items", [])


def is_nickname_taken(team_id: str, nickname: str) -> bool:
    resp = _get_table().get_item(Key={"pk": f"TEAM#{team_id}", "sk": f"MEMBER#{nickname}"})
    return "Item" in resp


# -- Messages -----------------------------------------------------------------

def put_message(team_id: str, role: str, content: str, sender_nickname: str = "") -> str:
    now = datetime.now(timezone.utc)
    ts = now.strftime("%Y-%m-%dT%H:%M:%S.%f")
    import uuid
    uid = uuid.uuid4().hex[:16]
    sk = f"MSG#{ts}#{uid}"
    _get_table().put_item(Item={
        "pk": f"TEAM#{team_id}",
        "sk": sk,
        "role": role,
        "content": content,
        "sender_nickname": sender_nickname,
        "timestamp": ts,
    })
    return sk


def get_messages_since(team_id: str, since_sk: str = "") -> list[dict]:
    if since_sk:
        # SK is lexicographically sorted. Query for SK > since_sk AND SK < "MSG#~"
        # to stay within the MSG# prefix range.
        resp = _get_table().query(
            KeyConditionExpression=Key("pk").eq(f"TEAM#{team_id}") & Key("sk").between(since_sk + "\x00", "MSG#~"),
        )
    else:
        resp = _get_table().query(
            KeyConditionExpression=Key("pk").eq(f"TEAM#{team_id}") & Key("sk").begins_with("MSG#"),
        )
    return resp.get("Items", [])


def get_message_count(team_id: str) -> int:
    resp = _get_table().query(
        KeyConditionExpression=Key("pk").eq(f"TEAM#{team_id}") & Key("sk").begins_with("MSG#"),
        Select="COUNT",
    )
    return resp.get("Count", 0)


# -- Lock (floor control) ----------------------------------------------------

def acquire_lock(team_id: str, nickname: str) -> bool:
    now = int(time.time())
    expires = now + LOCK_TTL_SECONDS
    try:
        _get_table().put_item(
            Item={
                "pk": f"TEAM#{team_id}",
                "sk": "LOCK",
                "nickname": nickname,
                "acquired_at": datetime.now(timezone.utc).isoformat(),
                "expires_at": expires,
                "ttl_epoch": expires,
            },
            ConditionExpression="attribute_not_exists(pk) OR expires_at < :now",
            ExpressionAttributeValues={":now": now},
        )
        return True
    except _get_table().meta.client.exceptions.ConditionalCheckFailedException:
        return False


def release_lock(team_id: str, nickname: str) -> bool:
    try:
        _get_table().delete_item(
            Key={"pk": f"TEAM#{team_id}", "sk": "LOCK"},
            ConditionExpression="nickname = :nick",
            ExpressionAttributeValues={":nick": nickname},
        )
        return True
    except _get_table().meta.client.exceptions.ConditionalCheckFailedException:
        return False


def force_acquire_lock(team_id: str, nickname: str) -> None:
    """Unconditionally acquire the lock, overwriting any existing holder."""
    now = int(time.time())
    expires = now + LOCK_TTL_SECONDS
    _get_table().put_item(Item={
        "pk": f"TEAM#{team_id}",
        "sk": "LOCK",
        "nickname": nickname,
        "acquired_at": datetime.now(timezone.utc).isoformat(),
        "expires_at": expires,
        "ttl_epoch": expires,
    })


def force_release_lock(team_id: str) -> None:
    _get_table().delete_item(Key={"pk": f"TEAM#{team_id}", "sk": "LOCK"})


def get_lock(team_id: str) -> dict | None:
    resp = _get_table().get_item(Key={"pk": f"TEAM#{team_id}", "sk": "LOCK"})
    item = resp.get("Item")
    if item:
        if item.get("expires_at", 0) < int(time.time()):
            force_release_lock(team_id)
            return None
    return item


# -- Hand-raise queue ---------------------------------------------------------

def raise_hand(team_id: str, nickname: str) -> None:
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")
    _get_table().put_item(Item={
        "pk": f"TEAM#{team_id}",
        "sk": f"HAND#{ts}#{nickname}",
        "nickname": nickname,
    })


def lower_hand(team_id: str, nickname: str) -> None:
    items = get_queue(team_id)
    for item in items:
        if item.get("nickname") == nickname:
            _get_table().delete_item(Key={"pk": item["pk"], "sk": item["sk"]})


def get_queue(team_id: str) -> list[dict]:
    resp = _get_table().query(
        KeyConditionExpression=Key("pk").eq(f"TEAM#{team_id}") & Key("sk").begins_with("HAND#"),
    )
    return resp.get("Items", [])


def grant_next_in_queue(team_id: str) -> str | None:
    queue = get_queue(team_id)
    if not queue:
        return None
    next_item = queue[0]
    nickname = next_item["nickname"]
    _get_table().delete_item(Key={"pk": next_item["pk"], "sk": next_item["sk"]})
    acquired = acquire_lock(team_id, nickname)
    if acquired:
        return nickname
    return None


# -- Generations (Build mode) ------------------------------------------------

def put_generation(team_id: str, version: int, approach: str | None = None, methodology: str | None = None) -> str:
    import uuid
    now = datetime.now(timezone.utc)
    ts = now.strftime("%Y-%m-%dT%H:%M:%S.%f")
    uid = uuid.uuid4().hex[:8]
    sk = f"GEN#{ts}#{uid}"
    item = {
        "pk": f"TEAM#{team_id}",
        "sk": sk,
        "version": version,
        "status": "running",
        "tokens_used": 0,
        "started_at": ts,
        "completed_at": "",
        "summary": "",
        "response": "",
        "error": "",
        "build_events": [],
        "current_output": "Race Engineer is working — output will appear as the agent completes each step...",
        "tokens_estimated": 0,
    }
    if approach:
        item["approach"] = approach
    if methodology:
        item["methodology"] = methodology
    _get_table().put_item(Item=item)
    return sk


def update_generation(team_id: str, gen_sk: str, updates: dict) -> None:
    expr_parts = []
    names = {}
    values = {}
    for i, (k, v) in enumerate(updates.items()):
        attr = f"#a{i}"
        val = f":v{i}"
        expr_parts.append(f"{attr} = {val}")
        names[attr] = k
        values[val] = v
    _get_table().update_item(
        Key={"pk": f"TEAM#{team_id}", "sk": gen_sk},
        UpdateExpression="SET " + ", ".join(expr_parts),
        ExpressionAttributeNames=names,
        ExpressionAttributeValues=values,
    )


def get_generations(team_id: str) -> list[dict]:
    resp = _get_table().query(
        KeyConditionExpression=Key("pk").eq(f"TEAM#{team_id}") & Key("sk").begins_with("GEN#"),
    )
    return resp.get("Items", [])


def get_generation_count(team_id: str) -> int:
    resp = _get_table().query(
        KeyConditionExpression=Key("pk").eq(f"TEAM#{team_id}") & Key("sk").begins_with("GEN#"),
        Select="COUNT",
    )
    return resp.get("Count", 0)


MAX_BUILD_EVENTS = 200


def append_build_events(team_id: str, gen_sk: str, new_events: list[dict], current_output: str, tokens_estimated: int = 0) -> None:
    if not new_events and not current_output and not tokens_estimated:
        return
    update_parts: list[str] = []
    values: dict = {}
    if current_output:
        update_parts.append("current_output = :out")
        values[":out"] = current_output
    if tokens_estimated:
        update_parts.append("tokens_estimated = :tok")
        values[":tok"] = tokens_estimated
    if new_events:
        update_parts.append("build_events = list_append(if_not_exists(build_events, :empty), :evts)")
        values[":empty"] = []
        values[":evts"] = new_events[:MAX_BUILD_EVENTS]
    if not update_parts:
        return
    _get_table().update_item(
        Key={"pk": f"TEAM#{team_id}", "sk": gen_sk},
        UpdateExpression="SET " + ", ".join(update_parts),
        ExpressionAttributeValues=values,
    )


# -- Game Config (admin portal) -----------------------------------------------

def get_game_config() -> dict:
    """Return game config. Includes snapshot data when leaderboard is locked."""
    resp = _get_table().get_item(Key={"pk": "GAME", "sk": "CONFIG"})
    item = resp.get("Item")
    if not item:
        return {"game_locked": False, "leaderboard_locked": False}
    config = {
        "game_locked": bool(item.get("game_locked", False)),
        "leaderboard_locked": bool(item.get("leaderboard_locked", False)),
    }
    if config["leaderboard_locked"]:
        if item.get("leaderboard_locked_at"):
            config["leaderboard_locked_at"] = item["leaderboard_locked_at"]
        if item.get("standings_snapshot"):
            config["standings_snapshot"] = item["standings_snapshot"]
    return config


def set_game_config(game_locked: bool | None = None, leaderboard_locked: bool | None = None) -> dict:
    """Update one or both flags. Returns updated config.

    When locking leaderboard, snapshots current championship standings.
    When unlocking, clears the snapshot.
    """
    current = get_game_config()
    if game_locked is not None:
        current["game_locked"] = game_locked
    if leaderboard_locked is not None:
        current["leaderboard_locked"] = leaderboard_locked

    item = {
        "pk": "GAME",
        "sk": "CONFIG",
        "game_locked": current["game_locked"],
        "leaderboard_locked": current["leaderboard_locked"],
    }

    if leaderboard_locked is True:
        # Snapshot current standings at lock time. META items store race_results +
        # token_purchases; championship points are computed on the fly.
        from shared.championship import compute_championship
        teams = list_teams()
        champ = compute_championship(teams)
        snapshot = []
        for t in teams:
            team_id = t.get("team_id", "")
            c = champ.get(team_id, {})
            snapshot.append({
                "team_id": team_id,
                "team_name": t.get("team_name", ""),
                "championship_points": int(c.get("championship_points", 0)),
                "races_completed": int(c.get("races_completed", 0)),
                "position_counts": [int(x) for x in (c.get("position_counts") or [])],
                "token_point_penalty": int(c.get("token_point_penalty", 0)),
            })
        locked_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        item["leaderboard_locked_at"] = locked_at
        item["standings_snapshot"] = json.dumps(snapshot, cls=DecimalEncoder)
        current["leaderboard_locked_at"] = locked_at
        current["standings_snapshot"] = item["standings_snapshot"]
    elif leaderboard_locked is False:
        # Clear snapshot fields
        current.pop("leaderboard_locked_at", None)
        current.pop("standings_snapshot", None)

    _get_table().put_item(Item=item)
    return current


# -- Reset -------------------------------------------------------------------

def reset_team(team_id: str) -> None:
    """Delete all messages, members, CONN items, lock, and queue for a team.

    Resets META to formation_lap with a fresh AgentCore session ID.
    """
    import uuid

    table = _get_table()
    pk = f"TEAM#{team_id}"

    # Query all items for this team — paginate to handle >1MB of data
    # Project only keys + connection_id to minimise read size
    items: list[dict] = []
    kwargs = {
        "KeyConditionExpression": Key("pk").eq(pk),
        "ProjectionExpression": "pk, sk, connection_id",
    }
    while True:
        resp = table.query(**kwargs)
        items.extend(resp.get("Items", []))
        if "LastEvaluatedKey" not in resp:
            break
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]

    # Collect CONN items to delete from MEMBER records
    conn_ids = [
        item["connection_id"]
        for item in items
        if item["sk"].startswith("MEMBER#") and item.get("connection_id")
    ]

    # Batch delete team items (skip META)
    with table.batch_writer() as batch:
        for item in items:
            if item["sk"] == "META":
                continue
            batch.delete_item(Key={"pk": item["pk"], "sk": item["sk"]})
        for conn_id in conn_ids:
            batch.delete_item(Key={"pk": f"CONN#{conn_id}", "sk": "CONN"})

    # Reset META
    new_sid = uuid.uuid4().hex + uuid.uuid4().hex[:2]
    reset_epoch = int(time.time())
    table.update_item(
        Key={"pk": pk, "sk": "META"},
        UpdateExpression="SET agentcore_session_id = :sid, welcome_triggered = :f, phase = :p, prd_sections_complete = :z, spec_current_step = :scs, reset_epoch = :re, token_budget = :tb, prd_locked = :pl, prd_content = :pc, design_revealed = :dr, race_results = :rr, token_penalty = :tp, spec_decisions = :sd REMOVE token_purchases",
        ExpressionAttributeValues={
            ":sid": new_sid,
            ":f": False,
            ":p": "formation_lap",
            ":z": 0,
            ":scs": 0,
            ":re": reset_epoch,
            ":tb": TOKEN_BUDGET_INITIAL,
            ":pl": False,
            ":pc": "",
            ":dr": False,
            ":rr": "",
            ":tp": False,
            ":sd": "",
        },
    )
