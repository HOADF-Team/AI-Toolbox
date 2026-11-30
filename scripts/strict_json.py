"""Strict JSON decoding for security-sensitive inputs.

Rejects ambiguous object members and non-standard numeric constants.
"""
from __future__ import annotations

import json
import math
from typing import Any


class StrictJSONError(ValueError):
    """Raised when JSON contains ambiguous or non-standard values."""


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise StrictJSONError("duplicate_json_object_key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise StrictJSONError("non_standard_json_constant")


def _finite_float(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed):
        raise StrictJSONError("non_finite_json_number")
    mantissa = value.lower().split("e", 1)[0]
    if parsed == 0.0 and any(digit in "123456789" for digit in mantissa):
        raise StrictJSONError("underflow_json_number")
    return parsed


def _parse_integer(value: str) -> int:
    try:
        return int(value)
    except ValueError as exc:
        raise StrictJSONError("invalid_json_integer") from exc


def loads_strict(value: str) -> Any:
    """Decode RFC 8259 JSON, rejecting duplicate keys and non-finite numbers."""
    try:
        return json.loads(
            value,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
            parse_float=_finite_float,
            parse_int=_parse_integer,
        )
    except StrictJSONError:
        raise
    except RecursionError as exc:
        raise StrictJSONError("json_nesting_too_deep") from exc
    except (json.JSONDecodeError, TypeError) as exc:
        raise StrictJSONError("invalid_json") from exc
