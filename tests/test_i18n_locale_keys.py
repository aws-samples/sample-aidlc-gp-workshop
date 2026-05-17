"""Verify all frontend locale JSON files have consistent key structures."""

import json
import re
from pathlib import Path

LOCALES_DIR = Path(__file__).resolve().parent.parent / "frontend" / "src" / "locales"
LOCALES = ["en", "ko", "ja", "zh"]
NAMESPACES = ["common", "landing", "spec", "build", "leaderboard"]


def _flatten_keys(d: dict, prefix: str = "") -> set[str]:
    """Recursively flatten a nested dict into dot-separated key paths."""
    keys = set()
    for k, v in d.items():
        full_key = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            keys.update(_flatten_keys(v, full_key))
        elif isinstance(v, list):
            keys.add(full_key)
        else:
            keys.add(full_key)
    return keys


class TestLocaleKeyConsistency:
    def test_all_locale_files_exist(self):
        for locale in LOCALES:
            for ns in NAMESPACES:
                path = LOCALES_DIR / locale / f"{ns}.json"
                assert path.exists(), f"Missing locale file: {path}"

    def test_all_locales_have_same_keys(self):
        """All locale files for a namespace must have identical key sets."""
        for ns in NAMESPACES:
            en_path = LOCALES_DIR / "en" / f"{ns}.json"
            with open(en_path) as f:
                en_keys = _flatten_keys(json.load(f))

            for locale in ("ko", "ja", "zh"):
                loc_path = LOCALES_DIR / locale / f"{ns}.json"
                with open(loc_path) as f:
                    loc_keys = _flatten_keys(json.load(f))

                missing = en_keys - loc_keys
                extra = loc_keys - en_keys
                assert not missing, f"{locale}/{ns}.json missing keys: {missing}"
                assert not extra, f"{locale}/{ns}.json has extra keys: {extra}"

    def test_no_empty_string_values(self):
        """No translation value should be an empty string."""
        for locale in LOCALES:
            for ns in NAMESPACES:
                path = LOCALES_DIR / locale / f"{ns}.json"
                with open(path) as f:
                    data = json.load(f)
                _check_no_empty(data, f"{locale}/{ns}.json")

    def test_arrays_have_same_length(self):
        """Array values must have the same number of items across locales."""
        for ns in NAMESPACES:
            en_path = LOCALES_DIR / "en" / f"{ns}.json"
            with open(en_path) as f:
                en_data = json.load(f)
            en_arrays = _find_arrays(en_data)

            for locale in ("ko", "ja", "zh"):
                loc_path = LOCALES_DIR / locale / f"{ns}.json"
                with open(loc_path) as f:
                    loc_data = json.load(f)
                loc_arrays = _find_arrays(loc_data)

                for key in en_arrays:
                    assert key in loc_arrays, f"{locale}/{ns}.json missing array key: {key}"
                    assert len(en_arrays[key]) == len(loc_arrays[key]), (
                        f"{locale}/{ns}.json array '{key}' has {len(loc_arrays[key])} items "
                        f"but English has {len(en_arrays[key])}"
                    )

    def test_interpolation_placeholders_preserved(self):
        """{{variable}} placeholders in English must appear in ko/ja."""
        for ns in NAMESPACES:
            en_path = LOCALES_DIR / "en" / f"{ns}.json"
            with open(en_path) as f:
                en_data = json.load(f)

            for locale in ("ko", "ja", "zh"):
                loc_path = LOCALES_DIR / locale / f"{ns}.json"
                with open(loc_path) as f:
                    loc_data = json.load(f)

                _check_placeholders(en_data, loc_data, f"{locale}/{ns}.json")

    def test_valid_json(self):
        """All locale files must be valid JSON."""
        for locale in LOCALES:
            for ns in NAMESPACES:
                path = LOCALES_DIR / locale / f"{ns}.json"
                with open(path) as f:
                    json.load(f)  # Will raise on invalid JSON


def _check_no_empty(data: dict, path: str, prefix: str = ""):
    for k, v in data.items():
        full = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            _check_no_empty(v, path, full)
        elif isinstance(v, str):
            assert v.strip(), f"Empty string at {path} -> {full}"
        elif isinstance(v, list):
            for i, item in enumerate(v):
                if isinstance(item, str):
                    assert item.strip(), f"Empty string at {path} -> {full}[{i}]"


def _find_arrays(data: dict, prefix: str = "") -> dict[str, list]:
    result: dict[str, list] = {}
    for k, v in data.items():
        full = f"{prefix}.{k}" if prefix else k
        if isinstance(v, list):
            result[full] = v
        elif isinstance(v, dict):
            result.update(_find_arrays(v, full))
    return result


def _check_placeholders(en: dict, loc: dict, path: str, prefix: str = ""):
    for k, v in en.items():
        full = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict) and isinstance(loc.get(k), dict):
            _check_placeholders(v, loc[k], path, full)
        elif isinstance(v, str):
            en_vars = set(re.findall(r"\{\{(\w+)\}\}", v))
            loc_val = loc.get(k, "")
            if isinstance(loc_val, str) and en_vars:
                loc_vars = set(re.findall(r"\{\{(\w+)\}\}", loc_val))
                assert en_vars == loc_vars, (
                    f"Placeholder mismatch at {path} -> {full}: "
                    f"en={en_vars}, locale={loc_vars}"
                )
