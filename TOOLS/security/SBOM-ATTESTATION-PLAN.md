# SBOM attestation and build provenance

**Status:** verified on `main` at baseline SHA `109375268a1a03233c73cb26afe6cf017f9e78c1` on 2026-12-16; the exact-archive workflow run [49735465635](https://github.com/HOADF-Team/AI-Toolbox/actions/runs/49735465635) completed successfully.  
**Scope:** the public `HOADF-Team/AI-Toolbox` source archive, its CycloneDX SBOM, and SLSA build provenance. This does not attest private projects, container images, credentials, customer data, backups, or production server state.

## Workflow behavior

The current [sbom-attestation.yml](../../.github/workflows/sbom-attestation.yml) workflow:

- Runs on pushes to `main` and manual dispatch; the job proceeds only when `github.ref == 'refs/heads/main'`.
- Checks out the exact source commit with `actions/checkout` v7.0.1 pinned to full commit SHA `3d3c42e5aac5ba805825da76410c181273ba90b1`, with persisted Git credentials disabled.
- Installs Syft 1.57.1 from the official release archive and verifies the checksum manifest and archive digest.
- Creates a deterministic source archive from the exact commit using `git archive`, then records the commit SHA and archive SHA-256.
- Extracts that archive into a fresh temporary directory and generates the CycloneDX JSON SBOM from the extracted source tree. The SBOM is therefore generated from the same archived source bytes used as the attested subject, rather than from a separately checked-out working tree.
- Validates that the SBOM is valid CycloneDX JSON and contains a non-empty component list.
- Uses `actions/attest` pinned to full commit SHA `1e69f48acb82d1966a394da916b4c1698aa569d6` to create both a CycloneDX SBOM attestation (`https://cyclonedx.org/bom`) and a SLSA provenance attestation (`https://slsa.dev/provenance/v1`) for the same source archive.
- Verifies both attestations with GitHub CLI, requiring the expected repository, exact signer workflow path `.github/workflows/sbom-attestation.yml`, and the corresponding predicate type.

The separate `Validate Personal-AI-Library compatibility` workflow checks the cross-repository Skill-to-Tool mapping. It is not a step in this SBOM workflow, and the external repository is not included in the attested source archive or its SBOM.

## Permissions and trust boundary

Only the `attest` job receives:

- `contents: read`
- `id-token: write`
- `attestations: write`

The workflow does not grant `artifact-metadata: write`, `packages: write`, or repository-wide OIDC permissions. No long-lived signing key or secret is used. The workflow does not publish a container image or deploy to a host.

## Verification evidence

- PR #505 introduced the exact-source binding: the workflow now creates the source archive first, extracts it, and generates the SBOM from that extracted archive. Regression coverage was added in `TESTS/test_sbom_attestation_workflow.py`.
- The exact-subject-binding run [49516947911](https://github.com/HOADF-Team/AI-Toolbox/actions/runs/49516947911) completed successfully on commit `0ab0ed5f115c4be877ff9e59aff8a6176bf749ff`.
- The workflow also completed successfully on the documentation-review baseline main SHA `109375268a1a03233c73cb26afe6cf017f9e78c1` in run [49735465635](https://github.com/HOADF-Team/AI-Toolbox/actions/runs/49735465635).

## Security limits

- Attestations prove a signed claim about a digest and workflow identity; they do not prove that source code is safe, that the SBOM is complete, or that the runner/build process was uncompromised.
- SBOM inventory is not a vulnerability scan. Trivy and dependency audits remain separate controls.
- Syft cataloger coverage determines which components appear in the SBOM; an empty/invalid SBOM is rejected, but completeness cannot be guaranteed.
- Successful attestation verification does not establish human review, branch-protection enforcement, key custody outside GitHub, or the security of a downstream consumer.
- This workflow is not VPS hardening or production incident-response validation.

## References

- [GitHub artifact attestations](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/use-artifact-attestations)
- [actions/attest](https://github.com/actions/attest)
- [GitHub CLI attestation verification](https://cli.github.com/manual/gh_attestation_verify)
- [CycloneDX in-toto predicate](https://github.com/in-toto/attestation/blob/main/spec/predicates/cyclonedx.md)
