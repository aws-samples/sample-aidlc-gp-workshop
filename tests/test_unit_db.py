"""Unit tests for DDB helper functions using mocked DynamoDB."""

import json
import os
import sys
from decimal import Decimal


# Do NOT set TABLE_NAME at module level — it pollutes other test modules.
# Unit tests here only test DecimalEncoder which doesn't hit DynamoDB.

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lambda"))

from shared.db import DecimalEncoder


class TestDecimalEncoder:
    def test_decimal_int(self):
        result = json.dumps({"val": Decimal("42")}, cls=DecimalEncoder)
        assert json.loads(result) == {"val": 42}

    def test_decimal_float(self):
        result = json.dumps({"val": Decimal("3.14")}, cls=DecimalEncoder)
        parsed = json.loads(result)
        assert abs(parsed["val"] - 3.14) < 0.001

    def test_decimal_zero(self):
        result = json.dumps({"val": Decimal("0")}, cls=DecimalEncoder)
        assert json.loads(result) == {"val": 0}

    def test_non_decimal_fallback(self):
        """Non-serializable types should fall back to str."""
        result = json.dumps({"val": set()}, cls=DecimalEncoder)
        assert json.loads(result) == {"val": "set()"}

    def test_mixed_types(self):
        data = {
            "count": Decimal("10"),
            "rate": Decimal("0.05"),
            "name": "test",
            "active": True,
        }
        result = json.dumps(data, cls=DecimalEncoder)
        parsed = json.loads(result)
        assert parsed["count"] == 10
        assert abs(parsed["rate"] - 0.05) < 0.001
        assert parsed["name"] == "test"
        assert parsed["active"] is True
