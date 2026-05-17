"""Build the streaming URL for a build session."""

from __future__ import annotations

import os
from urllib.parse import urlencode


def presign_stream_url(team_id: str, gen_sk: str, *, session_id: str = "", ttl: int = 900) -> str:
    """Return the streaming build URL with query params.

    The REST API Gateway handles auth via its own IAM role — no SigV4 needed.
    Returns empty string if STREAM_BUILD_URL is not configured.
    """
    base_url = os.environ.get("STREAM_BUILD_URL", "")
    if not base_url:
        return ""

    params: dict[str, str] = {"team_id": team_id, "gen_sk": gen_sk}
    if session_id:
        params["session_id"] = session_id
    return f"{base_url}?{urlencode(params)}"
