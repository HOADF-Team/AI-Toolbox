"""Tests for Skill tool dependency preflight."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_skill_tools import check_skill, load_json


class CheckSkillToolsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.matches: dict[str, Any] = {"inventory_scope": "current_process_environment_only",
            "tools": [
                {"id": "python", "availability": "available"},
                {"id": "nodejs", "availability": "missing"},
                {"id": "playwright", "availability": "not_probed"},
                {"id": "ruff", "availability": "missing"},
            ]}

    def test_json_loader_rejects_duplicate_keys(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mapping.json"
            path.write_text('{"skills":[],"skills":[{"id":"unexpected"}]}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate_json_object_key"):
                load_json(path)

    def test_all_required_groups_satisfied(self) -> None:
        result = check_skill({"id": "python-development",
            "required_any": [["python"]], "recommended": ["ruff"]}, self.matches)
        self.assertEqual(result["readiness"], "ready")
        self.assertEqual(result["recommended_tools"][0]["availability"], "missing")

    def test_missing_all_alternatives_blocks(self) -> None:
        result = check_skill({"id": "web-development",
            "required_any": [["nodejs"]], "recommended": []}, self.matches)
        self.assertEqual(result["readiness"], "blocked")

    def test_unprobed_alternative_is_unknown_not_blocked(self) -> None:
        result = check_skill({"id": "web-development",
            "required_any": [["nodejs", "playwright"]], "recommended": []}, self.matches)
        self.assertEqual(result["readiness"], "unknown")

    def test_security_skill_can_run_without_optional_scanners(self) -> None:
        result = check_skill({"id": "crypto-security", "required_any": [],
            "recommended": ["bandit", "pip-audit", "gitleaks", "trivy", "age", "restic"]}, self.matches)
        self.assertEqual(result["readiness"], "ready")
        self.assertEqual(len(result["recommended_tools"]), 6)

    def test_empty_prerequisites_are_ready(self) -> None:
        result = check_skill({"id": "writing", "required_any": [], "recommended": []}, self.matches)
        self.assertEqual(result["readiness"], "ready")


    def test_rejects_non_list_required_any(self) -> None:
        for value in (None, "python", 7, {}):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "invalid_skill_required_any"):
                    check_skill({"id": "demo", "required_any": value}, self.matches)

    def test_rejects_malformed_required_any_groups_before_lookup(self) -> None:
        for group in (None, "python", [], [["python"]], [7]):
            with self.subTest(group=group):
                with self.assertRaisesRegex(ValueError, "invalid_skill_required_any_group"):
                    check_skill({"id": "demo", "required_any": [group]}, self.matches)

    def test_rejects_malformed_recommended_ids_before_lookup(self) -> None:
        for recommended in (None, "ruff", [[]], [""], [7]):
            with self.subTest(recommended=recommended):
                with self.assertRaisesRegex(ValueError, "invalid_skill_recommended"):
                    check_skill({"id": "demo", "recommended": recommended}, self.matches)

    def test_rejects_invalid_skill_mapping_identity(self) -> None:
        for skill in ({}, {"id": []}, {"id": "   "}):
            with self.subTest(skill=skill):
                with self.assertRaisesRegex(ValueError, "invalid_skill_mapping_id"):
                    check_skill(skill, self.matches)

if __name__ == "__main__":
    unittest.main()
