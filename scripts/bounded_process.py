"""Subprocess execution with bounded captured output for security-sensitive tools."""
from __future__ import annotations

import subprocess
import threading
from collections.abc import Sequence
from typing import BinaryIO, Literal, overload

DEFAULT_MAX_PROCESS_OUTPUT_BYTES = 1024 * 1024
_READ_CHUNK_BYTES = 8192


class ProcessOutputLimitError(ValueError):
    """Raised when a child process exceeds a captured stream limit."""


@overload
def run_bounded_process(
    command: Sequence[str],
    *,
    input: bytes | None = None,
    check: bool = False,
    capture_output: bool = True,
    text: Literal[False] = False,
    timeout: float | None = None,
    max_output_bytes: int = DEFAULT_MAX_PROCESS_OUTPUT_BYTES,
) -> subprocess.CompletedProcess[bytes]: ...


@overload
def run_bounded_process(
    command: Sequence[str],
    *,
    input: bytes | None = None,
    check: bool = False,
    capture_output: bool = True,
    text: Literal[True],
    timeout: float | None = None,
    max_output_bytes: int = DEFAULT_MAX_PROCESS_OUTPUT_BYTES,
) -> subprocess.CompletedProcess[str]: ...


def run_bounded_process(
    command: Sequence[str],
    *,
    input: bytes | None = None,
    check: bool = False,
    capture_output: bool = True,
    text: bool = False,
    timeout: float | None = None,
    max_output_bytes: int = DEFAULT_MAX_PROCESS_OUTPUT_BYTES,
) -> subprocess.CompletedProcess[str | bytes]:
    """Run a process while independently bounding captured stdout and stderr."""
    if not command or any(not isinstance(part, str) or not part for part in command):
        raise ValueError("process_command_must_be_nonempty_strings")
    if type(max_output_bytes) is not int or max_output_bytes < 0:
        raise ValueError("invalid_process_output_limit")
    if not capture_output:
        raise ValueError("bounded_process_capture_required")
    if input is not None and not isinstance(input, bytes):
        raise ValueError("process_input_must_be_bytes")

    process = subprocess.Popen(
        list(command),
        stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdout is not None and process.stderr is not None
    output = {"stdout": bytearray(), "stderr": bytearray()}
    exceeded = threading.Event()

    def terminate() -> None:
        exceeded.set()
        try:
            process.kill()
        except OSError:
            pass

    def drain(stream: BinaryIO, name: str) -> None:
        buffer = output[name]
        while True:
            chunk = stream.read(_READ_CHUNK_BYTES)
            if not chunk:
                return
            if len(buffer) + len(chunk) > max_output_bytes:
                terminate()
                return
            buffer.extend(chunk)

    def write_input() -> None:
        if process.stdin is None:
            return
        try:
            if input:
                process.stdin.write(input)
                process.stdin.flush()
        except (BrokenPipeError, OSError):
            pass
        finally:
            try:
                process.stdin.close()
            except OSError:
                pass

    readers = [
        threading.Thread(target=drain, args=(process.stdout, "stdout"), daemon=True),
        threading.Thread(target=drain, args=(process.stderr, "stderr"), daemon=True),
    ]
    for reader in readers:
        reader.start()
    writer = None
    if input is not None:
        writer = threading.Thread(target=write_input, daemon=True)
        writer.start()

    try:
        returncode = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        try:
            process.kill()
        except OSError:
            pass
        process.wait()
        if writer is not None:
            writer.join()
        for reader in readers:
            reader.join()
        process.stdout.close()
        process.stderr.close()
        raise subprocess.TimeoutExpired(
            list(command),
            timeout,
            output=bytes(output["stdout"]),
            stderr=bytes(output["stderr"]),
        ) from exc

    if writer is not None:
        writer.join()
    for reader in readers:
        reader.join()
    process.stdout.close()
    process.stderr.close()
    if exceeded.is_set():
        raise ProcessOutputLimitError("process_output_limit_exceeded")

    stdout: str | bytes = bytes(output["stdout"])
    stderr: str | bytes = bytes(output["stderr"])
    if text:
        stdout = stdout.decode("utf-8", errors="replace")
        stderr = stderr.decode("utf-8", errors="replace")
    completed = subprocess.CompletedProcess(list(command), returncode, stdout, stderr)
    if check and returncode != 0:
        raise subprocess.CalledProcessError(
            returncode, list(command), output=stdout, stderr=stderr
        )
    return completed
