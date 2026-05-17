from .config import BEDROCK_MODEL_ID, HAIKU_MODEL_ID, AWS_REGION
from .strands_helpers import create_strands_model, extract_strands_text
from .topics import TOPIC_QUESTIONS

__all__ = [
    "BEDROCK_MODEL_ID",
    "HAIKU_MODEL_ID",
    "AWS_REGION",
    "create_strands_model",
    "extract_strands_text",
    "TOPIC_QUESTIONS",
]
