from pathlib import Path
import unittest


WORKFLOW = (
    Path(__file__).resolve().parents[1]
    / ".github"
    / "workflows"
    / "validate-catalog.yml"
)


class ValidateCatalogExternalInputTests(unittest.TestCase):
    def test_external_skills_commit_is_recorded(self) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")
        step_start = workflow.index(
            "- name: Check out public Personal-AI-Library main branch"
        )
        step_end = workflow.index("      - name: Set up Python", step_start)
        step = workflow[step_start:step_end]

        self.assertIn("shell: bash", step)
        self.assertIn("set -euo pipefail", step)
        self.assertIn(
            "git clone --depth 1 --branch main "
            "https://github.com/HOADF-Team/Personal-AI-Library.git",
            step,
        )
        self.assertIn(
            'git -C Personal-AI-Library rev-parse HEAD', step
        )
        self.assertIn("GITHUB_STEP_SUMMARY", step)
        self.assertIn("Commit:", step)
        self.assertIn("validation input only", step)
        self.assertIn("not packaged as a runtime dependency", step)


if __name__ == "__main__":
    unittest.main()
