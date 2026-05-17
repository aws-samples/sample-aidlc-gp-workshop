"""Resolve AgentCore runtime ARNs and emit `export VAR=arn` lines.

Prefers the new `@aws/agentcore` CLI's local project state (read from
`agentcore status --type agent --json`), then falls back to the live
AWS deployment via `bedrock-agentcore-control:list-agent-runtimes`
when an ARN is missing or the local state reports `local-only`.

Existing env vars take precedence over both sources — this lets a
caller override resolution by exporting `*_RUNTIME_ARN` before the
script runs.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from typing import Iterable

# Map agentcore agent name → expected env var name + AWS runtime name.
_AGENTS: dict[str, dict[str, str]] = {
    "design_lead":    {"env": "DESIGN_LEAD_RUNTIME_ARN",    "aws_name": "gpworkshop_design_lead"},
    "race_engineer":  {"env": "RACE_ENGINEER_RUNTIME_ARN",  "aws_name": "gpworkshop_race_engineer"},
    "build_insights": {"env": "BUILD_INSIGHTS_RUNTIME_ARN", "aws_name": "gpworkshop_build_insights"},
}


def _strip_ansi(s: str) -> str:
    return re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", s)


def _extract_first_json_object(s: str) -> str | None:
    """Return the first balanced {...} object as a string, or None."""
    s = _strip_ansi(s)
    start = s.find("{")
    if start < 0:
        return None
    depth = 0
    for i, ch in enumerate(s[start:], start=start):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return s[start:i + 1]
    return None


def parse_agentcore_status(raw: str) -> dict[str, str]:
    """Parse `agentcore status --type agent --json` output.

    Returns {agent_name: arn} for resources that have an ARN. Resources
    in `local-only` (or any other) state without an ARN are omitted.
    """
    obj_str = _extract_first_json_object(raw)
    if not obj_str:
        return {}
    try:
        status = json.loads(obj_str)
    except json.JSONDecodeError:
        return {}
    out: dict[str, str] = {}
    for r in status.get("resources") or status.get("agents") or []:
        name = r.get("name") or r.get("runtimeName")
        arn = (
            r.get("agentRuntimeArn")
            or r.get("runtimeArn")
            or r.get("arn")
            or r.get("identifier")
            or (r.get("runtime") or {}).get("arn")
        )
        if name and arn:
            out[name] = arn
    return out


def fetch_aws_runtime_arns(region: str = "us-west-2") -> dict[str, str]:
    """Query AWS for live agent runtime ARNs.

    Uses the AWS CLI (already a hard dependency of the deploy scripts)
    so we don't pull in boto3. Returns {runtime_name: arn}; empty dict
    on any error so callers can degrade gracefully.
    """
    try:
        result = subprocess.run(
            [
                "aws", "bedrock-agentcore-control", "list-agent-runtimes",
                "--region", region,
                "--query", "agentRuntimes[].[agentRuntimeName,agentRuntimeArn]",
                "--output", "json",
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError):
        return {}
    try:
        rows = json.loads(result.stdout)
    except json.JSONDecodeError:
        return {}
    return {name: arn for name, arn in rows if name and arn}


def resolve(
    agentcore_status_raw: str,
    aws_runtime_arns: dict[str, str],
    existing_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Return {env_var_name: arn} for the three expected agents.

    Resolution order per agent:
      1. Existing env var (if non-empty)
      2. agentcore status output
      3. AWS list-agent-runtimes
    Agents with no ARN found are omitted.
    """
    existing_env = existing_env or {}
    status_arns = parse_agentcore_status(agentcore_status_raw)
    out: dict[str, str] = {}
    for agent_key, info in _AGENTS.items():
        env_name = info["env"]
        aws_name = info["aws_name"]
        existing = existing_env.get(env_name, "")
        if existing:
            out[env_name] = existing
            continue
        if status_arns.get(agent_key):
            out[env_name] = status_arns[agent_key]
            continue
        if aws_runtime_arns.get(aws_name):
            out[env_name] = aws_runtime_arns[aws_name]
    return out


def format_export_lines(resolved: dict[str, str]) -> Iterable[str]:
    for env_name, arn in resolved.items():
        yield f"export {env_name}={arn}"


def main() -> int:
    raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    aws_arns = fetch_aws_runtime_arns(region=os.environ.get("AWS_REGION", "us-west-2"))
    resolved = resolve(raw, aws_arns, existing_env=dict(os.environ))
    for line in format_export_lines(resolved):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
