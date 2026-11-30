"""Race-resistant reads of files beneath an already selected directory.

Uses descriptor-relative traversal and O_NOFOLLOW for every path component.
The opened file descriptor pins the object actually read, even if directory
entries are concurrently renamed after the open.
"""
from __future__ import annotations

import os
import stat
from pathlib import Path, PurePosixPath

READ_CHUNK_BYTES = 1024 * 1024
DEFAULT_MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_RELATIVE_PATH_BYTES = 4096
MAX_PATH_COMPONENTS = 128
MAX_PATH_COMPONENT_BYTES = 255


class SafeFileError(OSError):
    """A path could not be opened as a regular, non-symlink file."""


def read_regular_file(
    root: Path,
    relative: str,
    *,
    max_bytes: int = DEFAULT_MAX_FILE_BYTES,
) -> bytes:
    """Read one regular file without following links or exceeding max_bytes."""
    if (
        not isinstance(max_bytes, int) or isinstance(max_bytes, bool)
        or max_bytes < 0
    ):
        raise SafeFileError("invalid_file_size_limit")
    if (
        not isinstance(relative, str) or not relative or chr(92) in relative or chr(0) in relative
        or any(0xD800 <= ord(char) <= 0xDFFF for char in relative)
    ):
        raise SafeFileError("unsafe_relative_path")
    if len(relative) > MAX_RELATIVE_PATH_BYTES:
        raise SafeFileError("relative_path_too_long")
    if len(relative.encode("utf-8")) > MAX_RELATIVE_PATH_BYTES:
        raise SafeFileError("relative_path_too_long")
    rel = PurePosixPath(relative)
    if rel.is_absolute() or any(part in {"", ".", ".."} for part in rel.parts):
        raise SafeFileError("unsafe_relative_path")
    if len(rel.parts) > MAX_PATH_COMPONENTS:
        raise SafeFileError("relative_path_too_deep")
    if any(len(part.encode("utf-8")) > MAX_PATH_COMPONENT_BYTES for part in rel.parts):
        raise SafeFileError("path_component_too_long")
    if rel.as_posix() != relative or ":" in rel.parts[0]:
        raise SafeFileError("unsafe_relative_path")
    if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY"):
        raise SafeFileError("secure_open_flags_unavailable")

    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptors: list[int] = []
    try:
        current_fd = os.open(Path(root), flags)
        descriptors.append(current_fd)
        for part in rel.parts[:-1]:
            current_fd = os.open(part, flags, dir_fd=current_fd)
            descriptors.append(current_fd)
        file_fd = os.open(
            rel.parts[-1], os.O_RDONLY | os.O_NOFOLLOW, dir_fd=current_fd
        )
        descriptors.append(file_fd)
        file_stat = os.fstat(file_fd)
        if not stat.S_ISREG(file_stat.st_mode):
            raise SafeFileError("not_a_regular_file")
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
