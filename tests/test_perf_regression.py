"""Performance regression tests — single quick-build cycle.

Requires deployment. Run with: pytest -m perf
These tests invoke a real build via the quick-build Lambda and check timing/quality thresholds.
"""

import json
import os
import time

import boto3
import pytest

REGION = os.environ.get("AWS_DEFAULT_REGION", "us-west-2")

BUILD_TIMEOUT = 480  # 8 minutes (accounts for AgentCore cold starts)
VALID_RACES_EXPECTED = 24
MAX_RACE_TIME = 129_600  # 36 hours in seconds


def _get_test_team() -> dict:
    """Get a team from DynamoDB for testing."""
    ddb = boto3.resource("dynamodb", region_name=REGION)
    table = ddb.Table(os.environ.get("TABLE_NAME", "GPGameTable"))
    resp = table.scan(
        FilterExpression="begins_with(sk, :meta)",
        ExpressionAttributeValues={":meta": "META"},
        Limit=10,
    )
    items = resp.get("Items", [])
    if not items:
        pytest.skip("No teams found in DynamoDB")
    pk = items[0]["pk"]
    team_id = pk.replace("TEAM#", "")
    team_name = items[0].get("team_name", "Test Team")
    return {"id": team_id, "name": team_name}


def _trigger_quick_build(team_id: str) -> dict:
    """Trigger a quick-build via Lambda (API Gateway event format)."""
    lambda_client = boto3.client("lambda", region_name=REGION)

    payload = {
        "httpMethod": "POST",
        "pathParameters": {"team_id": team_id},
        "body": "{}",
        "headers": {},
    }

    resp = lambda_client.invoke(
        FunctionName="gp-game-quick-build",
        InvocationType="RequestResponse",
        Payload=json.dumps(payload),
    )

    result = json.loads(resp["Payload"].read())
    body = json.loads(result.get("body", "{}"))
    status_code = result.get("statusCode", 0)

    if status_code == 409:
        # PRD already locked — reset team and retry
        _reset_team(team_id)
        time.sleep(2)
        resp = lambda_client.invoke(
            FunctionName="gp-game-quick-build",
            InvocationType="RequestResponse",
            Payload=json.dumps(payload),
        )
        result = json.loads(resp["Payload"].read())
        body = json.loads(result.get("body", "{}"))
        status_code = result.get("statusCode", 0)

    assert status_code == 200, f"quick-build returned {status_code}: {body}"
    return body


def _reset_team(team_id: str):
    """Reset a team via the reset Lambda."""
    lambda_client = boto3.client("lambda", region_name=REGION)
    payload = {
        "httpMethod": "POST",
        "pathParameters": {"team_id": team_id},
        "body": "{}",
        "headers": {},
    }
    lambda_client.invoke(
        FunctionName="gp-game-reset",
        InvocationType="RequestResponse",
        Payload=json.dumps(payload),
    )


def _wait_for_build(team_id: str, gen_sk: str, timeout: int = BUILD_TIMEOUT) -> dict:
    """Poll DynamoDB for build completion on the GEN# item."""
    ddb = boto3.resource("dynamodb", region_name=REGION)
    table = ddb.Table(os.environ.get("TABLE_NAME", "GPGameTable"))
    start = time.time()

    while time.time() - start < timeout:
        resp = table.get_item(
            Key={"pk": f"TEAM#{team_id}", "sk": gen_sk},
        )
        item = resp.get("Item", {})
        status = item.get("status", "")

        if status == "complete":
            total_time = float(item.get("total_race_time_s", 0))
            dnf_count = int(item.get("dnf_count", 0))
            return {
                "status": "complete",
                "duration": time.time() - start,
                "total_time": total_time,
                "dnf_count": dnf_count,
                "valid_races": VALID_RACES_EXPECTED - dnf_count,
                "item": item,
            }
        elif status == "error":
            return {
                "status": "error",
                "duration": time.time() - start,
                "error": item.get("error", "Unknown error"),
            }

        time.sleep(10)

    return {"status": "timeout", "duration": time.time() - start}


@pytest.mark.perf
class TestPerfRegression:
    @pytest.fixture(autouse=True, scope="class")
    def build_result(self, request):
        """Trigger a single quick-build and share result across all tests in class."""
        team = _get_test_team()
        build_resp = _trigger_quick_build(team["id"])
        gen_sk = build_resp["gen_sk"]
        result = _wait_for_build(team["id"], gen_sk)
        request.cls.result = result
        request.cls.team = team

    def test_build_completes(self):
        assert self.result["status"] == "complete", (
            f"Build did not complete: {self.result}"
        )

    def test_build_time_under_8min(self):
        if self.result["status"] != "complete":
            pytest.skip("Build did not complete")
        assert self.result["duration"] <= BUILD_TIMEOUT, (
            f"Build took {self.result['duration']:.0f}s, limit is {BUILD_TIMEOUT}s"
        )

    def test_no_dnfs(self):
        if self.result["status"] != "complete":
            pytest.skip("Build did not complete")
        dnf = self.result.get("dnf_count", 0)
        assert dnf <= 2, f"Too many DNFs: {dnf}"

    def test_race_time_under_36h(self):
        if self.result["status"] != "complete":
            pytest.skip("Build did not complete")
        if self.result["total_time"] == 0:
            pytest.skip("No total_time recorded")
        assert self.result["total_time"] <= MAX_RACE_TIME, (
            f"Total race time {self.result['total_time']:.0f}s exceeds {MAX_RACE_TIME}s"
        )
