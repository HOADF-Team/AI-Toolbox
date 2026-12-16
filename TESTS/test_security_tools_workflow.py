from pathlib import Path
import unittest


WORKFLOW = (
    Path(__file__).resolve().parents[1]
    / ".github"
    / "workflows"
    / "security-tools.yml"
)


class SecurityToolsWorkflowTests(unittest.TestCase):
    def test_checkout_fetches_history_for_secret_scanning(self) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")

        checkout_step = workflow.index("- name: Check out repository")
        gitleaks_install = workflow.index("gitleaks_version=")
        self.assertLess(checkout_step, gitleaks_install)
        self.assertIn("fetch-depth: 0", workflow)
        self.assertNotIn("fetch-depth: 1", workflow)

    def test_gitleaks_scans_working_tree_and_git_history(self) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")

        self.assertIn("gitleaks dir --redact", workflow)
        self.assertIn("gitleaks git --redact", workflow)
        self.assertIn("--report-format json", workflow)
        self.assertIn("--exit-code 1", workflow)


    def test_history_allowlist_is_limited_to_reviewed_false_positives(self) -> None:
        ignore_file = WORKFLOW.parents[2] / ".gitleaksignore"
        fingerprints = {
            line.strip()
            for line in ignore_file.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        }

        self.assertEqual(
            fingerprints,
            {
                "8d12ea05f360f6cb207f0ceb579869ec54936cc0:scripts/runtime_archive_cli.py:private-key:23",
                "5e6e4c027f5ad6acc9977871fe302df683b01c40:scripts/runtime_archive_cli.py:private-key:23",
                "538e4fee794d6133a58d222e77f4d6587ea410f8:TESTS/test_runtime_archive_export.py:private-key:72",
                "7bf15ff74984ab5946fa1b04d562e0bf1eb3010d:scripts/runtime_archive_export.py:private-key:23",
                "538e4fee794d6133a58d222e77f4d6587ea410f8:scripts/runtime_archive_export.py:private-key:23",
                "9f902259216eac6ac28d368abe03c36cbcb536d5:TESTS/test_runtime_archive_export.py:private-key:62",
            },
        )


if __name__ == "__main__":
    unittest.main()
