# ISSUE-007 — Bounded inventory command probe coverage

**Тип:** задача на дополнительное тестовое покрытие; уязвимость не заявлена  
**Статус:** IN_PROGRESS  
**Компонент:** `scripts/inventory.py::probe`, `scripts/bounded_process.py::run_bounded_process`

## Цель
Проверить, что inventory probe запускает найденную команду через bounded process wrapper с фиксированным timeout и не возвращает availability/version при timeout или output-limit failure.

Это не делает произвольные PATH executables безопасными и не является sandbox. Доверенный PATH остаётся предпосылкой.

## Изменения
PR #461 (исправленная ветка); прежний PR #459 закрыт как superseded добавляет два регрессионных теста в `TESTS/test_inventory.py`: делегирование bounded runner и fail-closed при timeout/output limit.

## CI
- Security tools smoke tests: success, run `48933007420`.
- Python quality: предыдущий PR #459 завершился failure в одном новом тесте: fixture содержал буквальные `\\n`, а не переводы строк. Исправлено в PR #461; ожидается повторный CI.
- PR: https://github.com/HOADF-Team/AI-Toolbox/pull/459
- Head SHA: `e97a1704b28858f38563faf9aace3a5915365104`.

## Следующий шаг
После PR #461 выполнить узкий тест → связанный набор → полный CI. Не merge до полного успеха.
