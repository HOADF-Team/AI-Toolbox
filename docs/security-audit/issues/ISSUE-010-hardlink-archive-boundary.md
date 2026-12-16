# ISSUE-010 — Hard-link aliases in directory-based artifact archives

**Тип:** hardening observation; уязвимость не подтверждена  
**Статус:** PASSED  
**Компонент:** `scripts/safe_archive_io.py::read_regular_file`, `scripts/runtime_run_archive.py::_archive_files`, archive creation and verification

## Наблюдение

The descriptor-relative reader rejects symbolic links and non-regular files, but it does not inspect `st_nlink`. A regular file entry inside a source/archive directory may therefore be a hard link to the same inode that is also named outside that directory. The archive scanner also classifies entries using `is_file(follow_symlinks=False)`, which treats hard links as regular files.

## Evidence — 2026-12-15

- Reviewed `scripts/safe_archive_io.py`: `read_regular_file` opens each path component with `O_NOFOLLOW`, verifies `S_ISREG`, bounds the read, and optionally checks permissions. It does not reject or report a link count greater than one.
- Reviewed `scripts/runtime_run_archive.py`: `_archive_files` rejects symlinks and special files, but accepts regular-file entries without checking inode link count. Archive creation copies bytes into a fresh staging tree; archive verification reads directory entries and verifies their manifest digests.
- Reviewed `TESTS/test_runtime_run_archive.py` and the canonical historical coverage matrix. Existing scenarios cover symlinks, FIFOs, sockets, path traversal, TOCTOU, and regular-file constraints; no dedicated hard-link alias scenario was found.
- A local filesystem characterization created a hard link inside a selected root to a file outside it. Both names had the same device/inode, `st_nlink == 2`, the entry was a regular file, and reading through the in-root name returned the same bytes as the outside name.
- This confirms the filesystem behavior and the absence of an application-level link-count check. It does **not** prove privilege escalation or a confidentiality breach in the repository's supported deployment model.

## Impact and boundary

A hard link is not a symbolic-link traversal: the directory entry itself remains beneath the selected root, but it aliases an inode that may also have an outside name. If an untrusted actor can create entries in a source/archive tree and the process can read a target file that the actor could not otherwise access, this may undermine the intended self-contained archive boundary. On Linux, protected-hardlink policy and file ownership/permissions constrain which links an unprivileged actor can create. The repository currently documents host ownership of storage paths; no attacker-writable archive-root deployment contract was established in this pass.

## Decision

Do not classify this as a confirmed vulnerability and do not change runtime behavior yet. A policy decision is needed on whether directory archives must be inode-self-contained and whether source/archive roots may ever be writable by less-trusted principals. If the answer is yes, add descriptor-based `st_nlink` enforcement and regression tests at both archive creation and verification boundaries. If roots are host-owned and not attacker-writable, document that permission requirement and retain the current behavior.

## Tests and changes

- No repository test was added: the supported hard-link policy is not yet specified, and rejecting legitimate hard-linked source files could be a compatibility change.
- No runtime code changed.
- Local characterization only; no project CI result is claimed.

## Next step

Confirm the host storage threat model for source/archive directories; resume with a narrowly scoped implementation and regression test only if hard-link aliases must be rejected.


## Follow-up assessment — 2026-12-16 (main `35dcc3d2d3df3592a4a3501e7595c562b2da9ae4`)

A targeted follow-up reviewed the current archive interfaces and their documented storage boundary:

- `scripts/runtime_archive_export.py::create_cryptographic_runtime_archive` accepts an explicit caller-supplied `source_root`, resolves it, and reads only the explicit file map through `read_regular_file`. No source-root owner or write-permission policy is enforced by this function.
- `scripts/runtime_archive_verification.py::verify_runtime_archive_cryptographically` accepts an explicit `archive_root`; the integration contract describes the archive as untrusted input. The verifier snapshots bytes after package verification.
- `scripts/runtime_run_archive.py` validates ownership/permissions of the **destination parent** used for publication and creates private staging directories (mode `0700`). That check does not establish a policy for the source root or an already-existing archive root.
- `docs/security/runtime-archive-publication.md` documents the destination-parent and same-effective-UID limits, but does not define whether source/archive roots may be writable by less-trusted principals. `INTEGRATION/RUNTIME-RUN-ARCHIVE.md` requires rejection of symlinks and non-regular files but does not specify hard-link rejection.

This narrows the uncertainty: destination publication has an explicit permission boundary, while source and verification roots remain caller-selected inputs without a documented ownership contract. The hard-link behavior remains a **hardening observation**, not a confirmed vulnerability; no privilege escalation or confidentiality breach has been demonstrated.

No runtime code or tests were changed. Do not add an `st_nlink` rejection until the archive contract explicitly decides whether hard-linked regular files are invalid (inode-self-contained policy) and the host specifies who may write source/archive roots. If that policy is adopted, add tests at both export/source-read and archive-verification boundaries; otherwise document the required host permissions and retain current compatibility.

## Implementation — 2026-12-16

The archive contract now adopts an inode-self-contained policy: source files and archive entries with `st_nlink != 1` are rejected. This is a compatibility-hardening rule, not a claim that the earlier behavior was a confirmed vulnerability.

- `scripts/safe_archive_io.py::read_regular_file` has an opt-in `require_single_link` policy and checks `st_nlink` using `os.fstat()` on the opened descriptor. The default remains unchanged for unrelated callers.
- `scripts/runtime_run_archive.py` enforces the policy for source files, staging-tree scans, manifest reads, and payload reads. The scanner opens each entry relative to its pinned directory descriptor and checks the opened inode before accepting it.
- `scripts/runtime_archive_export.py` applies the same rule during cryptographic-export preflight and maps hard-link rejection to a specific export error.
- `scripts/runtime_archive_verification.py` applies the rule to archived metadata, payloads, trust files, and archived registry snapshots. External host-supplied trust inputs retain their separate policy.
- Regression tests cover the opt-in reader behavior, source-file rejection in both archive creation APIs, and rejection of a hard-linked file during archive verification.
- `INTEGRATION/RUNTIME-RUN-ARCHIVE.md` and `docs/security/runtime-archive-publication.md` now state the policy and descriptor-based enforcement.

**Validation — PASSED (2026-12-16):** PR #514 squash-merged; merge commit and confirmed `main` SHA `08e5b0df9693e576834d3ab2d47db7ba80eb853c`. PR CI completed 3/3 success. Post-merge CI on the exact merge SHA completed 5/5 success: Ruff and mypy `49831716435`, catalog validation `49831716523`, security tools `49831716505`, SBOM/provenance `49831716720`, external Skills mapping `49831716892`. Regression tests cover the opt-in safe reader, ordinary archive source creation and verification, and cryptographic export preflight. The finding remains a hardening observation; no privilege escalation or confidentiality breach was confirmed.
