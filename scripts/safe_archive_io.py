"""Race-resistant reads of files beneath an already selected directory.

Uses descriptor-relative traversal and O_NOFOLLOW for every path component.
The opened file descriptor pins the object actually read, even if directory
entries are concurrently renamed after the open.
"""
from __future__ import annotations

import os
import stat
from pathlib import Path, PurePosixPath


class SafeFileError(OSError):
    """A path could not be opened as a regular, non-symlink file."""


def read_regular_file(root: Path, relative: str) -> bytes:
    if (
        not isinstance(relative, str) or not relative or chr(92) in relative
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
        current_fd = os.open(Path(root), flags)
        descriptors.append(current_fd)
        for part in rel.parts[:-1]:
            current_fd = os.open(part, flags, dir_fd=current_fd)
            descriptors.append(current_fd)
        file_fd = os.open(
            rel.parts[-1], os.O_RDONLY | os.O_NOFOLLOW, dir_fd=current_fd
        )
        descriptors.append(file_fd)
        if not stat.S_ISREG(os.fstat(file_fd).st_mode):
            raise SafeFileError("not_a_regular_file")
        chunks: list[bytes] = []
        while True:
            chunk = os.read(file_fd, 1024 * 1024)
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks)
    except OSError as exc:
        if isinstance(exc, SafeFileError):
            raise
        raise SafeFileError("secure_file_read_failed") from exc
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)
