"""CDK context helpers — CloudFront distribution suffix resolution."""
from __future__ import annotations


def resolve_cf_suffix(context_get) -> str:
    """Return cf_distribution_suffix from CDK context, or empty string."""
    return context_get("cf_distribution_suffix") or ""
