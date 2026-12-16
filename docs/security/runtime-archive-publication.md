# Runtime archive publication: security design

**Status:** Implemented and verified on GitHub Actions Ubuntu 26.04.1; Linux is the only supported publication platform  
**Scope:** `scripts/runtime_run_archive.py:create_runtime_archive`  
**Baseline reviewed:** `701643ef73de80ecf4b058a2744a6620df17d44c`

## Current implementation state

The implementation on `main`:
- keeps the destination-parent directory descriptor open through staging, verification, publication, and cleanup;
- creates the staging directory relative to that descriptor with mode 0700;
- writes and verifies staged files relative to the retained staging descriptor;
- publishes with Linux `renameat2(RENAME_NOREPLACE)`, with no ordinary-rename fallback;
- removes failed staging trees through descriptor-relative traversal and checks the staging root device/inode before removing its directory entry;
- fails closed outside Linux or when the no-replace primitive is unavailable;
- rejects hard-linked source files and archive entries by checking `st_nlink == 1` on the opened file descriptor during source reads, archive enumeration, and verification.

The implementation was merged to `main`. The complete Python quality suite passed with 587 unit tests, including the archive publication and race regressions; Ruff and mypy also passed. Catalog validation and SBOM/SLSA attestation verification passed on the preceding implementation commit. The no-replace and race regressions execute on the GitHub-hosted Ubuntu 26.04.1 runner. No filesystem type or cross-platform compatibility is claimed beyond that tested environment. Linux is the only supported publication platform; other platforms and filesystems that reject the required primitive fail closed. Same-effective-UID interference and crash durability remain outside the guarantees.

## Problem statement

At the reviewed baseline, the archive creator performed a no-follow preflight open of the destination parent, closed that descriptor, created a staging directory with path-based `tempfile.mkdtemp`, wrote and verified the staging tree through paths, and published it with `os.replace`. Exception cleanup used path-based `shutil.rmtree`. The audit-branch implementation above replaces that flow; its remaining guarantees are subject to the acceptance criteria below.

The preflight check does not pin the parent used by subsequent operations. A concurrent change to an ancestor or the parent entry can redirect later path-based operations. Separately, `os.replace` does not provide a no-replace contract: on POSIX it may replace an existing destination object (including an empty directory). The earlier existence check is therefore raceable.

PR #213 moved archive validation before publication and removed unsafe deletion of a destination after export failure. It did not close the parent-path or publication race described here.

## Security invariants

A secure publisher must preserve all of these invariants:

1. Resolve and open the destination parent without following symlinks, then retain that directory descriptor until publication or cleanup completes.
2. Create a uniquely named staging directory relative to the retained parent descriptor. Open it with directory and no-follow flags, and retain its descriptor.
3. Create all nested directories and files relative to the staging directory descriptor. Do not re-resolve the staging directory through its display path.
4. Verify the exact staged tree through the same pinned staging directory object before publication. The verifier must not silently reopen a mutable path and verify a different tree.
5. Publish the staging directory atomically relative to the retained parent descriptor, with an explicit **no-replace** guarantee. If the destination exists, fail without changing it.
6. On failure, remove only the staging object created by this invocation, using descriptor-relative traversal and identity checks. Never recursively delete a path that may now name another object.
7. If any required primitive or filesystem guarantee is unavailable, fail closed. There must be no fallback to `os.replace`, ordinary `os.rename`, path-based `mkdtemp`, or path-based recursive deletion.
8. Preserve existing archive format, deterministic manifest, size/count limits, and caller-supplied `file_validator` semantics.

## Platform publication primitives

### Linux

Use `renameat2(old_dir_fd, staging_name, new_dir_fd, destination_name, RENAME_NOREPLACE)`.

- The operation is Linux-specific and must be called through a verified libc symbol or a carefully isolated syscall wrapper.
- `RENAME_NOREPLACE` support depends on both kernel and filesystem. Treat `ENOSYS`, `EINVAL`, `EOPNOTSUPP`/equivalent, and other unsupported-operation errors as a hard failure.
- `EEXIST` means the destination was created by another actor; preserve it and report destination-exists.
- Do not retry with ordinary rename/replace.

### macOS

The documented candidate is `renameatx_np(..., RENAME_EXCL)`.

- The filesystem/volume must support exclusive renaming. Apple exposes a volume capability indicator for this feature.
- Runtime invocation must still handle unsupported-operation errors as a hard failure; a preflight capability hint is not a substitute for handling the actual operation result.
- Keep this path disabled until exercised on supported macOS versions and filesystems in CI or a dedicated test environment.

### Windows and other platforms

The current archive implementation relies on Unix directory-descriptor APIs and no-follow flags. This repository does not currently establish Windows support for the archive creator.

Do not claim Windows support based solely on the documented behavior of `os.rename`. A separate native implementation would need to prove all of the parent-pinning, staging, verification, cleanup, and atomic no-replace properties. Until then, fail closed with a specific unsupported-platform error.

Other Unix variants must also be explicitly qualified; do not infer support from the presence of `dir_fd` alone.

## Descriptor-relative staging design

Introduce a small, isolated internal publisher abstraction rather than scattering platform-specific calls through archive serialization:

- `open_destination_parent(path) -> parent_fd`: no-follow traversal of each parent component.
- `create_staging_directory(parent_fd) -> (staging_name, staging_fd)`: random name, exclusive creation, restrictive permissions.
- `write_file_at(staging_fd, relative_path, bytes)`: validates normalized relative paths; opens each directory component with no-follow semantics; creates files exclusively; writes all bytes and fsyncs before close.
- `scan_archive_at(staging_fd)` and `read_regular_file_at(staging_fd, relative_path)`: descriptor-rooted scan and reads used by the verifier, preserving all existing limits and manifest checks.
- `publish_directory_noreplace(parent_fd, staging_name, destination_name)`: platform adapter implementing only verified exclusive atomic publication.
- `remove_tree_at(parent_fd, staging_name, expected_staging_stat)`: descriptor-relative recursive cleanup; before removing the root entry, compare its device/inode with the originally opened staging directory.

Keep the staging directory private (mode 0700 where supported). This reduces exposure but is not a replacement for descriptor-relative operations.

## Threat model boundary

Directory descriptors pin the directory objects used by the operation and prevent ancestor-path substitution from redirecting operations after the descriptors have been opened. The publisher rejects destination parents with group/other write bits unless the sticky bit is set and the parent is owned by the effective user or root. The ownership condition matters because the owner of a sticky directory can still remove or rename entries created by other users. This permits ordinary user-owned output directories and trusted system sticky directories such as `/tmp`, while rejecting sticky directories controlled by another unprivileged principal.

This does **not** make a directory immune to a malicious process running under the same effective user identity with sufficient permission to mutate entries in the selected parent or staging directory. The implementation must not claim protection against arbitrary same-UID interference or privileged actors.

The no-replace publication primitive prevents clobbering a destination that appears concurrently; it does not by itself guarantee durable persistence after power loss. Durability guarantees (directory fsync and filesystem-specific behavior) should be treated as a separate requirement and tested before being claimed.

## Required regression tests

1. A destination created after the initial preflight but before publication is never overwritten, whether it is a file, symlink, empty directory, or non-empty directory.
2. A symlink or rename substitution of the textual parent path after opening the parent descriptor does not redirect staging creation, writes, publication, or cleanup.
3. Replacing the staging directory's textual name does not redirect writes or verification away from the pinned staging object.
4. A failure during source read, file write, manifest generation, validator execution, or verification removes only this invocation's staging directory.
5. A cleanup race cannot cause an unrelated directory substituted at the staging name to be recursively removed.
6. Unsupported kernel/filesystem/platform primitives fail closed and leave the destination untouched.
7. Two concurrent publishers targeting the same absent destination yield exactly one success; the other fails with destination-exists, and the winner's tree verifies.
8. Run the existing full archive/export test suites and repository Python quality checks.

Tests that simulate races must coordinate at explicit operation boundaries with deterministic hooks/barriers; avoid timing-only sleeps.

## Acceptance criteria

Do not merge an implementation until:

- all security invariants above are implemented;
- regression tests 1–8 pass;
- Linux CI passes on the supported filesystem;
- any additional platform advertised as supported has a real test job or documented test evidence;
- unsupported filesystems/platforms demonstrably fail closed;
- documentation states the tested platform/filesystem scope and the same-UID threat-model boundary.

## References

- Python `os` documentation: `dir_fd` support is platform-dependent; `dir_fd` is currently Unix-only. `os.replace` may replace an existing file and is not a no-replace primitive: https://docs.python.org/3/library/os.html
- Linux `renameat2(2)`: `RENAME_NOREPLACE` fails if the destination exists, but filesystem support is required: https://man7.org/linux/man-pages/man2/rename.2.html
- macOS `renameatx_np(2)`: `RENAME_EXCL` fails if the destination exists, subject to filesystem support: https://developer.apple.com/library/archive/documentation/System/Conceptual/ManPages_iPhoneOS/man2/renameatx_np.2.html
- Apple volume capability: `NSURLVolumeSupportsExclusiveRenamingKey`: https://developer.apple.com/documentation/foundation/urlresourcekey/volumesupportsexclusiverenamingkey

## Hard-link policy for source and archive trees

Directory archives are inode-self-contained: every regular file read from a source tree or accepted from an archive tree must have exactly one hard link (`fstat(fd).st_nlink == 1`). A hard link is rejected even when its directory entry is beneath the selected root, because another name for the same inode may exist outside that root.

The check is made against the opened descriptor, not a path-based `stat`, and is repeated when archive bytes are read after enumeration. This closes the scan/read substitution gap for hard-link aliases. Symbolic-link and special-file rejection remain in force. The policy does not claim protection against arbitrary same-effective-UID or privileged interference with mutable directories; callers remain responsible for appropriate host storage permissions.
