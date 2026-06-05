"""Seed the GPGameTable with pre-created team META items.

The number of teams to seed is configurable via --num-teams (default 10, max 50).
The first 13 entries are the original named teams and must keep their order, so
that the default slice and any code referencing specific team IDs stay valid.
"""

import argparse
import os
import secrets
import uuid
import boto3

TABLE_NAME = os.environ.get("TABLE_NAME", "GPGameTable")
REGION = os.environ.get("AWS_DEFAULT_REGION", "us-west-2")

DEFAULT_TEAMS = 10
MAX_TEAMS = 50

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
    ("backprop", "Backprop Racing"),
    ("softmax", "Softmax Speedsters"),
    ("dropout", "Dropout Dynamics"),
    ("batch-norm", "Batch Norm Bolides"),
    ("relu", "ReLU Racing"),
    ("transformer", "Transformer Team"),
    ("diffusion", "Diffusion Drive"),
    ("reinforcement", "Reinforcement Racers"),
    ("convolutional", "Convolutional Cruisers"),
    ("overfitting", "Overfitting Outlaws"),
    ("regularization", "Regularization Racing"),
    ("gradient", "Gradient Descent GP"),
    ("tokenizer", "Tokenizer Torque"),
    ("few-shot", "Few Shot Flyers"),
    ("vector-store", "Vector Store Velocity"),
    ("beam-search", "Beam Search Bandits"),
    ("multimodal", "Multimodal Motors"),
    ("encoder", "Encoder Express"),
    ("decoder", "Decoder Drive"),
    ("cross-entropy", "Cross-Entropy Crew"),
    ("inference", "Inference Inferno"),
    ("quantization", "Quantization Quick"),
    ("pruning", "Pruning Pit Stop"),
    ("distillation", "Distillation Drift"),
    ("hyperparameter", "Hyperparameter Hunters"),
    ("epoch", "Epoch Elite"),
    ("loss-function", "Loss Function Lightning"),
    ("neural-net", "Neural Net Nitro"),
    ("perceptron", "Perceptron Pursuit"),
    ("activation", "Activation Adrenaline"),
    ("weight-init", "Weight Init Wheels"),
    ("data-augment", "Data Augmentation Dash"),
    ("semantic-search", "Semantic Search Sprint"),
    ("vector-embed", "Vector Embedding Velocity"),
    ("llm-ops", "LLM Ops League"),
    ("context-cache", "Context Cache Combustion"),
    ("agentic", "Agentic Acceleration"),
]


def generate_session_id(team_id: str) -> str:
    """AgentCore requires session IDs of 33+ characters."""
    return f"team-principal-session-{team_id}-{uuid.uuid4().hex}"


def seed(profile: str | None = None, num_teams: int = DEFAULT_TEAMS):
    teams_to_seed = TEAMS[:num_teams]
    session = boto3.Session(profile_name=profile) if profile else boto3.Session()
    dynamodb = session.resource("dynamodb", region_name=REGION)
    table = dynamodb.Table(TABLE_NAME)

    for team_id, team_name in teams_to_seed:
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

    print(f"\nDone. {len(teams_to_seed)} teams seeded in {TABLE_NAME}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", help="AWS profile name")
    parser.add_argument(
        "--num-teams",
        type=int,
        default=DEFAULT_TEAMS,
        help=f"Number of teams to seed (1-{MAX_TEAMS}, default {DEFAULT_TEAMS})",
    )
    args = parser.parse_args()

    if not 1 <= args.num_teams <= MAX_TEAMS:
        parser.error(f"--num-teams must be between 1 and {MAX_TEAMS}, got {args.num_teams}")

    seed(profile=args.profile, num_teams=args.num_teams)
