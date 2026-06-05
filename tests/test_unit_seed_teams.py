"""Unit tests for scripts/seed_teams.py — team list and --num-teams selection."""

import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

import seed_teams  # noqa: E402

# The original 13 teams must remain the first 13, in order, so that existing
# tests referencing specific team IDs (and the default-10 slice) stay valid.
ORIGINAL_13 = [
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


class TestTeamList:
    def test_has_50_teams(self):
        assert len(seed_teams.TEAMS) == 50

    def test_ids_are_unique(self):
        ids = [tid for tid, _ in seed_teams.TEAMS]
        assert len(ids) == len(set(ids))

    def test_names_are_unique(self):
        names = [name for _, name in seed_teams.TEAMS]
        assert len(names) == len(set(names))

    def test_first_13_preserved(self):
        assert seed_teams.TEAMS[:13] == ORIGINAL_13

    def test_default_and_max_constants(self):
        assert seed_teams.DEFAULT_TEAMS == 10
        assert seed_teams.MAX_TEAMS == 50


def _patched_seed(num_teams):
    """Run seed() against a mocked DynamoDB table; return the mock table."""
    table = MagicMock()
    resource = MagicMock()
    resource.Table.return_value = table
    # Provide the exceptions namespace used by seed()'s except clause.
    resource.meta.client.exceptions.ConditionalCheckFailedException = type(
        "ConditionalCheckFailedException", (Exception,), {}
    )
    session = MagicMock()
    session.resource.return_value = resource
    with patch.object(seed_teams.boto3, "Session", return_value=session):
        seed_teams.seed(num_teams=num_teams)
    return table


class TestSeedSlicing:
    @pytest.mark.parametrize("n", [1, 3, 10, 50])
    def test_seeds_exactly_n_teams(self, n):
        table = _patched_seed(n)
        assert table.put_item.call_count == n

    def test_seeds_the_first_n_in_order(self):
        table = _patched_seed(4)
        seeded_ids = [
            call.kwargs["Item"]["team_id"] for call in table.put_item.call_args_list
        ]
        assert seeded_ids == [tid for tid, _ in seed_teams.TEAMS[:4]]


class TestCliValidation:
    def _run_cli(self, num):
        return subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "scripts" / "seed_teams.py"),
             "--num-teams", str(num)],
            capture_output=True,
            text=True,
        )

    @pytest.mark.parametrize("bad", ["0", "51", "-1"])
    def test_rejects_out_of_range(self, bad):
        # argparse error exits 2 before any AWS call (no creds needed).
        result = self._run_cli(bad)
        assert result.returncode == 2
        assert "num-teams" in (result.stderr + result.stdout)

    def test_rejects_non_integer(self):
        result = self._run_cli("abc")
        assert result.returncode == 2
