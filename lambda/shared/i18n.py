"""Backend i18n — extract locale from request, translate strings."""

from __future__ import annotations

SUPPORTED_LOCALES = ("en", "ko", "ja", "zh")
DEFAULT_LOCALE = "en"


def get_locale(event: dict) -> str:
    """Extract locale from Accept-Language header or query params.

    Priority: ?lang= query param > Accept-Language header > default 'en'.
    """
    # Check query params first
    qs = event.get("queryStringParameters") or {}
    lang = qs.get("lang", "")
    if lang in SUPPORTED_LOCALES:
        return lang

    # Check Accept-Language header
    headers = event.get("headers") or {}
    accept = headers.get("accept-language") or headers.get("Accept-Language") or ""
    for part in accept.split(","):
        code = part.strip().split(";")[0].split("-")[0].strip().lower()
        if code in SUPPORTED_LOCALES:
            return code

    return DEFAULT_LOCALE


def get_locale_from_body(body: dict) -> str:
    """Extract locale from POST body (for stream endpoints)."""
    lang = body.get("locale", "")
    if lang in SUPPORTED_LOCALES:
        return lang
    return DEFAULT_LOCALE
