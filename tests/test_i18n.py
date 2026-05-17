"""Tests for backend i18n module."""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lambda"))

from shared.i18n import get_locale, get_locale_from_body, SUPPORTED_LOCALES
from shared.strings import t, _STRINGS


class TestGetLocale:
    def test_default_locale_is_english(self):
        assert get_locale({}) == "en"

    def test_accept_language_korean(self):
        event = {"headers": {"accept-language": "ko-KR,ko;q=0.9,en-US;q=0.8"}}
        assert get_locale(event) == "ko"

    def test_accept_language_japanese(self):
        event = {"headers": {"accept-language": "ja,en;q=0.5"}}
        assert get_locale(event) == "ja"

    def test_accept_language_chinese(self):
        event = {"headers": {"accept-language": "zh-CN,zh;q=0.9,en;q=0.8"}}
        assert get_locale(event) == "zh"

    def test_accept_language_english(self):
        event = {"headers": {"accept-language": "en-US,en;q=0.9"}}
        assert get_locale(event) == "en"

    def test_accept_language_unsupported_falls_back(self):
        event = {"headers": {"accept-language": "fr-FR,fr;q=0.9"}}
        assert get_locale(event) == "en"

    def test_query_param_overrides_header(self):
        event = {
            "headers": {"accept-language": "en-US"},
            "queryStringParameters": {"lang": "ko"},
        }
        assert get_locale(event) == "ko"

    def test_query_param_invalid_ignored(self):
        event = {"queryStringParameters": {"lang": "zz"}}
        assert get_locale(event) == "en"

    def test_case_insensitive_header_key(self):
        event = {"headers": {"Accept-Language": "ja"}}
        assert get_locale(event) == "ja"

    def test_none_headers(self):
        event = {"headers": None, "queryStringParameters": None}
        assert get_locale(event) == "en"


class TestGetLocaleFromBody:
    def test_default(self):
        assert get_locale_from_body({}) == "en"

    def test_korean(self):
        assert get_locale_from_body({"locale": "ko"}) == "ko"

    def test_japanese(self):
        assert get_locale_from_body({"locale": "ja"}) == "ja"

    def test_chinese(self):
        assert get_locale_from_body({"locale": "zh"}) == "zh"

    def test_unsupported(self):
        assert get_locale_from_body({"locale": "zz"}) == "en"


class TestTranslation:
    def test_english_default(self):
        result = t("team_not_found", "en", team_id="test-team")
        assert result == "Team 'test-team' not found"

    def test_korean(self):
        result = t("team_not_found", "ko", team_id="test-team")
        assert "test-team" in result
        assert "찾을 수 없습니다" in result

    def test_japanese(self):
        result = t("team_not_found", "ja", team_id="test-team")
        assert "test-team" in result
        assert "見つかりません" in result

    def test_chinese(self):
        result = t("team_not_found", "zh", team_id="test-team")
        assert "test-team" in result
        assert "未找到" in result

    def test_fallback_to_english(self):
        result = t("team_not_found", "zz", team_id="test-team")
        assert result == "Team 'test-team' not found"

    def test_missing_key_returns_key(self):
        assert t("nonexistent_key", "en") == "nonexistent_key"

    def test_welcome_message_with_interpolation(self):
        result = t("welcome_message", "en", team_name="Alpha")
        assert "Team Alpha" in result
        assert "AI Innovation Grand Prix" in result

    def test_all_keys_have_all_locales(self):
        """Every string key must have en, ko, and ja translations."""
        for key, translations in _STRINGS.items():
            for locale in SUPPORTED_LOCALES:
                assert locale in translations, f"Missing {locale} translation for key '{key}'"
                assert translations[locale], f"Empty {locale} translation for key '{key}'"

    def test_no_empty_translations(self):
        """No translation value should be empty."""
        for key, translations in _STRINGS.items():
            for locale, value in translations.items():
                assert value.strip(), f"Empty translation: key='{key}', locale='{locale}'"

    def test_interpolation_placeholders_consistent(self):
        """If English has {var}, ko and ja should too."""
        import re
        for key, translations in _STRINGS.items():
            en_text = translations.get("en", "")
            en_vars = set(re.findall(r"\{(\w+)\}", en_text))
            for locale in ("ko", "ja", "zh"):
                loc_text = translations.get(locale, "")
                loc_vars = set(re.findall(r"\{(\w+)\}", loc_text))
                assert en_vars == loc_vars, (
                    f"Placeholder mismatch for key='{key}': "
                    f"en={en_vars}, {locale}={loc_vars}"
                )
