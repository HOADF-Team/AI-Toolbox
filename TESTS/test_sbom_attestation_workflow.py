from pathlib import Path
import unittest


WORKFLOW = (
    Path(__file__).resolve().parents[1]
    / ".github"
    / "workflows"
    / "sbom-attestation.yml"
)


class SbomAttestationWorkflowTests(unittest.TestCase):
    def test_sbom_is_generated_from_the_attested_archive(self) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")

        archive_step = workflow.index(
            "- name: Create deterministic source archive for the attested subject"
        )
        extract_step = workflow.index("- name: Extract exact attested source archive")
        sbom_step = workflow.index(
            "- name: Generate CycloneDX SBOM from the exact attested source archive"
        )
        sbom_attestation_step = workflow.index(
            "- name: Create signed CycloneDX SBOM attestation"
        )

        self.assertLess(archive_step, extract_step)
        self.assertLess(extract_step, sbom_step)
        self.assertLess(sbom_step, sbom_attestation_step)
        self.assertIn('tar -xzf "$SOURCE_ARCHIVE"', workflow)
        self.assertIn("SOURCE_ARCHIVE: ${{ steps.source.outputs.archive }}", workflow)
        self.assertIn(
            "SOURCE_DIR: ${{ steps.extracted.outputs.source_dir }}", workflow
        )
        self.assertIn('syft dir:"$SOURCE_DIR"', workflow)
        self.assertNotIn('syft dir:"$GITHUB_WORKSPACE"', workflow)
        self.assertIn("subject-path: ${{ steps.source.outputs.archive }}", workflow)
        self.assertIn("sbom-path: ${{ runner.temp }}/AI-Toolbox.sbom.cdx.json", workflow)


if __name__ == "__main__":
    unittest.main()
