# ISSUE-010 — Hard-link aliases in directory-based artifact archives

**Тип:** hardening observation; уязвимость не подтверждена  
**Статус:** OBSERVATION  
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
