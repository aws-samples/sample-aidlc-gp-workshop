"""Functional tests against the deployed API.

These hit the real HTTP API endpoints with SigV4-signed requests.
Requires the stack to be deployed and AWS credentials available.
Skip with: pytest -m "not functional"
"""

import json
import os

import pytest

pytestmark = pytest.mark.functional

REGION = os.environ.get("AWS_DEFAULT_REGION", "us-west-2")


def _sigv4_get(url: str, timeout: int = 10) -> tuple[int, dict | list]:
    """Make a SigV4-signed GET request to an API Gateway endpoint."""
    from botocore.auth import SigV4Auth
    from botocore.awsrequest import AWSRequest
    from botocore.httpsession import URLLib3Session
    import boto3

    session = boto3.Session()
    creds = session.get_credentials().get_frozen_credentials()

    request = AWSRequest(method="GET", url=url)
    SigV4Auth(creds, "execute-api", REGION).add_auth(request)

    http = URLLib3Session()
    resp = http.send(request.prepare())
    body = json.loads(resp.content) if resp.content else {}
    return resp.status_code, body


class TestTeamsEndpoint:
    def test_returns_10_teams(self, api_url):
        status, body = _sigv4_get(f"{api_url}/teams")
        assert status == 200
        assert isinstance(body, list)
        assert len(body) == 13

    def test_team_structure(self, api_url):
        status, body = _sigv4_get(f"{api_url}/teams")
        assert status == 200
        team = body[0]
        assert "team_id" in team
        assert "team_name" in team
        assert "phase" in team
        assert "member_count" in team
        assert isinstance(team["member_count"], int)

    def test_teams_sorted_by_name(self, api_url):
        status, body = _sigv4_get(f"{api_url}/teams")
        assert status == 200
        names = [t["team_name"] for t in body]
        assert names == sorted(names)

    def test_known_teams_present(self, api_url):
        status, body = _sigv4_get(f"{api_url}/teams")
        ids = {t["team_id"] for t in body}
        for expected in ["hallucination", "token-limit", "context-window", "guardrails", "rag"]:
            assert expected in ids, f"{expected} not found in teams"


class TestPollEndpoint:
    def test_poll_valid_team(self, api_url):
        status, body = _sigv4_get(f"{api_url}/teams/hallucination/messages")
        assert status == 200
        assert "messages" in body
        assert "lock" in body
        assert "queue" in body
        assert "phase" in body
        assert "prd_sections_complete" in body

    def test_poll_nonexistent_team(self, api_url):
        status, body = _sigv4_get(f"{api_url}/teams/nonexistent-xyz/messages")
        assert status == 404

    def test_poll_with_since_cursor(self, api_url):
        status, body = _sigv4_get(
            f"{api_url}/teams/hallucination/messages?since=MSG%232000-01-01T00%3A00%3A00.000000%230000"
        )
        assert status == 200
        assert isinstance(body["messages"], list)

    def test_poll_returns_numeric_prd(self, api_url):
        status, body = _sigv4_get(f"{api_url}/teams/hallucination/messages")
        assert status == 200
        assert isinstance(body["prd_sections_complete"], int)

    def test_phase_is_string(self, api_url):
        status, body = _sigv4_get(f"{api_url}/teams/hallucination/messages")
        assert status == 200
        assert isinstance(body["phase"], str)
        assert body["phase"] in ("formation_lap", "design", "build", "finish_line")
