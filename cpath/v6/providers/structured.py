"""Validate structured replies locally, including a fail-closed dependency-free subset."""
from __future__ import annotations

import json
import math
import re
from typing import Any


class InvalidOutput(ValueError):
    pass


_META = {"$defs", "$id", "$schema", "title", "description", "default", "examples", "discriminator"}
_KEYS = _META | {"$ref", "type", "properties", "required", "additionalProperties", "items", "prefixItems",
                 "anyOf", "oneOf", "allOf", "enum", "const", "minItems", "maxItems", "minLength", "maxLength",
                 "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "pattern"}
_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


def _ref(root: dict, path: str):
    if not path.startswith("#/"):
        raise ValueError("only local JSON Schema references are supported")
    node = root
    for part in path[2:].split("/"):
        node = node[part.replace("~1", "/").replace("~0", "~")]
    return node


def _check_fallback(schema, root: dict) -> None:
    if isinstance(schema, bool):
        return
    if not isinstance(schema, dict) or schema.keys() - _KEYS:
        raise ValueError("unsupported JSON Schema keyword without jsonschema")
    if "$ref" in schema:
        _ref(root, schema["$ref"])
    for key in ("$defs", "properties"):
        for sub in schema.get(key, {}).values():
            _check_fallback(sub, root)
    for key in ("anyOf", "oneOf", "allOf", "prefixItems"):
        for sub in schema.get(key, []):
            _check_fallback(sub, root)
    for key in ("items", "additionalProperties"):
        if key in schema:
            _check_fallback(schema[key], root)


def _types(value, kinds) -> bool:
    for kind in ([kinds] if isinstance(kinds, str) else kinds):
        if kind == "number" and type(value) in {int, float}:
            return True
        if kind == "integer" and (type(value) is int or type(value) is float and value.is_integer()):
            return True
        if kind in _TYPES and type(value) is _TYPES[kind]:
            return True
    return False


def _equal(left, right) -> bool:
    if isinstance(left, bool) != isinstance(right, bool):
        return False
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(_equal(a, b) for a, b in zip(left, right))
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_equal(left[k], right[k]) for k in left)
    return left == right


def _matches(value, schema, root: dict, depth: int = 0) -> bool:
    if depth > 128:
        raise ValueError("JSON Schema recursion limit exceeded")
    if isinstance(schema, bool):
        return schema

    def test(item, subschema):
        return _matches(item, subschema, root, depth + 1)

    if "$ref" in schema and not test(value, _ref(root, schema["$ref"])):
        return False
    if "type" in schema and not _types(value, schema["type"]):
        return False
    if "const" in schema and not _equal(value, schema["const"]):
        return False
    if "enum" in schema and not any(_equal(value, choice) for choice in schema["enum"]):
        return False
    for key in ("allOf", "anyOf", "oneOf"):
        if key in schema:
            hits = sum(test(value, sub) for sub in schema[key])
            if not {"allOf": hits == len(schema[key]), "anyOf": hits > 0, "oneOf": hits == 1}[key]:
                return False
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        return set(schema.get("required", ())) <= value.keys() and all(
            test(item, properties.get(key, schema.get("additionalProperties", True))) for key, item in value.items())
    if isinstance(value, list):
        prefix = schema.get("prefixItems", [])
        return schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", math.inf) and all(
            test(item, prefix[i] if i < len(prefix) else schema.get("items", True)) for i, item in enumerate(value))
    if isinstance(value, str):
        return schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", math.inf) and (
            "pattern" not in schema or re.search(schema["pattern"], value) is not None)
    if type(value) in {int, float}:
        return (schema.get("minimum", -math.inf) <= value <= schema.get("maximum", math.inf)
                and schema.get("exclusiveMinimum", -math.inf) < value < schema.get("exclusiveMaximum", math.inf))
    return True


def _check_refs(node, root: dict) -> None:
    # Disallow remote retrieval, even when jsonschema is installed.
    if isinstance(node, dict):
        for keyword in ("$ref", "$dynamicRef", "$recursiveRef"):
            if keyword in node:
                _ref(root, node[keyword])
        for item in node.values():
            _check_refs(item, root)
    elif isinstance(node, list):
        for item in node:
            _check_refs(item, root)


def validator(schema: dict):
    _check_refs(schema, schema)
    try:
        from jsonschema import validators
        from referencing import Registry
    except ImportError:
        _check_fallback(schema, schema)

        def validate(value):
            if not _matches(value, schema, schema):
                raise InvalidOutput("reply does not match the JSON schema")

        return validate
    cls = validators.validator_for(schema)
    cls.check_schema(schema)
    instance = cls(schema, registry=Registry())

    def validate(value):
        error = next(instance.iter_errors(value), None)
        if error is not None:
            # The validator's raw message can include the model's text verbatim.
            path = "/".join(map(str, error.absolute_schema_path))
            raise InvalidOutput(f"schema validation failed at {path or '/'}")

    return validate


def _pairs(items):
    result = dict(items)
    if len(result) != len(items):
        raise InvalidOutput("JSON reply contains a duplicate property")
    return result


def _constant(_value):
    raise InvalidOutput("JSON reply contains a non-finite number")


def parse(text: str, validate) -> dict:
    try:
        data = json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant)
        json.dumps(data, allow_nan=False)
    except (json.JSONDecodeError, RecursionError):
        raise InvalidOutput("reply is not valid JSON") from None
    except ValueError as exc:
        if isinstance(exc, InvalidOutput):
            raise
        raise InvalidOutput("JSON reply contains a non-finite or unsupported value") from None
    if not isinstance(data, dict):
        raise InvalidOutput("reply must be a JSON object")
    validate(data)
    return data
