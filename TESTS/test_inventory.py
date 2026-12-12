#!/usr/bin/env python3
"""Smoke tests for the read-only environment inventory."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from unittest.mock import patch
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
INVENTORY = ROOT / "scripts" / "inventory.py"
sys.path.insert(0, str(ROOT / "scripts"))
import inventory  # noqa: E402
from bounded_process import ProcessOutputLimitError  # noqa: E402


class InventorySmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        result = subprocess.run(
            [sys.executable, str(INVENTORY)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if result.returncode != 0:
            raise AssertionError(
                f"inventory.py exited {result.returncode}: {result.stderr}"
            )
        try:
            cls.report: dict[str, Any] = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise AssertionError("inventory.py did not emit valid JSON") from exc

    def test_node_package_probe_uses_bounded_process_output(self) -> None:
        completed = subprocess.CompletedProcess(
            ["node", "-e", "source", "package"], 0, "/resolved/package.js", ""
        )
        with (
            patch("inventory.shutil.which", return_value="/usr/bin/node"),
            patch("inventory.run_bounded_process", return_value=completed) as run,
        ):
            result = inventory.probe_node_package("package")
        self.assertEqual(result, {"available": True, "resolved_path": "/resolved/package.js"})
        self.assertEqual(run.call_args.kwargs["max_output_bytes"], 16 * 1024)
        self.assertEqual(run.call_args.kwargs["timeout"], 4)

    def test_node_package_probe_fails_closed_on_output_limit(self) -> None:
        with (
            patch("inventory.shutil.which", return_value="/usr/bin/node"),
            patch(
                "inventory.run_bounded_process",
                side_effect=ProcessOutputLimitError("process_output_limit_exceeded"),
            ),
        ):
            result = inventory.probe_node_package("package")
        self.assertEqual(result, {"available": False, "resolved_path": None})

    def test_report_has_environment_scope_and_timestamp(self) -> None:
        report = self.report
        self.assertEqual(report.get("schema_version"), "1.1")
        self.assertEqual(report.get("scope"), "current_process_environment_only")
        timestamp = datetime.fromisoformat(report["generated_at"])
        self.assertIsNotNone(timestamp.tzinfo)

        environment = report["environment"]
        for key in (
            "os",
            "os_release",
            "architecture",
            "python_executable",
            "python_version",
        ):
            self.assertIsInstance(environment.get(key), str)
            self.assertTrue(environment[key])

    def test_command_entries_are_consistent(self) -> None:
        commands = self.report["commands"]
        self.assertIsInstance(commands, dict)
        self.assertIn("python", commands)
        for security_command in ("gitleaks", "pip-audit", "trivy", "age", "restic"):
            self.assertIn("ssh", commands)
            self.assertIn(security_command, commands)
        self.assertIn("pip_audit", self.report["python_modules"])

        for name, item in commands.items():
            with self.subTest(command=name):
                self.assertIsInstance(item["installed"], bool)
                self.assertTrue(
                    item["path"] is None or isinstance(item["path"], str)
                )
                self.assertTrue(
                    item["version_or_help"] is None
                    or isinstance(item["version_or_help"], str)
                )
                self.assertEqual(item["installed"], item["path"] is not None)

    def test_module_and_node_package_entries_are_well_formed(self) -> None:
        modules = self.report["python_modules"]
        packages = self.report["node_packages"]
        self.assertIsInstance(modules, dict)
        self.assertIsInstance(packages, dict)

        for name, item in modules.items():
            with self.subTest(python_module=name):
                self.assertIsInstance(item["available"], bool)

        for name, item in packages.items():
            with self.subTest(node_package=name):
                self.assertIsInstance(item["available"], bool)
                self.assertTrue(
                    item["resolved_path"] is None
                    or isinstance(item["resolved_path"], str)
                )
                self.assertEqual(
                    item["available"], item["resolved_path"] is not None
                )

    def test_inventory_is_non_mutating_offline_and_reports_command_probes(self) -> None:
        safety = self.report["safety"]
        self.assertIs(safety["read_only"], True)
        self.assertIsInstance(safety["commands_executed"], bool)
        self.assertIsInstance(safety["command_probe_count"], int)
        self.assertEqual(safety["commands_executed"], safety["command_probe_count"] > 0)
        self.assertIs(safety["trusted_path_required"], True)
        self.assertIs(safety["network_access"], False)
        self.assertEqual(safety["external_command_network_access"], "not_controlled")
        self.assertEqual(safety["external_command_side_effects"], "not_controlled")
        self.assertIs(safety["installation_attempted"], False)
        self.assertIn("not sandboxed", safety["note"])


    def test_command_probe_uses_bounded_process_with_timeout(self) -> None:
        completed = subprocess.CompletedProcess(
            ["/trusted/bin/tool", "--version"], 0, "tool 1.2.3\\nextra output\\n", ""
        )
        with patch("inventory.run_bounded_process", return_value=completed) as run:
            result = inventory.probe(["/trusted/bin/tool", "--version"])

        self.assertEqual(result, "tool 1.2.3")
        run.assert_called_once_with(
            ["/trusted/bin/tool", "--version"],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )

    def test_command_probe_fails_closed_on_timeout_and_output_limit(self) -> None:
        for failure in (
            subprocess.TimeoutExpired(["/trusted/bin/tool", "--version"], 4),
            ProcessOutputLimitError("process_output_limit_exceeded"),
        ):
            with self.subTest(failure=type(failure).__name__):
                with patch("inventory.run_bounded_process", side_effect=failure):
                    self.assertIsNone(inventory.probe(["/trusted/bin/tool", "--version"]))


if __name__ == "__main__":
    unittest.main()
