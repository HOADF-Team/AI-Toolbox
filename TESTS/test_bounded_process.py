from __future__ import annotations

import os
import subprocess
import signal
import tempfile
import sys
import time
import unittest

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from bounded_process import (  # noqa: E402
    ProcessOutputLimitError,
    run_bounded_process,
)


class BoundedProcessTests(unittest.TestCase):
    def test_captures_small_stdout_and_stderr(self) -> None:
        result = run_bounded_process(
            [sys.executable, "-c", "import sys; print('ok'); print('warn', file=sys.stderr)"],
            text=True,
            timeout=5,
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.splitlines(), ["ok"])
        self.assertEqual(result.stderr.splitlines(), ["warn"])

    def test_bounds_stdout_and_terminates_child(self) -> None:
        with self.assertRaises(ProcessOutputLimitError):
            run_bounded_process(
                [sys.executable, "-c", "print('x' * 4096)"],
                max_output_bytes=128,
                timeout=5,
            )

    def test_bounds_stderr_independently(self) -> None:
        with self.assertRaises(ProcessOutputLimitError):
            run_bounded_process(
                [sys.executable, "-c", "import sys; print('x' * 4096, file=sys.stderr)"],
                max_output_bytes=128,
                timeout=5,
            )

    def test_passes_bounded_stdin_bytes(self) -> None:
        result = run_bounded_process(
            [sys.executable, "-c", "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"],
            input=b"exact input",
            timeout=5,
        )
        self.assertEqual(result.stdout, b"exact input")

    def test_timeout_kills_child(self) -> None:
        with self.assertRaises(subprocess.TimeoutExpired):
            run_bounded_process(
                [sys.executable, "-c", "import time; time.sleep(10)"],
                timeout=0.05,
            )

    @unittest.skipUnless(os.name == "posix", "process-group termination is POSIX-specific")
    def test_normal_exit_cleans_up_background_descendant_holding_pipes(self) -> None:
        code = (
            "import subprocess,sys; "
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(10)']); "
            "print('leader finished', flush=True)"
        )
        started = time.monotonic()
        result = run_bounded_process(
            [sys.executable, "-c", code],
            text=True,
            timeout=2,
        )
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(result.stdout, "leader finished\n")

    @unittest.skipUnless(os.name == "posix", "process-group termination is POSIX-specific")
    def test_timeout_kills_descendant_holding_output_pipes(self) -> None:
        code = (
            "import subprocess,sys,time; "
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(10)']); "
            "time.sleep(10)"
        )
        started = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            run_bounded_process(
                [sys.executable, "-c", code],
                timeout=0.1,
            )
        self.assertLess(time.monotonic() - started, 3)

    @unittest.skipUnless(os.name == "posix", "process-group termination is POSIX-specific")
    def test_output_limit_kills_descendant_holding_output_pipes(self) -> None:
        code = (
            "import subprocess,sys,time; "
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(10)']); "
            "print('x' * 4096, flush=True); time.sleep(10)"
        )
        started = time.monotonic()
        with self.assertRaises(ProcessOutputLimitError):
            run_bounded_process(
                [sys.executable, "-c", code],
                max_output_bytes=128,
                timeout=2,
            )
        self.assertLess(time.monotonic() - started, 3)

    @unittest.skipUnless(os.name == "posix", "session detachment is POSIX-specific")
    def test_detached_descendant_cannot_block_capture_past_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pid_file = root / "detached-child.pid"
            leader_code = (
                "import pathlib,subprocess,sys; "
                "child=subprocess.Popen([sys.executable, '-c', "
                "'import time; time.sleep(30)'], start_new_session=True); "
                f"pathlib.Path({str(pid_file)!r}).write_text(str(child.pid)); "
                "print('leader finished', flush=True)"
            )
            runner_code = (
                "import sys; "
                f"sys.path.insert(0, {str(ROOT / 'scripts')!r}); "
                "from bounded_process import run_bounded_process; "
                f"run_bounded_process([sys.executable, '-c', {leader_code!r}], timeout=0.1)"
            )
            runner = subprocess.Popen(
                [sys.executable, "-c", runner_code],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                runner.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.fail("detached descendant made run_bounded_process exceed its timeout")
            finally:
                if pid_file.exists():
                    try:
                        os.kill(int(pid_file.read_text(encoding="utf-8")), signal.SIGKILL)
                    except (ProcessLookupError, ValueError):
                        pass
                if runner.poll() is None:
                    runner.kill()
                    runner.wait(timeout=2)
            _, stderr = runner.communicate(timeout=2)
            self.assertNotEqual(runner.returncode, 0)
            self.assertIn("TimeoutExpired", stderr)

    def test_check_raises_called_process_error(self) -> None:
        with self.assertRaises(subprocess.CalledProcessError):
            run_bounded_process(
                [sys.executable, "-c", "raise SystemExit(7)"],
                check=True,
                timeout=5,
            )

    def test_rejects_output_limit_above_absolute_cap(self) -> None:
        from bounded_process import MAX_PROCESS_OUTPUT_BYTES

        with self.assertRaisesRegex(ValueError, "invalid_process_output_limit"):
            run_bounded_process(
                [sys.executable, "-c", "pass"],
                max_output_bytes=MAX_PROCESS_OUTPUT_BYTES + 1,
            )

    def test_rejects_oversized_stdin_before_spawning(self) -> None:
        from bounded_process import MAX_PROCESS_INPUT_BYTES

        with self.assertRaisesRegex(ValueError, "process_input_limit_exceeded"):
            run_bounded_process(
                [sys.executable, "-c", "pass"],
                input=b"x" * (MAX_PROCESS_INPUT_BYTES + 1),
            )

    def test_rejects_invalid_timeouts_before_spawning(self) -> None:
        for timeout in (
            0, -1, float("nan"), float("inf"), True, "1", float("-inf"),
            10**10_000,
        ):
            with self.subTest(timeout=timeout):
                with self.assertRaisesRegex(ValueError, "invalid_process_timeout"):
                    run_bounded_process(
                        [sys.executable, "-c", "pass"],
                        timeout=timeout,
                    )

    def test_rejects_boolean_output_limit(self) -> None:
        with self.assertRaisesRegex(ValueError, "invalid_process_output_limit"):
            run_bounded_process(
                [sys.executable, "-c", "pass"],
                max_output_bytes=True,
            )


if __name__ == "__main__":
    unittest.main()
