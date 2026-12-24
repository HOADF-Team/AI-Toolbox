"""Field-level validation for declared JSON handoff artifact payloads.

Only a deliberately small JSON-schema subset is supported. No Skills or models run.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from safe_archive_io import read_regular_file
from strict_json import loads_strict

_TYPES = {"object", "array", "string", "boolean", "integer", "number", "null"}
_ARTIFACT_TOKEN = re.compile(r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$")
_SCHEMA_KEYS = {"type", "enum", "items", "properties", "required"}


def _matches_type(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "null":
        return value is None
    return False


def _validate_value(value: Any, spec: dict[str, Any], path: str) -> list[str]:
    errors: list[str] = []
    expected = spec.get("type")
    if not isinstance(expected, str) or expected not in _TYPES:
        return [f"{path}:unsupported_type"]
    if not _matches_type(value, expected):
        return [f"{path}:expected_{expected}"]
    if "enum" in spec:
        enum_values = spec["enum"]
        if not isinstance(enum_values, list) or not enum_values:
            errors.append(f"{path}:invalid_enum_schema")
        elif value not in enum_values:
            errors.append(f"{path}:value_not_in_enum")
    if expected == "array" and "items" in spec:
        item_spec = spec["items"]
        if not isinstance(item_spec, dict):
            errors.append(f"{path}:invalid_items_schema")
        else:
            for index, item in enumerate(value):
                errors.extend(_validate_value(item, item_spec, f"{path}[{index}]"))
    if expected == "object":
        properties = spec.get("properties", {})
        required = spec.get("required", [])
        if (
            not isinstance(properties, dict)
            or not isinstance(required, list)
            or any(not isinstance(name, str) for name in required)
        ):
            errors.append(f"{path}:invalid_object_schema")
        else:
            for name in required:
                if name not in value:
                    errors.append(f"{path}.{name}:missing_required")
            for name, child_spec in properties.items():
                if name in value:
                    if not isinstance(child_spec, dict):
                        errors.append(f"{path}.{name}:invalid_property_schema")
                    else:
                        errors.extend(_validate_value(value[name], child_spec, f"{path}.{name}"))
    return errors

def _validate_schema_spec(spec: Any, path: str) -> list[str]:
    """Validate the supported schema subset without validating an instance."""
    if not isinstance(spec, dict):
        return [f"{path}:schema_must_be_object"]
    errors: list[str] = []
    unknown = set(spec) - _SCHEMA_KEYS
    if unknown:
        errors.append(f"{path}:unsupported_schema_keywords:{sorted(unknown)}")
    expected = spec.get("type")
    if not isinstance(expected, str) or expected not in _TYPES:
        return errors + [f"{path}:unsupported_type"]
    if "enum" in spec:
        values = spec["enum"]
        if not isinstance(values, list) or not values:
            errors.append(f"{path}:enum_must_be_nonempty_array")
        elif any(not _matches_type(value, expected) for value in values):
            errors.append(f"{path}:enum_value_type_mismatch")
        elif len(values) != len({json.dumps(value, sort_keys=True) for value in values}):
            errors.append(f"{path}:duplicate_enum_value")
    if "items" in spec:
        if expected != "array":
            errors.append(f"{path}:items_only_valid_for_array")
        errors.extend(_validate_schema_spec(spec["items"], f"{path}.items"))
    if "properties" in spec or "required" in spec:
        if expected != "object":
            errors.append(f"{path}:object_keywords_only_valid_for_object")
        properties = spec.get("properties", {})
        required = spec.get("required", [])
        if not isinstance(properties, dict):
            errors.append(f"{path}:properties_must_be_object")
        else:
            for name, child in properties.items():
                if not isinstance(name, str) or not name:
                    errors.append(f"{path}:invalid_property_name")
                errors.extend(_validate_schema_spec(child, f"{path}.properties.{name}"))
        if not isinstance(required, list) or any(not isinstance(name, str) for name in required):
            errors.append(f"{path}:required_must_be_string_array")
        elif len(required) != len(set(required)):
            errors.append(f"{path}:duplicate_required_property")
        elif isinstance(properties, dict):
            missing = sorted(set(required) - set(properties))
            if missing:
                errors.append(f"{path}:required_property_not_declared:{missing}")
    return errors

def validate_payload_schemas(catalog: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    if not isinstance(catalog, dict) or catalog.get("schema_version") != "1.0":
        return {"status": "failed", "errors": ["unsupported_payload_schema_version"]}
    catalog_id = catalog.get("catalog_id")
    if not isinstance(catalog_id, str) or not catalog_id.strip():
        errors.append("missing_catalog_id")
    entries = catalog.get("artifacts")
    if not isinstance(entries, list) or not entries:
        return {"schema_version": "1.0", "status": "failed",
                "errors": errors + ["artifacts_must_be_non_empty_array"]}
    seen: set[tuple[str, str]] = set()
    for index, entry in enumerate(entries):
        prefix = f"artifact_schema_{index}"
        if not isinstance(entry, dict):
            errors.append(f"{prefix}:must_be_object")
            continue
        artifact_type, field = entry.get("artifact_type"), entry.get("field")
        if not isinstance(artifact_type, str) or not _ARTIFACT_TOKEN.fullmatch(artifact_type):
            errors.append(f"{prefix}:invalid_artifact_type")
        if not isinstance(field, str) or not _ARTIFACT_TOKEN.fullmatch(field):
            errors.append(f"{prefix}:invalid_field")
        if isinstance(artifact_type, str) and isinstance(field, str):
            key = (artifact_type, field)
            if key in seen:
                errors.append(f"{prefix}:duplicate_field_schema")
            seen.add(key)
        if "required" in entry and not isinstance(entry["required"], bool):
            errors.append(f"{prefix}:required_must_be_boolean")
        spec = {key: value for key, value in entry.items()
                if key not in {"artifact_type", "field", "required"}}
        errors.extend(_validate_schema_spec(spec, prefix))
    return {"schema_version": "1.0", "catalog_id": catalog_id,
            "status": "passed" if not errors else "failed", "artifact_schema_count": len(entries),
            "errors": errors,
            "limitations": ["Supports only a small documented JSON Schema subset.",
                            "Schema validity does not establish semantic correctness or runtime conformance."]}

def validate_stage_payloads(
    workflow: dict[str, Any], interfaces: dict[str, Any], schemas: dict[str, Any],
    artifacts: list[dict[str, Any]],
) -> dict[str, Any]:
    """Validate a complete stage-to-artifact handoff; malformed inputs fail closed."""
    errors: list[str] = []
    checks: list[dict[str, Any]] = []
    workflow_id = workflow.get("workflow_id", "unnamed") if isinstance(workflow, dict) else "unnamed"

    if not isinstance(workflow, dict):
        errors.append("workflow_must_be_object")
    if not isinstance(interfaces, dict):
        errors.append("interfaces_catalog_must_be_object")
    if not isinstance(artifacts, list):
        errors.append("stage_artifacts_must_be_array")
    if errors:
        return {"schema_version": "1.0", "workflow_id": workflow_id,
                "status": "failed", "checks": checks, "errors": errors}

    schema_report = validate_payload_schemas(schemas)
    if schema_report["status"] != "passed":
        errors.extend(f"schema_catalog:{error}" for error in schema_report["errors"])
        return {"schema_version": "1.0", "workflow_id": workflow_id,
                "status": "failed", "checks": checks, "errors": errors}

    stages = workflow.get("stages")
    if not isinstance(stages, list) or not stages:
        errors.append("workflow_stages_must_be_non_empty_array")

    interface_entries = interfaces.get("interfaces")
    if not isinstance(interface_entries, list) or not interface_entries:
        errors.append("interfaces_must_be_non_empty_array")

    interface_map: dict[str, dict[str, Any]] = {}
    if isinstance(interface_entries, list):
        for index, entry in enumerate(interface_entries):
            if not isinstance(entry, dict):
                errors.append(f"interface_{index}_must_be_object")
                continue
            skill_id = entry.get("skill_id")
            produces = entry.get("produces")
            if not isinstance(skill_id, str) or not skill_id:
                errors.append(f"interface_{index}_invalid_skill_id")
                continue
            if skill_id in interface_map:
                errors.append(f"duplicate_interface_skill_id:{skill_id}")
                continue
            if (
                not isinstance(produces, list)
                or not produces
                or any(not isinstance(item, str) or not item for item in produces)
                or len(produces) != len(set(produces))
            ):
                errors.append(f"{skill_id}:invalid_interface_produces")
                continue
            interface_map[skill_id] = entry

    by_stage: dict[str, dict[str, Any]] = {}
    if isinstance(artifacts, list):
        for index, item in enumerate(artifacts):
            if not isinstance(item, dict):
                errors.append(f"artifact_{index}_must_be_object")
                continue
            stage_id = item.get("stage")
            if not isinstance(stage_id, str) or not stage_id:
                errors.append(f"artifact_{index}_invalid_stage_id")
                continue
            if stage_id in by_stage:
                errors.append(f"duplicate_stage_artifact:{stage_id}")
                continue
            by_stage[stage_id] = item

    schema_by_type: dict[str, list[dict[str, Any]]] = {}
    for entry in schemas["artifacts"]:
        schema_by_type.setdefault(entry["artifact_type"], []).append(entry)

    seen_stage_ids: set[str] = set()
    if isinstance(stages, list):
        for index, stage in enumerate(stages):
            if not isinstance(stage, dict):
                errors.append(f"workflow_stage_{index}_must_be_object")
                continue
            stage_id = stage.get("id")
            skill_id = stage.get("skill_id")
            declared = stage.get("produces")
            if not isinstance(stage_id, str) or not stage_id:
                errors.append(f"workflow_stage_{index}_invalid_id")
                continue
            if stage_id in seen_stage_ids:
                errors.append(f"duplicate_workflow_stage:{stage_id}")
                continue
            seen_stage_ids.add(stage_id)
            if not isinstance(skill_id, str) or not skill_id:
                errors.append(f"{stage_id}:invalid_skill_id")
                continue
            iface = interface_map.get(skill_id)
            if iface is None:
                errors.append(f"{stage_id}:missing_skill_interface")
                continue
            if (
                not isinstance(declared, list)
                or not declared
                or any(not isinstance(item, str) or not item for item in declared)
                or len(declared) != len(set(declared))
            ):
                errors.append(f"{stage_id}:invalid_declared_outputs")
                continue
            allowed = set(iface["produces"])
            artifact = by_stage.get(stage_id)
            if artifact is None:
                errors.append(f"{stage_id}:missing_stage_artifact")
                continue
            required_fields = stage.get("required_fields", [])
            if (
                not isinstance(required_fields, list)
                or any(not isinstance(field, str) or not field for field in required_fields)
                or len(required_fields) != len(set(required_fields))
            ):
                errors.append(f"{stage_id}:invalid_required_fields")
                required_fields = []

            declared_field_schemas = [
                field_schema
                for artifact_type in declared
                for field_schema in schema_by_type.get(artifact_type, [])
            ]
            schema_required_fields = {
                field_schema["field"]
                for field_schema in declared_field_schemas
                if field_schema.get("required", True)
            }
            if set(required_fields) != schema_required_fields:
                errors.append(f"{stage_id}:required_fields_schema_mismatch")

            for artifact_type in declared:
                supported = artifact_type in allowed and bool(schema_by_type.get(artifact_type))
                checks.append({"id": f"{stage_id}.{artifact_type}.schema_exists",
                               "passed": supported})
                if not supported:
                    errors.append(f"{stage_id}:{artifact_type}:missing_or_unsupported_schema")
                    continue
                for field_schema in schema_by_type[artifact_type]:
                    field = field_schema["field"]
                    required = field_schema.get("required", True)
                    if field not in artifact:
                        if required:
                            errors.append(f"{stage_id}.{artifact_type}.{field}:missing_required")
                            checks.append({"id": f"{stage_id}.{field}.present", "passed": False})
                        continue
                    spec = {key: value for key, value in field_schema.items()
                            if key not in {"artifact_type", "field", "required"}}
                    field_errors = _validate_value(artifact[field], spec, f"{stage_id}.{field}")
                    checks.append({"id": f"{stage_id}.{field}.valid", "passed": not field_errors,
                                   "errors": field_errors})
                    errors.extend(field_errors)

    expected_stage_ids = seen_stage_ids
    actual_stage_ids = set(by_stage)
    if actual_stage_ids != expected_stage_ids:
        missing = sorted(expected_stage_ids - actual_stage_ids)
        unexpected = sorted(actual_stage_ids - expected_stage_ids)
        if missing:
            errors.append(f"missing_stage_artifacts:{missing}")
        if unexpected:
            errors.append(f"unexpected_stage_artifacts:{unexpected}")

    return {"schema_version": "1.0", "workflow_id": workflow_id,
            "status": "passed" if not errors else "failed", "checks": checks, "errors": errors,
            "limitations": ["Validates declared fields and primitive/nested types only.",
                            "Does not execute Skills, validate reasoning, or grant permissions.",
                            "Payload provenance and semantic accuracy require separate verification."]}

def load_json(path: Path) -> dict[str, Any]:
    raw = read_regular_file(
        path.parent, path.name, max_bytes=16 * 1024 * 1024
    )
    value = loads_strict(raw.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value
