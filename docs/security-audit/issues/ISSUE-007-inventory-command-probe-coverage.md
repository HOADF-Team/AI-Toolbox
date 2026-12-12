# ISSUE-007 — Bounded inventory command probe coverage

**Тип:** задача на дополнительное тестовое покрытие; уязвимость не заявлена  
**Статус:** PASSED  
**Компонент:** `scripts/inventory.py::probe`, `scripts/bounded_process.py::run_bounded_process`

## Цель
Проверить, что inventory probe запускает найденную команду через bounded process wrapper с фиксированным timeout и не возвращает availability/version при timeout или output-limit failure.

Это не делает произвольные PATH executables безопасными и не является sandbox. Доверенный PATH остаётся предпосылкой.

## Изменения
PR #461 добавляет два регрессионных теста в `TESTS/test_inventory.py`: делегирование bounded runner и fail-closed при timeout/output limit.

## CI
- PR #459 закрыт как superseded: его тестовая fixture содержала буквальные `\\n` вместо переводов строк, поэтому проверка строкового результата падала.
- Исправленная версия находится в PR #461: https://github.com/HOADF-Team/AI-Toolbox/pull/461.
- Проверенный PR head SHA: `1e36b7d550d96e9cce01e778ae658dd5e830a89e`.
- Python quality: success, run `48939701800` (Ruff, mypy и полный набор тестов).
- Security tools smoke tests: success, run `48939701810`.
- PR #461 объединён; merge commit: `e4fce98244c3442fdba28e05a1f16b75338b86a7`.
- Post-merge на merge SHA `e4fce98244c3442fdba28e05a1f16b75338b86a7`: Python quality run `48950141886`, Security tools smoke tests run `48950142114`, Validate Personal-AI-Library compatibility run `48950141869` и SBOM/build provenance run `48950141839` — все четыре завершились `success`.

## Следующий шаг
Проверка завершена: PR CI и все четыре post-merge workflow успешны. Повторно запускать этот сценарий без изменения кода, зависимостей или обнаружения регрессии не требуется.
