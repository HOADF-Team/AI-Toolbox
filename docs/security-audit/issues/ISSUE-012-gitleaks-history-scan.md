# ISSUE-012 — Gitleaks does not scan deleted Git history

**Type:** security-scanner coverage observation; no exposed secret confirmed  
**Status:** PASSED — history-scan hardening merged and verified  
**Component:** `.github/workflows/security-tools.yml`, `.gitleaksignore`, `TESTS/test_security_tools_workflow.py`  
**Implementation PR:** [#508](https://github.com/HOADF-Team/AI-Toolbox/pull/508)  
**Merge SHA:** `dd886ac7dc644904f687b6628fcd92790a312ff6`

## Observation

The original security workflow checked out only the latest commit (`fetch-depth: 1`) and ran `gitleaks dir` against the working tree. This detected secrets present in current files but did not inspect deleted content retained in Git history.

Gitleaks distinguishes directory scanning from Git scanning: `gitleaks dir` scans files, while `gitleaks git` scans repository commit patches using Git history.

## Triage of initial history findings

The first full-history run found six `private-key` matches. Review of the exact historical lines showed that all six were false positives:
- private-key marker strings used by the archive exporter and CLI to reject private-key material;
- a synthetic test fixture containing only a private-key marker string, not an actual key.

No actual private key material or exposed credential was identified in these six matches. The repository now records only the six exact Gitleaks fingerprints in `.gitleaksignore`; the private-key detection rule is not disabled and no broad path or rule suppression was added.

## Implemented hardening

- The security-tools workflow fetches full commit history with `fetch-depth: 0`.
- The existing redacted working-tree scan remains enabled.
- A redacted `gitleaks git` scan now checks history reachable from the checked-out commit and fails on unignored findings.
- Added regression tests for full-history checkout, both Gitleaks scan modes, and the exact six-item false-positive allowlist.
- Updated `TESTS/SECURITY-TOOL-SMOKE.md` with the precise scan boundary.

## Validation evidence

- PR head: `adceede6064fd66498cc8339372c509f52308ba4`.
- PR CI: 2/2 success — Python quality and Security tools smoke tests.
- Python quality: Ruff and mypy passed; full suite **794 tests, OK**. All three new regression tests passed.
- PR history scan: **2,581 commits scanned; no leaks found** after the six exact false-positive fingerprints were allowlisted.
- PR #508 squash-merged; exact new `main` SHA: `dd886ac7dc644904f687b6628fcd92790a312ff6`.
- Post-merge CI on that exact SHA: **4/4 success**:
  - Python quality — run `49735022544`
  - Security tools smoke tests — run `49735022584`
  - Personal-AI-Library compatibility workflow — run `49735022530`
  - SBOM and build provenance attestations — run `49735022520`
- Post-merge Gitleaks: working-tree scan found no leaks; history scan checked **2,582 commits** and found no unignored leaks.
- Post-merge Python quality: Ruff, mypy and full suite **794 tests, OK**.

## Classification and boundary

This was a scanner-coverage hardening observation, not a confirmed application vulnerability or an actual secret leak. The scan covers Git history reachable from the checked-out commit; it does not claim coverage of unreachable Git objects, deleted remote refs that are not fetched, or every possible secret format.

The issue is closed as `PASSED`. Reopen only if the workflow, Gitleaks configuration, ignore fingerprints, or repository history changes materially.
