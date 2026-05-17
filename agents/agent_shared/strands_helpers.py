"""Shared Strands Agent helpers — model creation and text extraction."""

from .config import AWS_REGION


def create_strands_model():
    """Create a BedrockModel for Strands agents."""
    from strands.models import BedrockModel

    return BedrockModel(
        model_id="us.anthropic.claude-sonnet-4-6",
        region_name=AWS_REGION,
    )


def extract_strands_text(result) -> str:
    """Extract text from a Strands AgentResult."""
    if hasattr(result, "message") and result.message:
        msg = result.message
        if isinstance(msg, str):
            return msg
        if isinstance(msg, dict):
            content = msg.get("content", [])
            if isinstance(content, list):
                texts = [b["text"] for b in content if isinstance(b, dict) and "text" in b]
                if texts:
                    return "\n".join(texts)
            return str(msg)
        if isinstance(msg, list):
            texts = [b["text"] for b in msg if isinstance(b, dict) and "text" in b]
            return "\n".join(texts) if texts else str(msg)
        return str(msg)
    return str(result) if result else ""
