# ISSUE-012 — Gitleaks does not scan deleted Git history

**Type:** security-scanner coverage observation; no exposed secret confirmed  
**Status:** IN_PROGRESS — history-scan hardening under validation  
**Component:** `.github/workflows/security-tools.yml`, `TESTS/SECURITY-TOOL-SMOKE.md`  
**Base SHA:** `5ff613367bca31203b64eb9645691cbd5ee18c33`

## Observation

The security workflow checks out the repository with `fetch-depth: 1` and runs `gitleaks dir` against the working tree. This detects secrets present in current files, but it does not inspect deleted content retained in Git commit history.

The existing security smoke contract explicitly documented this limitation. Gitleaks distinguishes directory scanning from Git scanning: `gitleaks dir` scans files, while `gitleaks git` scans repository commit patches using Git history.

## Impact and boundaries

A credential committed in an earlier revision and later removed from the current tree is not detected by the existing Gitleaks step. This is a detection-coverage gap, not evidence that a real credential was exposed in this repository. No actual secret finding or compromise is asserted.

The proposed scan covers history reachable from the checked-out commit. It does not claim coverage of unreachable Git objects, deleted remote refs that are not fetched, or every possible secret format.

## Planned hardening

- Fetch full commit history for the security-tools job.
- Keep the existing redacted working-tree scan.
- Add a redacted `gitleaks git` scan with a failing exit code for findings.
- Add a regression test that protects checkout depth and both scan modes.
- Update the security smoke contract to state the exact coverage boundary.

## Validation

- Static source review completed at base SHA `5ff613367bca31203b64eb9645691cbd5ee18c33`.
- Gitleaks upstream documentation confirms that `git` scans repository history and `dir` scans directories/files: https://github.com/gitleaks/gitleaks
- Runtime validation and CI are pending. Do not mark this issue PASSED until the targeted test, PR CI, merge, and exact-SHA post-merge CI succeed.

## Classification

Hardening observation only. Do not describe this as a confirmed application vulnerability or an actual secret leak.
