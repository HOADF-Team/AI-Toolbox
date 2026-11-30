from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from skill_selection_benchmark import main as benchmark_main  # noqa: E402
from skill_selection_runtime_eval import main as runtime_eval_main  # noqa: E402
from validate_skill_selection import main as validate_selection_main  # noqa: E402


class SelectionReportPathSafetyTests(unittest.TestCase):
    def make_symlinked_output(self, root: Path) -> tuple[Path, Path]:
        outside = root / "outside"
        outside.mkdir()
        alias = root / "outside-alias"
        try:
            alias.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable on this platform")
        return alias / "created" / "report.json", outside / "created"

    def test_benchmark_report_does_not_create_parent_through_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output, escaped_parent = self.make_symlinked_output(root)
            proposals = root / "proposals.json"
            proposals.write_text(json.dumps({}), encoding="utf-8")
            with patch(
                "sys.argv",
                [
                    "skill_selection_benchmark",
                    "--proposals", str(proposals),
                    "--output", str(output),
                ],
            ):
                with self.assertRaises(OSError):
                    benchmark_main()
            self.assertFalse(escaped_parent.exists())

    def test_runtime_eval_report_does_not_create_parent_through_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output, escaped_parent = self.make_symlinked_output(root)
            with patch(
                "sys.argv",
                [
                    "skill_selection_runtime_eval",
                    "prepare",
                    "--skills-revision", "a" * 40,
                    "--run-id", "symlink-parent-test",
                    "--output", str(output),
                ],
            ):
                with self.assertRaises(SystemExit):
                    runtime_eval_main()
            self.assertFalse(escaped_parent.exists())

    def test_skill_selection_report_does_not_create_parent_through_symlink(self) -> None:
        fixture = ROOT / "TESTS" / "fixtures" / "inter-skill-demo"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output, escaped_parent = self.make_symlinked_output(root)
            with patch(
                "sys.argv",
                [
                    "validate_skill_selection",
                    "--selection", str(fixture / "skill-selection.json"),
                    "--contract", str(fixture / "workflow-contract.json"),
                    "--output", str(output),
                ],
            ):
                with self.assertRaises(OSError):
                    validate_selection_main()
            self.assertFalse(escaped_parent.exists())


if __name__ == "__main__":
    unittest.main()
