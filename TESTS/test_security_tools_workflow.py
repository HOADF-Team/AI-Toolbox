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


if __name__ == "__main__":
    unittest.main()
