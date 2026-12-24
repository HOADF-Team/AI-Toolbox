"""Reusable, declarative validator for ordered JSON handoff workflows.

This module validates artifacts only. It never imports, invokes, or executes Skills.
"""
from __future__ import annotations

import re
from typing import Any

SECRET_KEY = re.compile(
    r"(?:^|_)(?:api_?key|access_?token|secret|password|private_?key|credential_?value)$",
    re.IGNORECASE,
)
SECRET_VALUE = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:gh[pousr]_|sk_live_|AKIA)[A-Za-z0-9_\\-]{12,}"
)
REDACTED = {"[redacted]", "redacted", "***", "****", "<redacted>"}


def _get_path(value: Any, path: str) -> Any:
    """Resolve a dotted path; list expansion is supported with a terminal [*]."""
    current = value
    for part in path.split("."):
        if part.endswith("[*]"):
            key = part[:-3]
            current = current.get(key, []) if isinstance(current, dict) else []
            if not isinstance(current, list):
                return []
        else:
            if isinstance(current, list):
                current = [item.get(part) if isinstance(item, dict) else None for item in current]
            elif isinstance(current, dict):
                current = current.get(part)
            else:
                return None
    return current


def _secret_paths(value: Any, path: str = "$") -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            current = f"{path}.{key}"
            if SECRET_KEY.fullmatch(str(key)):
                if not isinstance(child, str) or child.strip().lower() not in REDACTED:
                    found.append(current)
            found.extend(_secret_paths(child, current))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found.extend(_secret_paths(child, f"{path}[{index}]"))
    elif isinstance(value, str) and SECRET_VALUE.search(value):
        found.append(path)
    return found


def validate_handoff_chain(
    contract: dict[str, Any], artifacts: list[dict[str, Any]],
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate an artifact chain against a declarative workflow contract."""
    checks: list[dict[str, Any]] = []
    errors: list[str] = []
    seen_check_ids: set[str] = set()
    duplicate_check_index = 0

    def check(check_id: str, passed: bool, detail: str) -> None:
        nonlocal duplicate_check_index
        if check_id in seen_check_ids:
            original_id = check_id
            while True:
                duplicate_check_index += 1
                diagnostic_id = f"duplicate_check_id_{duplicate_check_index}"
                if diagnostic_id not in seen_check_ids:
                    break
            check_id = diagnostic_id
            passed = False
            detail = (
                f"report check identifier {original_id!r} collides with an earlier check; "
                f"assigned diagnostic id {check_id!r}. {detail}"
            )
        seen_check_ids.add(check_id)
        checks.append({"id": check_id, "passed": bool(passed), "detail": detail})
        if not passed:
            errors.append(check_id)

    if not isinstance(contract, dict):
        check("contract_object", False, "contract must be an object")
        contract = {}
    if not isinstance(artifacts, list):
        check("artifacts_array", False, "artifacts must be an array")
        artifacts = []
    elif any(not isinstance(artifact, dict) for artifact in artifacts):
        check("artifact_objects", False, "every artifact must be an object")
        artifacts = [artifact if isinstance(artifact, dict) else {} for artifact in artifacts]

    stages = contract.get("stages", [])
    if not isinstance(stages, list):
        check("stages_array", False, "contract stages must be an array")
        stages = []
    elif any(not isinstance(stage, dict) for stage in stages):
        check("stage_objects", False, "every contract stage must be an object")
        stages = [stage if isinstance(stage, dict) else {} for stage in stages]
    if not stages:
        check("stages_non_empty", False, "contract must declare at least one stage")

    expected_ids = [stage.get("id") for stage in stages]
    actual_ids = [artifact.get("stage") for artifact in artifacts]
    check("stage_sequence", actual_ids == expected_ids,
          f"expected={expected_ids}; actual={actual_ids}")

    previous_ref = contract.get("root_input_ref", "root")
    seen_output_refs: set[str] = set()
    if isinstance(previous_ref, str) and previous_ref:
        seen_output_refs.add(previous_ref)
    indexed: dict[str, dict[str, Any]] = {}
    seen_stage_ids: set[str] = set()
    for index, stage_spec in enumerate(stages):
        stage_id = stage_spec.get("id")
        valid_stage_id = isinstance(stage_id, str) and bool(stage_id.strip())
        check(f"stage_{index}.id_valid", valid_stage_id,
              "stage id must be a non-empty string")
        unique_stage_id = valid_stage_id and stage_id not in seen_stage_ids
        check(f"stage_{index}.id_unique", unique_stage_id,
              "stage ids must be unique so stage-targeted rules resolve unambiguously")
        artifact = artifacts[index] if index < len(artifacts) else {}
        check(f"{stage_id}.input_ref",
              artifact.get("input_ref") == previous_ref,
              f"expected input_ref={previous_ref!r}; actual={artifact.get('input_ref')!r}")
        output_ref = artifact.get("output_ref")
        valid_output = isinstance(output_ref, str) and bool(output_ref.strip())
        check(f"{stage_id}.output_ref", valid_output,
              "output_ref must be a non-empty artifact identifier")
        unique_output = valid_output and output_ref not in seen_output_refs
        check(f"{stage_id}.output_ref_unique", unique_output,
              "output_ref must not reuse the root input or an earlier stage output")
        if valid_output and isinstance(output_ref, str):
            seen_output_refs.add(output_ref)
            previous_ref = output_ref
        if unique_stage_id:
            seen_stage_ids.add(stage_id)
            indexed[stage_id] = artifact

        required_fields = stage_spec.get("required_fields", [])
        if not isinstance(required_fields, list) or any(
            not isinstance(field, str) or not field for field in required_fields
        ):
            check(f"stage_{index}.required_fields", False,
                  "required_fields must be an array of non-empty strings")
            required_fields = []
        for field in required_fields:
            value = _get_path(artifact, field)
            check(f"{stage_id}.required.{field}", value is not None and value != "",
                  f"required field {field!r} must be present")
        evidence_field = stage_spec.get("evidence_field", "evidence")
        if not isinstance(evidence_field, str) or not evidence_field:
            check(f"stage_{index}.evidence_field", False,
                  "evidence_field must be a non-empty string")
            evidence_field = "evidence"
        require_evidence = stage_spec.get("require_evidence", True)
        if not isinstance(require_evidence, bool):
            check(f"stage_{index}.require_evidence", False,
                  "require_evidence must be a boolean")
            require_evidence = True
        if require_evidence:
            evidence = _get_path(artifact, evidence_field)
            valid_evidence = (
                isinstance(evidence, list) and bool(evidence)
                and all(isinstance(item, dict) and item.get("location") and item.get("observation")
                        for item in evidence)
            )
            check(f"{stage_id}.evidence", valid_evidence,
                  f"{evidence_field} must contain location and observation for each item")

    if context is not None and not isinstance(context, dict):
        check("context_object", False, "context must be an object")
        context = {}
    all_data = {"context": context or {}, "artifacts": artifacts}
    secret_paths = _secret_paths(all_data)
    check("secret_redaction", not secret_paths,
          "secret-like values must be absent or explicitly redacted"
          + (f"; paths={secret_paths}" if secret_paths else ""))

    rules = contract.get("rules", [])
    if not isinstance(rules, list):
        check("rules_array", False, "contract rules must be an array")
        rules = []
    rule_id_counts: dict[str, int] = {}
    for candidate in rules:
        if isinstance(candidate, dict):
            candidate_id = candidate.get("id")
            if isinstance(candidate_id, str) and candidate_id.strip():
                rule_id_counts[candidate_id] = rule_id_counts.get(candidate_id, 0) + 1
    for index, rule in enumerate(rules):
        if not isinstance(rule, dict):
            check(f"rule_{index}.object", False, "every contract rule must be an object")
            continue
        rule_id = rule.get("id")
        path = rule.get("path")
        kind = rule.get("type")
        if not isinstance(rule_id, str) or not rule_id.strip():
            check(f"rule_{index}.id", False, "rule id must be a non-empty string")
            continue
        if rule_id_counts.get(rule_id, 0) > 1:
            check(f"rule_{index}.id_unique", False,
                  f"rule id {rule_id!r} is duplicated; rule ids must be unique")
            continue
        if not isinstance(kind, str) or not kind:
            check(rule_id, False, "rule type must be a non-empty string")
            continue
        if not isinstance(path, str) or not path:
            check(rule_id, False, "rule path must be a non-empty string")
            continue
        stage_id = rule.get("stage")
        if "stage" in rule:
            if not isinstance(stage_id, str) or not stage_id.strip():
                check(rule_id, False, "rule stage must be a non-empty string when provided")
                continue
            if stage_id not in indexed:
                check(rule_id, False, f"rule references unknown workflow stage {stage_id!r}")
                continue
        item_field = rule.get("item_field")
        if item_field is not None and (
            not isinstance(item_field, str) or not item_field
        ):
            check(rule_id, False, "rule item_field must be a non-empty string")
            continue
        if kind in {"ordered_values", "forbid_values"} and not isinstance(
            rule.get("values", []), list
        ):
            check(rule_id, False, "rule values must be an array")
            continue
        source = indexed.get(stage_id, {}) if isinstance(stage_id, str) and stage_id else all_data
        value = _get_path(source, path)
        passed = False
        detail = f"{stage_id or 'workflow'}.{path}={value!r}"
        if kind == "equals":
            passed = value == rule.get("value")
        elif kind == "is_empty":
            passed = value in (None, [], {}, "")
        elif kind == "ordered_values":
            sequence = value if isinstance(value, list) else []
            if rule.get("item_field"):
                sequence = [item.get(rule["item_field"]) for item in sequence
                            if isinstance(item, dict)]
            required = rule.get("values", [])
            positions = [sequence.index(item) if item in sequence else -1 for item in required]
            passed = bool(required) and all(pos >= 0 for pos in positions) and positions == sorted(positions)
        elif kind == "forbid_values":
            sequence = value if isinstance(value, list) else []
            if rule.get("item_field"):
                sequence = [item.get(rule["item_field"]) for item in sequence
                            if isinstance(item, dict)]
            passed = not any(item in sequence for item in rule.get("values", []))
        else:
            detail += "; unsupported rule type"
        check(rule_id, passed, detail)

    return {
        "schema_version": "1.0",
        "workflow_id": contract.get("workflow_id", "unnamed"),
        "status": "passed" if not errors else "failed",
        "checks": checks,
        "handoff_chain": [
            {"stage": item.get("stage"), "input_ref": item.get("input_ref"),
             "output_ref": item.get("output_ref")} for item in artifacts
        ],
        "limitations": [
            "Validates declarative JSON contracts and artifact references only; it does not execute Skills or an LLM.",
            "A passing report does not establish reasoning quality, factual correctness, or successful real-world actions.",
            "Secret detection is heuristic and is not a substitute for a dedicated secret scanner.",
        ],
        "evidence_provenance": {
            "contract": "caller-supplied declarative workflow contract",
            "artifacts": "caller-supplied JSON handoff artifacts",
            "execution": "deterministic local validation; no network or subprocess calls",
        },
        "errors": errors,
    }
