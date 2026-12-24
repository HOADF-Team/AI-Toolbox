# ISSUE-015 — Runtime archive verifier followed symlinked parent paths

**Тип:** подтверждённый дефект path validation  
**Статус:** PASSED  
**Компонент:** `scripts/runtime_run_archive.py::verify_runtime_archive`

## Первопричина

`verify_runtime_archive()` проверяла конечный компонент через `Path.is_symlink()`, затем вызывала `Path.resolve(strict=True)`. Если один из родительских компонентов пути был symlink, `resolve()` следовал по нему и заменял исходный путь физическим путём. Последующий descriptor-relative обход через `_archive_files()` уже не видел symlink и не мог применить предусмотренный запрет `O_NOFOLLOW` ко всем компонентам исходного пути.

В результате публичная функция обходила политику, которую отдельно обеспечивали `_archive_files()` и `read_regular_file()`.

## Исправление

В PR #544 удалено предварительное разрешение пути. Исходный путь передаётся в descriptor-relative traversal без нормализации через filesystem; `_open_root_directory()` отклоняет symlink в любом компоненте.

Добавлен регрессионный тест, который создаёт корректный архив, формирует symlink на родительский каталог и вызывает именно публичную `verify_runtime_archive()`. Ожидается fail-closed ошибка `archive_tree_unavailable`.

## Проверки и evidence

- Baseline main: `59d01045d28d262c9697f4faeaa747deb1abade5`.
- Fix PR [#544](https://github.com/HOADF-Team/AI-Toolbox/pull/544) squash-merged.
- Verified merge/main SHA: `a95696e792b9d19c96db834143d2cd471e81b278`.
- Public-API symlink-parent regression test added in `TESTS/test_runtime_run_archive.py`; implementation fix in `scripts/runtime_run_archive.py`.
- Required PR checks passed; post-merge CI on exact main SHA: 5/5 success.

## Область вывода

Проверка относится к корневому пути runtime archive и публичному verifier API; весь файловый API библиотеки этим не считается полностью проверенным.
