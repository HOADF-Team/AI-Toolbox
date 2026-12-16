"""Race-resistant reads of files beneath an already selected directory.

Uses descriptor-relative traversal and O_NOFOLLOW for every path component.
The opened file descriptor pins the object actually read, even if directory
entries are concurrently renamed after the open.
"""
from __future__ import annotations

import os
import secrets
import stat
from pathlib import Path, PurePosixPath

READ_CHUNK_BYTES = 1024 * 1024
DEFAULT_MAX_FILE_BYTES = 64 * 1024 * 1024


class SafeFileError(OSError):
    """A path could not be opened as a regular, non-symlink file."""


def _open_root_directory(root: Path, flags: int) -> int:
    """Open every root path component without following symbolic links."""
    parts = root.parts
    if root.is_absolute():
        descriptor = os.open(root.anchor, flags)
        parts = parts[1:]
    else:
        descriptor = os.open(".", flags)

    try:
        for part in parts:
            if part in {"", ".", ".."}:
                raise SafeFileError("unsafe_root_path")
            next_descriptor = os.open(part, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = next_descriptor
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def read_regular_file(
    root: Path | int,
    relative: str,
    *,
    max_bytes: int = DEFAULT_MAX_FILE_BYTES,
    require_private_permissions: bool = False,
    require_single_link: bool = False,
) -> bytes:
    """Read one regular file without following links or exceeding max_bytes."""
    if (
        not isinstance(max_bytes, int) or isinstance(max_bytes, bool)
        or max_bytes < 0
    ):
        raise SafeFileError("invalid_file_size_limit")
    if not isinstance(require_private_permissions, bool):
        raise SafeFileError("invalid_private_permission_policy")
    if not isinstance(require_single_link, bool):
        raise SafeFileError("invalid_single_link_policy")
    if (
        not isinstance(relative, str) or not relative or chr(92) in relative or chr(0) in relative
    ):
        raise SafeFileError("unsafe_relative_path")
    rel = PurePosixPath(relative)
    if rel.is_absolute() or any(part in {"", ".", ".."} for part in rel.parts):
        raise SafeFileError("unsafe_relative_path")
    if rel.as_posix() != relative or ":" in rel.parts[0]:
        raise SafeFileError("unsafe_relative_path")
    if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY"):
        raise SafeFileError("secure_open_flags_unavailable")

    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptors: list[int] = []
    try:
        current_fd = os.dup(root) if isinstance(root, int) else _open_root_directory(Path(root), flags)
        descriptors.append(current_fd)
        for part in rel.parts[:-1]:
            current_fd = os.open(part, flags, dir_fd=current_fd)
            descriptors.append(current_fd)
        file_fd = os.open(
            rel.parts[-1],
            os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0),
            dir_fd=current_fd,
        )
        descriptors.append(file_fd)
        file_stat = os.fstat(file_fd)
        if not stat.S_ISREG(file_stat.st_mode):
            raise SafeFileError("not_a_regular_file")
        if require_single_link and file_stat.st_nlink != 1:
            raise SafeFileError("hard_link_not_allowed")
        if (
            require_private_permissions and os.name == "posix"
            and file_stat.st_mode & 0o077
        ):
            raise SafeFileError("file_permissions_too_open")
        if file_stat.st_size > max_bytes:
            raise SafeFileError("file_size_limit_exceeded")
        chunks: list[bytes] = []
        total = 0
        while True:
            # Read at most one byte beyond the limit so growth after fstat is
            # detected without allowing an unbounded allocation.
            remaining_with_sentinel = max_bytes - total + 1
            chunk = os.read(file_fd, min(READ_CHUNK_BYTES, remaining_with_sentinel))
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise SafeFileError("file_size_limit_exceeded")
            chunks.append(chunk)
        return b"".join(chunks)
    except (OSError, ValueError) as exc:
        if isinstance(exc, SafeFileError):
            raise
        raise SafeFileError("secure_file_read_failed") from exc
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def write_regular_file(
    root: Path | int,
    relative: str,
    content: bytes,
    *,
    max_bytes: int = DEFAULT_MAX_FILE_BYTES,
    mode: int = 0o600,
    overwrite: bool = True,
) -> None:
    """Atomically write bytes beneath root without following path components.

    When overwrite is true, the final directory entry is atomically replaced;
    an existing symlink is replaced as a link and is never followed.
    """
    if type(content) is not bytes:
        raise SafeFileError("file_content_must_be_bytes")
    if (
        not isinstance(max_bytes, int) or isinstance(max_bytes, bool)
        or max_bytes < 0
    ):
        raise SafeFileError("invalid_file_size_limit")
    if len(content) > max_bytes:
        raise SafeFileError("file_size_limit_exceeded")
    if type(mode) is not int or mode < 0 or mode > 0o777:
        raise SafeFileError("invalid_file_mode")
    if not isinstance(overwrite, bool):
        raise SafeFileError("invalid_overwrite_policy")
    if (
        not isinstance(relative, str) or not relative or chr(92) in relative or chr(0) in relative
    ):
        raise SafeFileError("unsafe_relative_path")
    rel = PurePosixPath(relative)
    if rel.is_absolute() or any(part in {"", ".", ".."} for part in rel.parts):
        raise SafeFileError("unsafe_relative_path")
    if rel.as_posix() != relative or ":" in rel.parts[0]:
        raise SafeFileError("unsafe_relative_path")
    if (
        not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY")
        or os.rename not in os.supports_dir_fd
    ):
        raise SafeFileError("secure_open_flags_unavailable")

    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptors: list[int] = []
    temporary_name: str | None = None
    current_fd = -1
    try:
        current_fd = os.dup(root) if isinstance(root, int) else _open_root_directory(Path(root), directory_flags)
        descriptors.append(current_fd)
        for part in rel.parts[:-1]:
            current_fd = os.open(part, directory_flags, dir_fd=current_fd)
            descriptors.append(current_fd)

        final_name = rel.parts[-1]
        if overwrite:
            file_fd = -1
            for _ in range(8):
                candidate = f".{final_name}.tmp-{secrets.token_hex(12)}"
                try:
                    file_fd = os.open(
                        candidate,
                        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                        mode,
                        dir_fd=current_fd,
                    )
                except FileExistsError:
                    continue
                temporary_name = candidate
                break
            if file_fd < 0:
                raise SafeFileError("temporary_file_creation_failed")
        else:
            file_fd = os.open(
                final_name,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                mode,
                dir_fd=current_fd,
            )

        try:
            view = memoryview(content)
            while view:
                written = os.write(file_fd, view)
                if written <= 0:
                    raise SafeFileError("secure_file_write_failed")
                view = view[written:]
            os.fsync(file_fd)
        finally:
            os.close(file_fd)

        if overwrite:
            assert temporary_name is not None
            os.rename(
                temporary_name,
                final_name,
                src_dir_fd=current_fd,
                dst_dir_fd=current_fd,
            )
            temporary_name = None
    except FileExistsError:
        raise
    except (OSError, ValueError) as exc:
        if isinstance(exc, SafeFileError):
            raise
        raise SafeFileError("secure_file_write_failed") from exc
    finally:
        if temporary_name is not None and current_fd >= 0:
            try:
                os.unlink(temporary_name, dir_fd=current_fd)
            except OSError:
                pass
        for descriptor in reversed(descriptors):
            os.close(descriptor)
