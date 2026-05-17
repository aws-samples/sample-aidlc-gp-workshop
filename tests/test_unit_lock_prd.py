"""Unit tests for lock_prd/handler.py — spec_current_step cursor field.

Covers the update_progress and unlock actions with mocked DDB (FakeTable).
The tests pin the API contract used by the frontend to sync backward navigation
across team members (see specs/fix-backward-nav-sync).
"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lambda"))

from tests.test_e2e_championship import FakeTable  # reuse in-memory DDB fake


@pytest.fixture()
def db_env():
    """Patch shared.db to use the FakeTable, and seed a single team META row."""
    import shared.db as db_mod

    table = FakeTable()
    table._store[("TEAM#hallucination", "META")] = {
        "pk": "TEAM#hallucination",
        "sk": "META",
        "team_id": "hallucination",
        "team_name": "Hallucination Racing",
        "phase": "product_discovery",
        "prd_sections_complete": 0,
        "spec_decisions": "",
        "prd_locked": False,
        "prd_content": "",
    }

    orig_table = db_mod._table
    orig_table_name = db_mod._table_name
    orig_env_table = os.environ.get("TABLE_NAME")
    db_mod._table = table
    db_mod._table_name = "FakeTable"
    os.environ["TABLE_NAME"] = "FakeTable"

    # Ensure lock_prd's module-level env lookups don't trip over missing names
    os.environ.setdefault("PROCESS_FUNCTION_NAME", "")
    os.environ.setdefault("GUARDRAIL_ID", "")
    os.environ.setdefault("GUARDRAIL_VERSION", "")

    yield table

    db_mod._table = orig_table
    db_mod._table_name = orig_table_name
    if orig_env_table is None:
        os.environ.pop("TABLE_NAME", None)
    else:
        os.environ["TABLE_NAME"] = orig_env_table


def _invoke(body: dict, team_id: str = "hallucination") -> dict:
    from lock_prd.handler import handler
    event = {
        "pathParameters": {"team_id": team_id},
        "body": json.dumps(body),
    }
    resp = handler(event, None)
    return {"status": resp["statusCode"], "body": json.loads(resp["body"])}


def _set_meta(table, team_id: str, **fields) -> None:
    table._store[(f"TEAM#{team_id}", "META")].update(fields)


def _get_meta(table, team_id: str) -> dict:
    return table._store[(f"TEAM#{team_id}", "META")]


class TestSpecCurrentStep:
    """The spec_current_step field is the live cursor. It must be writable
    independently of prd_sections_complete so backward navigation propagates."""

    def test_update_progress_writes_spec_current_step(self, db_env):
        resp = _invoke({"action": "update_progress", "spec_current_step": 2})
        assert resp["status"] == 200
        assert _get_meta(db_env, "hallucination")["spec_current_step"] == 2

    def test_backward_nav_writes_step_despite_unchanged_prd_complete(self, db_env):
        """Core bug scenario: prd=5, user goes back to step 2.
        prd_sections_complete stays at 5 (high-water mark preserved),
        but spec_current_step must still update to 2."""
        _set_meta(db_env, "hallucination", prd_sections_complete=5)
        resp = _invoke({
            "action": "update_progress",
            "prd_sections_complete": 5,  # unchanged — high-water guard blocks write
            "spec_current_step": 2,      # the cursor — must still be written
        })
        assert resp["status"] == 200
        meta = _get_meta(db_env, "hallucination")
        assert meta["prd_sections_complete"] == 5
        assert meta["spec_current_step"] == 2

    def test_step_only_without_prd_complete_field(self, db_env):
        """Backend must accept a payload with only spec_current_step."""
        _set_meta(db_env, "hallucination", prd_sections_complete=3)
        resp = _invoke({"action": "update_progress", "spec_current_step": 1})
        assert resp["status"] == 200
        meta = _get_meta(db_env, "hallucination")
        assert meta["prd_sections_complete"] == 3  # untouched
        assert meta["spec_current_step"] == 1

    def test_step_boundary_validation(self, db_env):
        """spec_current_step must be 0..6. Out-of-range values are ignored."""
        _invoke({"action": "update_progress", "spec_current_step": 7})
        assert "spec_current_step" not in _get_meta(db_env, "hallucination")
        _invoke({"action": "update_progress", "spec_current_step": -1})
        assert "spec_current_step" not in _get_meta(db_env, "hallucination")

    def test_step_lower_bound_accepted(self, db_env):
        resp = _invoke({"action": "update_progress", "spec_current_step": 0})
        assert resp["status"] == 200
        assert _get_meta(db_env, "hallucination")["spec_current_step"] == 0

    def test_step_upper_bound_accepted(self, db_env):
        resp = _invoke({"action": "update_progress", "spec_current_step": 6})
        assert resp["status"] == 200
        assert _get_meta(db_env, "hallucination")["spec_current_step"] == 6

    def test_response_echoes_spec_current_step(self, db_env):
        resp = _invoke({"action": "update_progress", "spec_current_step": 4})
        assert resp["body"].get("spec_current_step") == 4

    def test_unlock_resets_spec_current_step(self, db_env):
        _set_meta(
            db_env, "hallucination",
            prd_locked=True, prd_sections_complete=6, spec_current_step=4,
        )
        resp = _invoke({"action": "unlock"})
        assert resp["status"] == 200
        meta = _get_meta(db_env, "hallucination")
        assert meta["prd_sections_complete"] == 0
        assert meta["spec_current_step"] == 0


class TestPollReturnsSpecCurrentStep:
    """The poll response must include spec_current_step so non-floor devices
    can sync their cursor when the floor holder navigates."""

    def test_poll_includes_spec_current_step(self, db_env):
        from poll.handler import handler
        _set_meta(db_env, "hallucination", spec_current_step=3)
        resp = handler({
            "pathParameters": {"team_id": "hallucination"},
            "requestContext": {"http": {"method": "GET"}},
            "queryStringParameters": {},
        }, None)
        assert resp["statusCode"] == 200
        body = json.loads(resp["body"])
        assert body.get("spec_current_step") == 3

    def test_poll_defaults_spec_current_step_to_zero(self, db_env):
        """Legacy DDB rows without the field default to 0."""
        from poll.handler import handler
        # Field absent entirely
        meta = _get_meta(db_env, "hallucination")
        meta.pop("spec_current_step", None)
        resp = handler({
            "pathParameters": {"team_id": "hallucination"},
            "requestContext": {"http": {"method": "GET"}},
            "queryStringParameters": {},
        }, None)
        assert resp["statusCode"] == 200
        body = json.loads(resp["body"])
        assert body.get("spec_current_step") == 0
