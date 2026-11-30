"""Security regression tests for Skill-map discovery."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from validate_skill_map import discover_skills, validate


class SkillMapPathSecurityTests(unittest.TestCase):
    def test_rejects_duplicate_keys_in_machine_readable_skill_map(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            skills = root / "skills"
            skills.mkdir()
            map_path = root / "SKILL-MAP.md"
            map_path.write_text("## Per-Skill mapping\n", encoding="utf-8")
            tool_mapping = root / "skill-tools.json"
            tool_mapping.write_text('{"skills":[],"skills":[{"id":"unexpected"}]}', encoding="utf-8")
            catalog = root / "tools.json"
            catalog.write_text('{"tools":[]}', encoding="utf-8")
            errors = validate(skills, map_path, tool_mapping, catalog)
            self.assertTrue(any("duplicate_json_object_key" in error for error in errors))

    def test_rejects_symlinked_skill_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "skills"
            outside = Path(temp_dir) / "outside-skill"
            root.mkdir()
            outside.mkdir()
            (outside / "SKILL.md").write_text("# External Skill\n", encoding="utf-8")
            (root / "linked-skill").symlink_to(outside, target_is_directory=True)

            with self.assertRaisesRegex(ValueError, "must not be a symbolic link"):
                discover_skills(root)

    def test_rejects_symlinked_skill_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "skills"
            skill_dir = root / "demo"
            skill_dir.mkdir(parents=True)
            outside = Path(temp_dir) / "outside.md"
            outside.write_text("# External manifest\n", encoding="utf-8")
            (skill_dir / "SKILL.md").symlink_to(outside)

            with self.assertRaisesRegex(ValueError, "manifest must not be a symbolic link"):
                discover_skills(root)

    def test_rejects_skill_directory_replaced_by_symlink_before_open(self) -> None:
        import os
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "skills"
            skill = root / "demo"
            outside = Path(temp_dir) / "outside"
            skill.mkdir(parents=True)
            outside.mkdir()
            (outside / "SKILL.md").write_text("# External Skill\\n", encoding="utf-8")
            original_open = os.open
            swapped = False

            def replace_then_open(path, flags, mode=0o777, *, dir_fd=None):
                nonlocal swapped
                if path == "demo" and dir_fd is not None and not swapped:
                    swapped = True
                    skill.rename(root / "demo-original")
                    skill.symlink_to(outside, target_is_directory=True)
                return original_open(path, flags, mode, dir_fd=dir_fd)

            with patch("validate_skill_map.os.open", side_effect=replace_then_open):
                with self.assertRaisesRegex(ValueError, "changed or is unsafe"):
                    discover_skills(root)
            self.assertTrue(swapped)

    def test_rejects_symlink_in_skills_root_ancestor(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            actual_parent = root / "actual"
            actual = actual_parent / "skills"
            actual.mkdir(parents=True)
            alias = root / "alias"
            alias.symlink_to(actual_parent, target_is_directory=True)

            with self.assertRaisesRegex(ValueError, "unavailable or unsafe"):
                discover_skills(alias / "skills")
    def test_rejects_symlinked_skills_root(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            actual = Path(temp_dir) / "actual-skills"
            actual.mkdir()
            linked = Path(temp_dir) / "linked-skills"
            linked.symlink_to(actual, target_is_directory=True)

            with self.assertRaisesRegex(ValueError, "Skills directory must not be a symbolic link"):
                discover_skills(linked)


if __name__ == "__main__":
    unittest.main()
