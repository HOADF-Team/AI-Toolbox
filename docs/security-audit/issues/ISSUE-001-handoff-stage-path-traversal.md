# ISSUE-001 — Handoff stage ID path traversal

**Тип:** подтверждённый исторический дефект  
**Статус:** PASSED (исправлено и проверено)  
**Компонент:** `scripts/validate_handoff_payloads.py::stage_artifact_path`, `load_stage_artifacts`

## Суть
CLI ранее использовал JSON-controlled `stage['id']` при построении пути к файлу артефакта без предварительной проверки безопасного формата. Разделители пути и сегменты `..` могли вывести чтение за пределы `--artifacts-dir`.

## Причина и влияние
Недоверенное значение управляло файловым путём до чтения артефакта. Подтверждён риск path traversal при обработке специально сформированного workflow payload. Это локальное чтение файлов за пределами каталога артефактов, а не доказательство RCE.

## Исправление
PR #440 добавил ограниченную грамматику portable stage ID и отказ до вызова file loader. Регрессионные тесты проверяют traversal и другие недопустимые значения.

## Доказательства
- Тесты: `TESTS/test_validate_handoff_payloads.py::HandoffPayloadStagePathTests`.
- PR: https://github.com/HOADF-Team/AI-Toolbox/pull/440
- Merge SHA: `e327300fdb7497173074eca288840ac76f8c9f20`.
- PR CI: Python quality, Security tools, Validate catalog — успешно.
- Post-merge CI: четыре workflow — успешно (согласно исторической записи).

## Изменённые файлы
`scripts/validate_handoff_payloads.py`, `TESTS/test_validate_handoff_payloads.py`.

## Следующий шаг
Не повторять сценарий без изменения реализации. При изменении построения artifact paths проверить сохранение той же гарантии.
