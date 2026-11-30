from __future__ import annotations

import sys
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from strict_json import StrictJSONError, loads_strict  # noqa: E402


class StrictJSONTests(unittest.TestCase):
    def test_valid_nested_json_is_preserved(self) -> None:
        self.assertEqual(loads_strict('{"items":[1,true,null,{"name":"ok"}]}'),
                         {"items": [1, True, None, {"name": "ok"}]})

    def test_duplicate_top_level_key_is_rejected(self) -> None:
        with self.assertRaisesRegex(StrictJSONError, "duplicate_json_object_key"):
            loads_strict('{"role":"user","role":"admin"}')

    def test_duplicate_nested_key_is_rejected(self) -> None:
        with self.assertRaisesRegex(StrictJSONError, "duplicate_json_object_key"):
            loads_strict('{"outer":{"policy":1,"policy":2}}')

    def test_non_standard_numeric_constants_are_rejected(self) -> None:
        for value in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(value=value):
                with self.assertRaisesRegex(StrictJSONError, "non_standard_json_constant"):
                    loads_strict('{"value":' + value + '}')

    def test_float_overflow_is_rejected(self) -> None:
        for value in ("1e999", "-1e999", "1.0e9999"):
            with self.subTest(value=value):
                with self.assertRaisesRegex(StrictJSONError, "non_finite_json_number"):
                    loads_strict('{"value":' + value + '}')

    def test_large_finite_float_is_accepted(self) -> None:
        self.assertEqual(loads_strict('{"value":1e300}'), {"value": 1e300})

    def test_float_underflow_is_rejected(self) -> None:
        for value in ("1e-9999", "-1e-9999", "0.0001e-9999"):
            with self.subTest(value=value):
                with self.assertRaisesRegex(StrictJSONError, "underflow_json_number"):
                    loads_strict('{"value":' + value + '}')

    def test_exact_zero_with_large_exponent_is_accepted(self) -> None:
        self.assertEqual(loads_strict('{"value":0e-9999}'), {"value": 0.0})
        self.assertEqual(loads_strict('{"value":-0.0}'), {"value": -0.0})

    def test_oversized_integer_is_normalized(self) -> None:
        value = "9" * 5000
        with self.assertRaisesRegex(StrictJSONError, "invalid_json_integer"):
            loads_strict('{"value":' + value + '}')

    def test_recursion_error_is_normalized(self) -> None:
        with patch("strict_json.json.loads", side_effect=RecursionError("too deep")):
            with self.assertRaisesRegex(StrictJSONError, "json_nesting_too_deep"):
                loads_strict("{}")

    def test_invalid_json_is_normalized(self) -> None:
        with self.assertRaisesRegex(StrictJSONError, "invalid_json"):
            loads_strict('{"unterminated":')


if __name__ == "__main__":
    unittest.main()
