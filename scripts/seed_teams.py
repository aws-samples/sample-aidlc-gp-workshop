"""Seed the GPGameTable with 13 pre-created team META items."""

import argparse
import os
import secrets
import uuid
import boto3

TABLE_NAME = os.environ.get("TABLE_NAME", "GPGameTable")
REGION = os.environ.get("AWS_DEFAULT_REGION", "us-west-2")

TEAMS = [
    ("hallucination", "Hallucination Racing"),
    ("context-window", "Context Window Motorsport"),
    ("token-limit", "Token Limit Motorsport"),
    ("guardrails", "Guardrails Racing"),
    ("fine-tuned", "Fine-Tuned Motors"),
    ("zero-shot", "Zero Shot Racing"),
    ("chain-of-thought", "Chain of Thought Engineering"),
    ("temperature", "High Temperature Racing"),
    ("prompt-injection", "Prompt Injection Racing"),
    ("rag", "RAG Motorsport"),
    ("embeddings", "Embeddings Engineering"),
    ("attention", "Attention Head Racing"),
    ("latent-space", "Latent Space Motors"),
]


def generate_session_id(team_id: str) -> str:
    """AgentCore requires session IDs of 33+ characters."""
    return f"team-principal-session-{team_id}-{uuid.uuid4().hex}"


def seed(profile: str | None = None):
    session = boto3.Session(profile_name=profile) if profile else boto3.Session()
    dynamodb = session.resource("dynamodb", region_name=REGION)
    table = dynamodb.Table(TABLE_NAME)

    for team_id, team_name in TEAMS:
        session_id = generate_session_id(team_id)
        item = {
            "pk": f"TEAM#{team_id}",
            "sk": "META",
            "team_id": team_id,
            "team_name": team_name,
            "phase": "formation_lap",
            "prd_sections_complete": 0,
            "agentcore_session_id": session_id,
            "welcome_triggered": False,
            "token_budget": 50000,
            "prd_locked": False,
            "team_secret": secrets.token_hex(16),
        }
        try:
            table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(pk)",
            )
            print(f"Seeded: {team_name} ({team_id}) session={session_id[:40]}...")
        except dynamodb.meta.client.exceptions.ConditionalCheckFailedException:
            print(f"Exists: {team_name} ({team_id}) — skipped")

    print(f"\nDone. {len(TEAMS)} teams seeded in {TABLE_NAME}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", help="AWS profile name")
    args = parser.parse_args()
    seed(profile=args.profile)
