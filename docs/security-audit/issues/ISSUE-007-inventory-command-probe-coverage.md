# ISSUE-007 — Bounded inventory command probe coverage

**Тип:** задача на дополнительное тестовое покрытие; уязвимость не заявлена  
**Статус:** IN_PROGRESS  
**Компонент:** `scripts/inventory.py::probe`, `scripts/bounded_process.py::run_bounded_process`

## Цель
Проверить, что inventory probe запускает найденную команду через bounded process wrapper с фиксированным timeout и не возвращает availability/version при timeout или output-limit failure.

Это не делает произвольные PATH executables безопасными и не является sandbox. Доверенный PATH остаётся предпосылкой.

## Изменения
PR #459 добавляет два регрессионных теста в `TESTS/test_inventory.py`: делегирование bounded runner и fail-closed при timeout/output limit.

## CI
- Security tools smoke tests: success, run `48933007420`.
- Python quality: failure, run `48933007441`; полный unit suite упал, причина пока не установлена.
- PR: https://github.com/HOADF-Team/AI-Toolbox/pull/459
- Head SHA: `9eb42463b3411374cf01f1124b154f92fd603bf8`.

## Следующий шаг
Получить полный лог failed job, определить первопричину, исправить её и выполнить узкий тест → связанный набор → обязательный полный CI. Не merge до полного успеха.
