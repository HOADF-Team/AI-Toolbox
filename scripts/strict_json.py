"""Strict JSON decoding for security-sensitive inputs.

Rejects ambiguous object members and non-standard numeric constants.
"""
from __future__ import annotations

import json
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


def loads_strict(value: str) -> Any:
    """Decode RFC 8259 JSON, rejecting duplicate keys at every nesting level."""
    try:
        return json.loads(value, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except StrictJSONError:
        raise
    except (json.JSONDecodeError, TypeError) as exc:
        raise StrictJSONError("invalid_json") from exc
