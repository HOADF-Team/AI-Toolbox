"""Subprocess execution with bounded captured output for security-sensitive tools."""
from __future__ import annotations

import math
import os
import signal
import subprocess
import threading
import time
from io import BufferedReader
from collections.abc import Sequence
from typing import Any, BinaryIO, cast

DEFAULT_MAX_PROCESS_OUTPUT_BYTES = 1024 * 1024
MAX_PROCESS_INPUT_BYTES = 16 * 1024 * 1024
MAX_PROCESS_OUTPUT_BYTES = 16 * 1024 * 1024
_READ_CHUNK_BYTES = 8192


class ProcessOutputLimitError(ValueError):
    """Raised when a child process exceeds a captured stream limit."""


class _WindowsProcessJob:
    """Contain a Windows process and its descendants in a kill-on-close Job Object."""

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        class BasicLimitInformation(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_longlong),
                ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class IoCounters(ctypes.Structure):
            _fields_ = [
                ("ReadOperationCount", ctypes.c_ulonglong),
                ("WriteOperationCount", ctypes.c_ulonglong),
                ("OtherOperationCount", ctypes.c_ulonglong),
                ("ReadTransferCount", ctypes.c_ulonglong),
                ("WriteTransferCount", ctypes.c_ulonglong),
                ("OtherTransferCount", ctypes.c_ulonglong),
            ]

        class ExtendedLimitInformation(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", BasicLimitInformation),
                ("IoInfo", IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        self._ctypes = ctypes
        self._get_last_error = getattr(ctypes, "get_last_error")
        self._win_error = getattr(ctypes, "WinError")
        self._kernel32 = getattr(ctypes, "WinDLL")("kernel32", use_last_error=True)
        self._kernel32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
        self._kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        self._kernel32.SetInformationJobObject.argtypes = (
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD
        )
        self._kernel32.SetInformationJobObject.restype = wintypes.BOOL
        self._kernel32.AssignProcessToJobObject.argtypes = (
            wintypes.HANDLE, wintypes.HANDLE
        )
        self._kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
        self._kernel32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
        self._kernel32.TerminateJobObject.restype = wintypes.BOOL
        self._kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        self._kernel32.CloseHandle.restype = wintypes.BOOL

        self._handle = self._kernel32.CreateJobObjectW(None, None)
        if not self._handle:
            raise self._win_error(self._get_last_error())
        self._lock = threading.Lock()

        limits = ExtendedLimitInformation()
        # Closing the final Job Object handle must terminate every assigned process.
        limits.BasicLimitInformation.LimitFlags = 0x00002000  # KILL_ON_JOB_CLOSE
        if not self._kernel32.SetInformationJobObject(
            self._handle,
            9,  # JobObjectExtendedLimitInformation
            ctypes.byref(limits),
            ctypes.sizeof(limits),
        ):
            error = self._get_last_error()
            self.close()
            raise self._win_error(error)

    def assign(self, process: subprocess.Popen[Any]) -> None:
        import ctypes
        from ctypes import wintypes

        class ThreadEntry32(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ThreadID", wintypes.DWORD),
                ("th32OwnerProcessID", wintypes.DWORD),
                ("tpBasePri", self._ctypes.c_long),
                ("tpDeltaPri", self._ctypes.c_long),
                ("dwFlags", wintypes.DWORD),
            ]

        process_handle = wintypes.HANDLE(getattr(process, "_handle"))
        if not self._kernel32.AssignProcessToJobObject(self._handle, process_handle):
            error = self._get_last_error()
            self.close()
            raise self._win_error(error)

        # Popen created the process suspended. Resume its primary thread only
        # after Job Object assignment, closing the child-spawn race.
        self._kernel32.CreateToolhelp32Snapshot.argtypes = (
            wintypes.DWORD, wintypes.DWORD
        )
        self._kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        self._kernel32.Thread32First.argtypes = (
            wintypes.HANDLE, self._ctypes.POINTER(ThreadEntry32)
        )
        self._kernel32.Thread32First.restype = wintypes.BOOL
        self._kernel32.Thread32Next.argtypes = (
            wintypes.HANDLE, self._ctypes.POINTER(ThreadEntry32)
        )
        self._kernel32.Thread32Next.restype = wintypes.BOOL
        self._kernel32.OpenThread.argtypes = (
            wintypes.DWORD, wintypes.BOOL, wintypes.DWORD
        )
        self._kernel32.OpenThread.restype = wintypes.HANDLE
        self._kernel32.ResumeThread.argtypes = (wintypes.HANDLE,)
        self._kernel32.ResumeThread.restype = wintypes.DWORD

        snapshot = self._kernel32.CreateToolhelp32Snapshot(0x00000004, 0)
        invalid_handle = self._ctypes.c_void_p(-1).value
        if not snapshot or snapshot == invalid_handle:
            error = self._get_last_error()
            self.close()
            raise self._win_error(error)
        try:
            entry = ThreadEntry32()
            entry.dwSize = self._ctypes.sizeof(entry)
            found_thread = self._kernel32.Thread32First(
                snapshot, self._ctypes.byref(entry)
            )
            while found_thread:
                if entry.th32OwnerProcessID == process.pid:
                    thread_handle = self._kernel32.OpenThread(
                        0x0002, False, entry.th32ThreadID
                    )  # THREAD_SUSPEND_RESUME
                    if not thread_handle:
                        error = self._get_last_error()
                        self.close()
                        raise self._win_error(error)
                    try:
                        if self._kernel32.ResumeThread(thread_handle) == 0xFFFFFFFF:
                            error = self._get_last_error()
                            self.close()
                            raise self._win_error(error)
                    finally:
                        self._kernel32.CloseHandle(thread_handle)
                    return
                found_thread = self._kernel32.Thread32Next(
                    snapshot, self._ctypes.byref(entry)
                )
            self.close()
            raise RuntimeError("windows_process_primary_thread_not_found")
        finally:
            self._kernel32.CloseHandle(snapshot)

    def terminate(self) -> None:
        # Closing the kill-on-close job also covers an API termination failure.
        with self._lock:
            if self._handle:
                self._kernel32.TerminateJobObject(self._handle, 1)
                self._kernel32.CloseHandle(self._handle)
                self._handle = None

    def close(self) -> None:
        with self._lock:
            if self._handle:
                self._kernel32.CloseHandle(self._handle)
                self._handle = None


def run_bounded_process(
    command: Sequence[str],
    *,
    input: bytes | None = None,
    check: bool = False,
    capture_output: bool = True,
    text: bool = False,
    timeout: float | None = None,
    max_output_bytes: int = DEFAULT_MAX_PROCESS_OUTPUT_BYTES,
) -> subprocess.CompletedProcess[Any]:
    """Run a process while independently bounding captured stdout and stderr."""
    if not command or any(not isinstance(part, str) or not part for part in command):
        raise ValueError("process_command_must_be_nonempty_strings")
    if (
        type(max_output_bytes) is not int
        or max_output_bytes < 0
        or max_output_bytes > MAX_PROCESS_OUTPUT_BYTES
    ):
        raise ValueError("invalid_process_output_limit")
    timeout_is_finite = True
    if isinstance(timeout, (int, float)) and not isinstance(timeout, bool):
        try:
            timeout_is_finite = math.isfinite(timeout)
        except OverflowError:
            timeout_is_finite = False
    if timeout is not None and (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not timeout_is_finite
        or timeout <= 0
    ):
        raise ValueError("invalid_process_timeout")
    if not capture_output:
        raise ValueError("bounded_process_capture_required")
    if input is not None and not isinstance(input, bytes):
        raise ValueError("process_input_must_be_bytes")
    if input is not None and len(input) > MAX_PROCESS_INPUT_BYTES:
        raise ValueError("process_input_limit_exceeded")

    windows_job = _WindowsProcessJob() if os.name == "nt" else None
    process: subprocess.Popen[Any] | None = None
    try:
        process = subprocess.Popen(
            list(command),
            stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=os.name == "posix",
            creationflags=0x00000004 if windows_job is not None else 0,
        )
        if windows_job is not None:
            # Assign before starting capture workers so all subsequently spawned
            # descendants inherit the Job Object membership.
            windows_job.assign(process)
    except BaseException:
        if process is not None:
            process.kill()
            process.wait()
        if windows_job is not None:
            windows_job.close()
        raise
    assert process is not None
    try:
        stdout_stream = process.stdout
        stderr_stream = process.stderr
        assert stdout_stream is not None and stderr_stream is not None
        output = {"stdout": bytearray(), "stderr": bytearray()}
        exceeded = threading.Event()

        def kill_process_tree() -> None:
            try:
                if os.name == "posix":
                    os.killpg(process.pid, signal.SIGKILL)
                elif windows_job is not None:
                    windows_job.terminate()
                else:
                    process.kill()
            except OSError:
                pass

        def terminate() -> None:
            exceeded.set()
            kill_process_tree()

        def drain(stream: BinaryIO, name: str) -> None:
            buffer = output[name]
            while True:
                chunk = cast(BufferedReader, stream).read1(_READ_CHUNK_BYTES)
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
            threading.Thread(target=drain, args=(stdout_stream, "stdout"), daemon=True),
            threading.Thread(target=drain, args=(stderr_stream, "stderr"), daemon=True),
        ]
        for reader in readers:
            reader.start()
        writer = None
        if input is not None:
            writer = threading.Thread(target=write_input, daemon=True)
            writer.start()

        def join_workers() -> bool:
            workers = ([writer] if writer is not None else []) + readers
            cleanup_timeout = timeout
            if cleanup_timeout is None and exceeded.is_set():
                # Output overflow is itself a termination condition; do not let an
                # escaped descendant keep the capture threads alive indefinitely.
                cleanup_timeout = 1.0
            deadline = (
                None if cleanup_timeout is None
                else time.monotonic() + cleanup_timeout
            )
            for worker in workers:
                if deadline is None:
                    worker.join()
                else:
                    remaining = max(0.0, deadline - time.monotonic())
                    worker.join(min(remaining, threading.TIMEOUT_MAX))
            return any(worker.is_alive() for worker in workers)

        def close_finished_streams() -> None:
            for stream, reader in zip((stdout_stream, stderr_stream), readers):
                if not reader.is_alive():
                    stream.close()

        try:
            returncode = process.wait(timeout=timeout)
            # A successful leader may still leave background descendants holding
            # inherited pipes or running after the bounded command has completed.
            kill_process_tree()
        except subprocess.TimeoutExpired as exc:
            kill_process_tree()
            process.wait()
            join_workers()
            close_finished_streams()
            raise subprocess.TimeoutExpired(
                list(command),
                timeout if timeout is not None else 0.0,
                output=bytes(output["stdout"]),
                stderr=bytes(output["stderr"]),
            ) from exc

        workers_alive = join_workers()
        close_finished_streams()
        if exceeded.is_set():
            raise ProcessOutputLimitError("process_output_limit_exceeded")
        if workers_alive:
            # A descendant can deliberately detach from the process group while
            # retaining inherited pipes. Never let reader/writer joins defeat the
            # caller's timeout; leave daemon workers to finish when those handles
            # are eventually closed by the descendant.
            raise subprocess.TimeoutExpired(
                list(command),
                timeout if timeout is not None else 0.0,
                output=bytes(output["stdout"]),
                stderr=bytes(output["stderr"]),
            )

        stdout: Any = bytes(output["stdout"])
        stderr: Any = bytes(output["stderr"])
        if text:
            stdout = stdout.decode("utf-8", errors="replace")
            stderr = stderr.decode("utf-8", errors="replace")
        completed = subprocess.CompletedProcess(list(command), returncode, stdout, stderr)
        if check and returncode != 0:
            raise subprocess.CalledProcessError(
                returncode, list(command), output=stdout, stderr=stderr
            )
        return completed
    finally:
        if windows_job is not None:
            windows_job.close()
