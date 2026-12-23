"""Strict JSON decoding for direct provider responses."""

import json

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from referencing import Registry
from referencing.exceptions import Unresolvable


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON constant: {value}")


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON member")
        result[key] = value
    return result


def load_strict_json(value: str | bytearray) -> object:
    return json.loads(
        value, parse_constant=_reject_json_constant, object_pairs_hook=_unique_json_object,
    )


def matches_schema(value: dict, schema: dict) -> bool:
    # Use an empty registry so schema references cannot initiate network requests.
    try:
        Draft202012Validator.check_schema(schema)
        return Draft202012Validator(schema, registry=Registry()).is_valid(value)
    except (SchemaError, Unresolvable, RecursionError):
        return False
