# Work 006 — bounded inventory command probe

**Статус:** IN_PROGRESS  
**PR:** [#459](https://github.com/HOADF-Team/AI-Toolbox/pull/459)  
**Ветка:** `audit/inventory-command-probe-bounds`  
**Head SHA:** `9eb42463b3411374cf01f1124b154f92fd603bf8`  
**Base SHA:** `2d645a466a17965fbcc11a756b501e1746173de5`

## Цель

Проверить, что `scripts/inventory.py::probe` запускает обнаруживаемую команду через bounded subprocess wrapper с фиксированным таймаутом и корректно отказывает при timeout/output limit. Это не делает произвольный PATH executable безопасным: доверенный PATH остаётся обязательной предпосылкой.

## Этапы и результаты

1. Baseline — выполнено: main SHA `2d645a466a17965fbcc11a756b501e1746173de5`; открыт PR #459; последний merge — PR #458.
2. Изучение реализации и тестов — выполнено: `scripts/inventory.py`, `scripts/bounded_process.py`, `TESTS/test_inventory.py`, `TESTS/test_bounded_process.py` и связанные проверки.
3. Проверка дублирования — выполнено: отдельной проверки делегирования `inventory.probe` ограниченному runner не найдено.
4. Регрессионные тесты — добавлены в `TESTS/test_inventory.py`: проверка аргументов bounded runner и fail-closed при timeout/output limit.
5. PR CI — общий результат FAILED: Security tools smoke tests — success (run `48933007420`); Python quality — failure (run `48933007441`). Причина failure пока не установлена; требуется полный job log.
6. Merge/post-merge — не выполнялись; PR открыт, merge запрещён до успешного CI.

## Изменённые файлы

- `TESTS/test_inventory.py` — два регрессионных теста.
- `docs/security-audit/coverage-matrix.md` в PR branch — новая строка `ENV-INVENTORY-COMMAND-PROBE-BOUNDS-001`, пока IN_PROGRESS.

## Следующее обязательное действие

Получить полный лог failed job run `48933007441`, определить первопричину и исправить только её. Затем повторить узкий тест, связанный набор и обязательный CI. Не менять статус на PASSED до успешных проверок.
