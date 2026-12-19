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
from bounded_process import run_bounded_process  # noqa: E402


@unittest.skipUnless(os.name == "nt", "Windows process-tree diagnostic")
class WindowsProcessTreeAuditTests(unittest.TestCase):
    @staticmethod
    def _is_process_running(pid: int) -> bool:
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
            return False
        try:
            # WAIT_TIMEOUT means the process object is still running.
            return kernel32.WaitForSingleObject(handle, 0) == 0x00000102
        finally:
            kernel32.CloseHandle(handle)

    def test_audit_current_fallback_leaves_grandchild_alive(self) -> None:
        """Reproduce the known gap; replace this diagnostic after implementing cleanup."""
        with tempfile.TemporaryDirectory() as directory:
            pid_file = Path(directory) / "grandchild.pid"
            grandchild_code = (
                "import os,pathlib,sys,time; "
                f"pathlib.Path({str(pid_file)!r}).write_text(str(os.getpid())); "
                "time.sleep(30)"
            )
            leader_code = (
                "import subprocess,sys,time; "
                f"subprocess.Popen([sys.executable, '-c', {grandchild_code!r}]); "
                "time.sleep(30)"
            )
            grandchild_pid: int | None = None
            try:
                with self.assertRaises(subprocess.TimeoutExpired):
                    run_bounded_process(
                        [sys.executable, "-c", leader_code],
                        timeout=0.75,
                    )

                deadline = time.monotonic() + 5
                while time.monotonic() < deadline and not pid_file.exists():
                    time.sleep(0.05)
                self.assertTrue(pid_file.exists(), "grandchild did not publish its PID")
                grandchild_pid = int(pid_file.read_text(encoding="utf-8"))

                self.assertTrue(
                    self._is_process_running(grandchild_pid),
                    "The current Windows fallback unexpectedly terminated the grandchild; "
                    "replace this diagnostic with a positive regression assertion.",
                )
            finally:
                # The audit intentionally reproduces an orphan; always clean it up.
                if grandchild_pid is None and pid_file.exists():
                    try:
                        grandchild_pid = int(pid_file.read_text(encoding="utf-8"))
                    except ValueError:
                        grandchild_pid = None
                if grandchild_pid is not None:
                    subprocess.run(
                        ["taskkill", "/PID", str(grandchild_pid), "/T", "/F"],
                        capture_output=True,
                        text=True,
                        timeout=5,
                        check=False,
                    )


if __name__ == "__main__":
    unittest.main()
