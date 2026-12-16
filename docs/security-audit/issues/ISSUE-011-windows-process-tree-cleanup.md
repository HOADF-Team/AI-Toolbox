# ISSUE-011 — Windows child-process tree cleanup boundary

**Тип:** platform hardening observation; уязвимость не подтверждена  
**Статус:** OBSERVATION  
**Компонент:** `scripts/bounded_process.py`, callers in inventory / preflight / runtime archive CLI  
**Базовый SHA проверки:** `45ab66216a47b14bb799e483827a59662568316c`

## Наблюдение

`run_bounded_process` terminates the whole process group on POSIX, but its non-POSIX fallback terminates only the direct child:

- `Popen` uses `start_new_session=os.name == "posix"`.
- `kill_process_tree()` calls `os.killpg(process.pid, SIGKILL)` on POSIX and `process.kill()` otherwise.
- The post-success descendant cleanup is also guarded by `if os.name == "posix"`.
- Existing descendant lifecycle regression tests are skipped unless `os.name == "posix"`.

Python 3.12 documentation specifies that on Windows `Popen.kill()` is an alias for `terminate()`, and `terminate()` invokes Win32 `TerminateProcess()` for the child process. It does not provide process-tree termination. See [Python 3.12 subprocess documentation](https://docs.python.org/3.12/library/subprocess.html#subprocess.Popen.kill).

## Возможное влияние и границы

On Windows, if a direct child starts a descendant that inherits stdout/stderr and then exits, the descendant may remain alive and keep the capture readers open. With a finite timeout the wrapper can eventually raise `TimeoutExpired`, but it does not terminate that descendant. With `timeout=None`, the worker joins can wait indefinitely.

This behavior is confirmed by the implementation and documented `subprocess.Popen.kill()` semantics. It is **not classified as an application vulnerability**: the repository does not currently declare Windows as a supported execution platform, and the available CI evidence is Linux-based. No claim is made that an attacker can exploit this in the current supported deployment boundary.

## Проверенные материалы

- `scripts/bounded_process.py` — process creation, termination fallback, normal-exit cleanup and worker joins.
- `TESTS/test_bounded_process.py` — POSIX-only tests cover normal exit, timeout, output-limit termination and detached descendants; no Windows process-tree test exists.
- Call sites reviewed: `scripts/inventory.py`, `scripts/run_skill_preflight.py`, `scripts/runtime_archive_cli.py`. Current call sites pass finite timeouts; the public helper still accepts `timeout=None`.
- Historical overlap checked: `BOUNDED-PROCESS-DETACHED-DESCENDANT-TIMEOUT-001` already covers POSIX detached descendants and is not duplicated here.

## Изменения и проверки

- Runtime code unchanged.
- No regression test added: no Windows runner or declared Windows support contract is currently present, so a platform-specific test would not be executable in the available CI evidence.
- Static source review completed on main SHA `45ab66216a47b14bb799e483827a59662568316c`.
- No dynamic Windows test was run.

## Следующий шаг

Confirm whether Windows is a supported platform for AI-Toolbox execution. If yes, add a Windows CI job and implement/test process-tree ownership (for example, a Windows Job Object with kill-on-close) before claiming descendant cleanup. If Windows is out of scope, document the POSIX-only process-tree guarantee and reject or clearly document unsupported Windows usage.