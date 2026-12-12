# ISSUE-007 — Bounded inventory command probe coverage

**Тип:** задача на дополнительное тестовое покрытие; уязвимость не заявлена  
**Статус:** IN_PROGRESS  
**Компонент:** `scripts/inventory.py::probe`, `scripts/bounded_process.py::run_bounded_process`

## Цель
Проверить, что inventory probe запускает найденную команду через bounded process wrapper с фиксированным timeout и не возвращает availability/version при timeout или output-limit failure.

Это не делает произвольные PATH executables безопасными и не является sandbox. Доверенный PATH остаётся предпосылкой.

## Изменения
PR #461 добавляет два регрессионных теста в `TESTS/test_inventory.py`: делегирование bounded runner и fail-closed при timeout/output limit.

## CI
- PR #459 закрыт как superseded: его тестовая fixture содержала буквальные `\\n` вместо переводов строк, поэтому проверка строкового результата падала.
- Исправленная версия находится в PR #461: https://github.com/HOADF-Team/AI-Toolbox/pull/461.
- Проверенный head SHA: `1e36b7d550d96e9cce01e778ae658dd5e830a89e`.
- Python quality: success, run `48939701800` (Ruff, mypy и полный набор тестов).
- Security tools smoke tests: success, run `48939701810`.
- Оба workflow завершились успешно именно на указанном head SHA. PR #461 остаётся открытым, merge ещё не выполнен.

## Следующий шаг
PR CI успешен. Следующий шаг — завершить merge PR #461; после merge проверить новый main SHA и post-merge CI. До подтверждения post-merge workflow не считать задачу завершённой.
