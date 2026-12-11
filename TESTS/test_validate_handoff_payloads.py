from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from validate_handoff_payloads import load_stage_artifacts, stage_artifact_path  # noqa: E402


class HandoffPayloadStagePathTests(unittest.TestCase):
    def test_valid_stage_id_resolves_inside_artifact_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifacts_dir = root / "artifacts"
            artifacts_dir.mkdir()
            (artifacts_dir / "crypto-security.json").write_text(
                '{"risk":"low"}', encoding="utf-8"
            )
            self.assertEqual(
                stage_artifact_path(artifacts_dir, "crypto-security"),
                artifacts_dir / "crypto-security.json",
            )
            self.assertEqual(
                load_stage_artifacts(artifacts_dir, [{"id": "crypto-security"}]),
                [{"risk": "low"}],
            )

    def test_path_traversal_stage_id_is_rejected_before_file_read(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifacts_dir = root / "artifacts"
            artifacts_dir.mkdir()
            outside = root / "outside.json"
            outside.write_text('{"secret":"must not be read"}', encoding="utf-8")
            with patch("validate_handoff_payloads.load_json") as load:
                with self.assertRaisesRegex(ValueError, "invalid_stage_id"):
                    load_stage_artifacts(artifacts_dir, [{"id": "../outside"}])
            load.assert_not_called()

    def test_absolute_and_separator_stage_ids_are_rejected(self) -> None:
        for stage_id in ("/tmp/outside", "folder/file", r"folder\\file", "..", "."):
            with self.subTest(stage_id=stage_id):
                with self.assertRaisesRegex(ValueError, "invalid_stage_id"):
                    stage_artifact_path(Path("/safe/artifacts"), stage_id)

    def test_non_string_and_overlong_stage_ids_are_rejected(self) -> None:
        for stage_id in (None, 42, ["stage"], "a" * 129):
            with self.subTest(stage_id=stage_id):
                with self.assertRaisesRegex(ValueError, "invalid_stage_id"):
                    stage_artifact_path(Path("/safe/artifacts"), stage_id)

    def test_malformed_stage_collection_fails_closed(self) -> None:
        with self.assertRaisesRegex(ValueError, "workflow_stages_must_be_array"):
            load_stage_artifacts(Path("/safe/artifacts"), {"id": "stage"})
        with self.assertRaisesRegex(ValueError, "workflow_stage_must_be_object"):
            load_stage_artifacts(Path("/safe/artifacts"), ["stage"])

    def test_non_object_stage_artifact_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "stage.json").write_text("[]", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "stage_artifact_must_be_object"):
                load_stage_artifacts(root, [{"id": "stage"}])


if __name__ == "__main__":
    unittest.main()
