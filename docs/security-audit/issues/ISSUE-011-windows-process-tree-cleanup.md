# ISSUE-011 — Windows child-process tree cleanup boundary

**Тип:** platform hardening observation; уязвимость не подтверждена  
**Статус:** PASSED — Windows process-tree cleanup implemented and verified on PR and post-merge CI  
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

## Решение по поддержке Windows (2026-12-16)

Проверены публичные проектные документы и CI configuration:

- `README.md` описывает обнаружение фактической среды исполнения и проверку совместимости с платформой, но не объявляет перечень ОС, поддерживаемых самим AI-Toolbox.
- `AGENTS.md` требует записывать платформы для отдельных инструментов в каталоге; это не является заявлением о поддержке Windows самим репозиторием.
- `TESTS/ENVIRONMENT-DISCOVERY.md` описывает запуск в текущем target environment, но не обещает Windows-совместимость.
- `pyproject.toml` задаёт Python 3.12, но не задаёт classifiers или платформенный контракт.
- Проверенный обязательный Python quality workflow использует только `ubuntu-latest`; Windows runner в проверенных CI evidence не обнаружен.
- В проверенном коде `bounded_process.py` присутствует не-POSIX fallback, но сам по себе fallback не доказывает полноценную поддержку Windows.

**Вывод:** репозиторий не объявляет Windows поддерживаемой платформой и не предоставляет Windows CI evidence. Поэтому корректный статус — **Windows support: NOT DECLARED / NOT VERIFIED**, а не «Windows поддерживается» и не «Windows официально не поддерживается». До принятия отдельного продуктового решения Windows нельзя включать в подтверждённую платформенную гарантию.

## Рекомендация

Не внедрять Windows Job Objects только на основании этого наблюдения. Сначала владелец проекта должен выбрать платформенную политику:
- если Windows входит в scope — объявить поддержку, добавить Windows CI и реализовать/проверить process-tree cleanup (например, Job Object с kill-on-close);
- если Windows вне scope — явно задокументировать POSIX-only гарантию и поведение/ограничения на других ОС.

До этого runtime code остаётся без изменений, finding остаётся OBSERVATION, а Windows cleanup не считается PASSED.

## Повторная проверка на актуальном main (2026-12-19)

**Baseline:** `e26814c461d1e6a48f78f8c00e8119a3c3488638` (последний merge — PR #527). Открытых PR на момент проверки нет; post-merge CI на этом SHA — **5/5 completed/success** (Python quality, Security tools smoke tests, Validate catalog, Personal-AI-Library compatibility, SBOM/provenance).

Повторно проверены текущие версии:
- `scripts/bounded_process.py` (blob `a879195c57c6b485e460eefed8329b9705072ec5`);
- `TESTS/test_bounded_process.py` (blob `ed1b96352c7e72e3b4eadbe777b77e78cb006c88`);
- `pyproject.toml` (blob `a412f3ed6a90a5a9735b6e59cecf8bcb9069e369`);
- `.github/workflows/python-quality.yml` (blob `5ba9e84a89f113f4b981774448f4c7002758960c`);
- `README.md` (blob `f6c26388c4bb52b422f3b6cb88499acd14e5bdaa`).

**Подтверждение реализации:** Windows fallback по-прежнему вызывает `process.kill()`; process-group cleanup после нормального завершения и тесты потомков по-прежнему ограничены POSIX. Python quality workflow использует только `ubuntu-latest`. README и `pyproject.toml` не объявляют Windows поддерживаемой ОС. Тестовый набор в CI на текущем main прошёл в составе Python quality, но это Linux-run и не является Windows runtime evidence.

**Решение владельца:** по состоянию на 2026-12-19 вопрос включения Windows в официальный платформенный контракт отложен; это не является ни заявлением о поддержке Windows, ни решением объявить продукт POSIX-only.

**Итог:** новых дефектов и регрессий в рамках этой повторной проверки не обнаружено. Runtime-код и тесты не менялись; Windows Job Objects и Windows-specific tests не добавлялись, поскольку платформа не включена в подтверждённый scope. Статус остаётся **OBSERVATION**, Windows support — **NOT DECLARED / NOT VERIFIED**. Вернуться к реализации только после отдельного решения о платформенной политике.


## Windows runtime diagnostic (2026-12-19, PR #529)

**Environment:** GitHub-hosted windows-latest runner, Microsoft Windows Server 2025 (10.0.26100), CPython 3.12.10.

- Added TESTS/test_bounded_process_windows.py, a Windows-only audit probe. It starts a leader and a grandchild that inherits the capture handles, times out the leader, checks the grandchild process handle, and always cleans up the intentionally surviving grandchild with taskkill.
- Added a windows-process-audit job to .github/workflows/python-quality.yml; it runs both the existing bounded-process tests and the Windows-specific diagnostic.
- The existing focused suite initially exposed a test portability issue: text output used Windows CRLF, while the test asserted Unix LF. The assertions now compare splitlines(); no runtime behavior was changed.
- On the corrected PR head, TESTS.test_bounded_process: 14 tests, 10 passed, 4 POSIX-only tests skipped.
- TESTS.test_bounded_process_windows: 1 test passed. The probe confirmed that after the wrapper times out and terminates the direct child, the grandchild is still running. The probe then terminated that grandchild in its cleanup block.
- Evidence: Python quality workflow run 50505152316, Windows job 155836958519; Windows job completed successfully. This successful diagnostic means the known limitation was reproduced, not fixed.
- The initial failed Windows baseline run was corrected only for newline portability and rerun successfully. The runtime file scripts/bounded_process.py remains unchanged.

**Итог:** Windows runtime behavior is now dynamically tested and the process-tree cleanup gap is confirmed. ISSUE-011 remains OBSERVATION; Windows support remains NOT DECLARED / NOT VERIFIED. If the owner includes Windows in the supported platform scope, the next engineering task is to implement reliable process-tree containment/termination and replace this observation probe with positive regression tests. Do not mark the cleanup behavior PASSED.


## Реализация Windows process-tree cleanup (2026-12-19, PR #529)

**Решение по scope:** реализована и проверяется поддержка Windows именно для run_bounded_process. Это не означает, что все инструменты и интеграции AI-Toolbox в целом уже подтверждены для Windows.

**Изменение первопричины:**
- На Windows создаётся Job Object с JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE.
- Дочерний процесс создаётся с CREATE_SUSPENDED, назначается в Job Object, и только после успешного назначения его первичный поток возобновляется. Это не оставляет окна, в котором дочерний процесс мог бы создать потомка до включения группового контроля.
- Для завершения используется TerminateJobObject; закрытие Job Object дополнительно обеспечивает остановку всех оставшихся процессов.
- Группа завершается при тайм-ауте, превышении лимита вывода и штатном завершении лидера. POSIX process-group поведение оставлено без изменения.
- Если создание/назначение Job Object или возобновление потока не удаётся, запуск завершается ошибкой, а не переходит к небезопасному прямому process.kill() fallback.

**Регрессионные проверки:**
- Windows runner: GitHub-hosted Windows Server 2025, CPython 3.12.10.
- Существующий focused suite: 14 тестов, 10 passed, 4 POSIX-only skipped.
- Новые Windows regression tests: **3/3 passed**:
  1. Потомок, создаваемый сразу после старта процесса, завершается при timeout родителя.
  2. Потомок завершается при превышении лимита вывода.
  3. Потомок, удерживающий stdout/stderr, завершается после штатного выхода лидера.
- Windows job: workflow run 50506389180, job 155840788361.
- На PR head cea2e83f471ae01557cb30c98c8d269cd1f7f9b2 все обязательные проверки PR завершились успешно: Python quality 50506389180, Security tools 50506389191, Validate catalog 50506389195, Trading engines smoke 50506389139. Python quality включает Ruff, mypy и полный Linux unit suite; отдельный Windows job завершился успешно.
- Ранее неудачные CI попытки были промежуточными: они выявили несовместимость platform-specific ctypes typing и ошибки тестовой фикстуры. Исправления включены в текущий head; неудачные попытки не считаются результатом текущей версии.

**Статус:** PASSED — реализация, Windows regression tests, PR CI и post-merge CI успешно завершены.


## Post-merge verification (2026-12-19)

- PR #529 merged by squash; merge commit and confirmed main SHA: ad13a3f689d6a2fd933cbdf8d93b132179d25c52.
- Post-merge CI on that exact main SHA: **6/6 completed/success**:
  - Python quality: run 50506850951; includes Ruff, mypy, full Linux unit suite and Windows bounded-process job 155842216440.
  - Security tools smoke tests: run 50506850974.
  - Validate catalog: run 50506851023.
  - Validate Personal-AI-Library compatibility: run 50506850957.
  - SBOM and build provenance attestations: run 50506850960.
  - Trading engines smoke tests: run 50506850911.
- Windows bounded-process regression tests on the post-merge main commit: **3/3 passed**; focused baseline: 10 passed, 4 POSIX-only skipped.
- No open PRs at post-merge verification.
- Final ISSUE-011 status: **PASSED** for Windows process-tree cleanup in run_bounded_process. This does not certify every AI-Toolbox tool or integration as Windows-compatible.

