from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from handoff_payload_schemas import validate_payload_schemas, validate_stage_payloads  # noqa: E402
from strict_json import loads_strict  # noqa: E402
from safe_archive_io import read_regular_file  # noqa: E402


_STAGE_ID_PATTERN = re.compile(r"^[a-z0-9]+(?:[._-][a-z0-9]+)*$")
_MAX_STAGE_ID_LENGTH = 128


def load_json(path: Path) -> Any:
    raw = read_regular_file(path.parent, path.name, max_bytes=16 * 1024 * 1024)
    return loads_strict(raw.decode("utf-8"))


def stage_artifact_path(artifacts_dir: Path, stage_id: object) -> Path:
    """Return a stage artifact path only for a safe, portable filename ID."""
    if (
        not isinstance(stage_id, str)
        or len(stage_id) > _MAX_STAGE_ID_LENGTH
        or not _STAGE_ID_PATTERN.fullmatch(stage_id)
    ):
        raise ValueError("invalid_stage_id")
    return artifacts_dir / f"{stage_id}.json"


def load_stage_artifacts(artifacts_dir: Path, stages: object) -> list[dict[str, Any]]:
    """Load stage payloads without allowing workflow IDs to escape the artifact root."""
    if not isinstance(stages, list):
        raise ValueError("workflow_stages_must_be_array")
    artifacts: list[dict[str, Any]] = []
    for stage in stages:
        if not isinstance(stage, dict):
            raise ValueError("workflow_stage_must_be_object")
        artifact_path = stage_artifact_path(artifacts_dir, stage.get("id"))
        artifact = load_json(artifact_path)
        if not isinstance(artifact, dict):
            raise ValueError("stage_artifact_must_be_object")
        artifacts.append(artifact)
    return artifacts


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate JSON handoff payloads against field-level schemas.")
    parser.add_argument("--workflow", type=Path, default=ROOT / "CATALOG" / "workflows" / "workflows.json")
    parser.add_argument("--interfaces", type=Path, default=ROOT / "CATALOG" / "skill-interfaces.json")
    parser.add_argument("--schemas", type=Path, default=ROOT / "CATALOG" / "handoff-payload-schemas.json")
    parser.add_argument("--artifacts-dir", type=Path, default=ROOT / "TESTS" / "fixtures" / "inter-skill-demo" / "handoffs")
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args()
    workflows = load_json(args.workflow)
    interfaces = load_json(args.interfaces)
    schemas = load_json(args.schemas)
    workflow = next((item for item in workflows.get("workflows", [])
                     if item.get("catalog_status") in {"reviewed", "reviewed_fixture"}), None)
    if workflow is None:
        print(json.dumps({"status": "failed", "errors": ["no_eligible_workflow"]}))
        return 1
    registry = validate_payload_schemas(schemas)
    if registry["status"] != "passed":
        print(json.dumps(registry, ensure_ascii=False, indent=2 if args.pretty else None))
        return 1
    try:
        artifacts = load_stage_artifacts(args.artifacts_dir, workflow.get("stages"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        print(json.dumps({"status": "failed", "errors": [str(exc)]}))
        return 1
    report = validate_stage_payloads(workflow, interfaces, schemas, artifacts)
    print(json.dumps(report, ensure_ascii=False, indent=2 if args.pretty else None))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
