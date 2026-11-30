"""End-to-end tests for the one-command Skill preflight."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from run_skill_preflight import _write_new_report, load_json, run_preflight


class RunSkillPreflightTests(unittest.TestCase):

    def test_preflight_config_loader_rejects_duplicate_keys(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.json"
            path.write_text('{"skills":[],"skills":[{"id":"unexpected"}]}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate_json_object_key"):
                load_json(path)

    def test_report_writer_rejects_symlink_destination(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "target.txt"
            target.write_text("do not overwrite", encoding="utf-8")
            link = root / "report.json"
            try:
                link.symlink_to(target)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks are unavailable on this platform")
            with self.assertRaisesRegex(ValueError, "report_destination_already_exists"):
                _write_new_report(link, '{"status":"new"}\n')
            self.assertEqual(target.read_text(encoding="utf-8"), "do not overwrite")

    def test_report_writer_does_not_overwrite_existing_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            path.write_text("original", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "report_destination_already_exists"):
                _write_new_report(path, '{"status":"new"}\n')
            self.assertEqual(path.read_text(encoding="utf-8"), "original")

    def test_report_writer_does_not_create_parent_through_symlink_ancestor(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            outside = root / "outside"
            outside.mkdir()
            alias = root / "alias"
            alias.symlink_to(outside, target_is_directory=True)
            output = alias / "new-parent" / "report.json"
            with self.assertRaises(OSError):
                _write_new_report(output, '{"status":"new"}\\n')
            self.assertFalse((outside / "new-parent").exists())
    def test_selected_security_skill_returns_full_evidence_bundle(self) -> None:
        report = run_preflight(["crypto-security"])
        self.assertEqual(report["scope"], "current_process_environment_only")
        self.assertEqual(report["summary"]["skills_total"], 1)
        self.assertEqual(report["skills"][0]["skill"], "crypto-security")
        self.assertIn(report["skills"][0]["readiness"], {"ready", "blocked", "unknown"})
        self.assertIn("commands", report["inventory"])
        self.assertIn("tools", report["tool_matches"])
        self.assertTrue(report["safety"]["read_only"])
        self.assertIsInstance(report["safety"]["commands_executed"], bool)
        self.assertIsInstance(report["safety"]["command_probe_count"], int)
        self.assertTrue(report["safety"]["trusted_path_required"])
        self.assertFalse(report["safety"]["network_access"])
        self.assertEqual(report["safety"]["external_command_network_access"], "not_controlled")
        self.assertEqual(report["safety"]["external_command_side_effects"], "not_controlled")
        self.assertFalse(report["safety"]["installation_attempted"])

    def test_four_skill_pilot_returns_evidence_for_each_direction(self) -> None:
        skill_ids = [
            "crypto-security",
            "devops-vps",
            "code-audit",
            "python-development",
        ]
        report = run_preflight(skill_ids)
        self.assertEqual(report["summary"]["skills_total"], len(skill_ids))
        self.assertEqual([item["skill"] for item in report["skills"]], skill_ids)
        for item in report["skills"]:
            self.assertIn(item["readiness"], {"ready", "blocked", "unknown"})
            self.assertIsInstance(item["required_groups"], list)
            self.assertIsInstance(item["recommended_tools"], list)

    def test_all_mapped_skills_complete_preflight(self) -> None:
        report = run_preflight()
        mapping = json.loads((ROOT / "CATALOG" / "skill-tools.json").read_text(encoding="utf-8"))
        expected_ids = {item["id"] for item in mapping["skills"]}
        self.assertEqual(report["summary"]["skills_total"], len(expected_ids))
        skill_ids = [item["skill"] for item in report["skills"]]
        self.assertEqual(set(skill_ids), expected_ids)
        self.assertEqual(len(skill_ids), len(set(skill_ids)))
        self.assertEqual(
            sum(report["summary"]["readiness"].values()),
            report["summary"]["skills_total"],
        )
        self.assertEqual(
            set(report["summary"]["readiness"]),
            {"ready", "blocked", "unknown"},
        )

    def test_unknown_skill_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "Unknown Skill ID"):
            run_preflight(["not-a-real-skill"])


    def test_loader_rejects_symlink_and_oversized_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "target.json"
            target.write_text('{"value":"ok"}', encoding="utf-8")
            link = root / "linked.json"
            link.symlink_to(target)
            with self.assertRaises(OSError):
                load_json(link)
            oversized = root / "oversized.json"
            oversized.write_bytes(b" " * (16 * 1024 * 1024 + 1))
            with self.assertRaises(OSError):
                load_json(oversized)

if __name__ == "__main__":
    unittest.main()
