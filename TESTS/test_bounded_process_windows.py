from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from bounded_process import (  # noqa: E402
    ProcessOutputLimitError,
    run_bounded_process,
)


@unittest.skipUnless(os.name == "nt", "Windows Job Object regression tests")
class WindowsProcessTreeTests(unittest.TestCase):
    @staticmethod
    def _assert_process_exited(pid: int, timeout: float = 5) -> None:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = (ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong)
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_ulong)
        kernel32.WaitForSingleObject.restype = ctypes.c_ulong
        kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
        kernel32.CloseHandle.restype = ctypes.c_int

        synchronize = 0x00100000
        handle = kernel32.OpenProcess(synchronize, False, pid)
        if not handle:
            # A process that has already exited may no longer be openable.
            return
        try:
            wait_object_0 = 0
            result = kernel32.WaitForSingleObject(handle, int(timeout * 1000))
            if result != wait_object_0:
                raise AssertionError(
                    f"descendant process {pid} remained alive after Job Object cleanup "
                    f"(WaitForSingleObject={result:#x})"
                )
        finally:
            kernel32.CloseHandle(handle)

    @staticmethod
    def _grandchild_program(pid_file: Path) -> str:
        return (
            "import os,pathlib,time; "
            f"pathlib.Path({str(pid_file)!r}).write_text(str(os.getpid())); "
            "time.sleep(30)"
        )

    def _start_grandchild_code(self, pid_file: Path, *, leader_sleep: bool) -> str:
        grandchild = self._grandchild_program(pid_file)
        lines = [
            "import pathlib,subprocess,sys,time",
            f"subprocess.Popen([sys.executable, '-c', {grandchild!r}])",
        ]
        if leader_sleep:
            lines.append("time.sleep(30)")
        else:
            lines.extend(
                [
                    "deadline=time.monotonic()+5",
                    f"pid_file=pathlib.Path({str(pid_file)!r})",
                    "while not pid_file.exists() and time.monotonic()<deadline:",
                    "    time.sleep(0.05)",
                    "print('leader finished', flush=True)",
                ]
            )
        return "\n".join(lines)

    def _read_grandchild_pid(self, pid_file: Path) -> int:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not pid_file.exists():
            time.sleep(0.05)
        self.assertTrue(pid_file.exists(), "grandchild did not publish its PID")
        return int(pid_file.read_text(encoding="utf-8"))

    def test_timeout_terminates_grandchild(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            pid_file = Path(directory) / "grandchild.pid"
            leader_code = self._start_grandchild_code(pid_file, leader_sleep=True)

            with self.assertRaises(subprocess.TimeoutExpired):
                run_bounded_process(
                    [sys.executable, "-c", leader_code],
                    timeout=1.5,
                )

            self._assert_process_exited(self._read_grandchild_pid(pid_file))

    def test_output_limit_terminates_grandchild(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            pid_file = Path(directory) / "grandchild.pid"
            grandchild = self._grandchild_program(pid_file)
            leader_code = "\\n".join(
                [
                    "import pathlib,subprocess,sys,time",
                    f"subprocess.Popen([sys.executable, '-c', {grandchild!r}])",
                    "deadline=time.monotonic()+5",
                    f"pid_file=pathlib.Path({str(pid_file)!r})",
                    "while not pid_file.exists() and time.monotonic()<deadline:",
                    "    time.sleep(0.05)",
                    "print('x' * 4096, flush=True)",
                    "time.sleep(30)",
                ]
            )

            with self.assertRaises(ProcessOutputLimitError):
                run_bounded_process(
                    [sys.executable, "-c", leader_code],
                    max_output_bytes=128,
                    timeout=5,
                )

            self._assert_process_exited(self._read_grandchild_pid(pid_file))

    def test_successful_leader_exit_terminates_grandchild_holding_pipes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            pid_file = Path(directory) / "grandchild.pid"
            leader_code = self._start_grandchild_code(pid_file, leader_sleep=False)

            result = run_bounded_process(
                [sys.executable, "-c", leader_code],
                text=True,
                timeout=5,
            )

            self.assertEqual(result.stdout.splitlines(), ["leader finished"])
            self._assert_process_exited(self._read_grandchild_pid(pid_file))


if __name__ == "__main__":
    unittest.main()
