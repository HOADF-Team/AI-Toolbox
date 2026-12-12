# ISSUE-005 — Approval principal / identity binding

**Тип:** граница ответственности между библиотекой и host application  
**Статус:** BLOCKED  
**Компонент:** `scripts/approval_consumption.py`, `scripts/handoff_runtime.py::execute_with_adapter`

## Суть
Generic runtime проверяет replay и контекст выполнения (run/workflow/task/stage/action), но не моделирует authenticated principal. Подлинность approval и authorization policy делегированы host через `approval_verifier`.

## Влияние и границы
Само по себе это не подтверждённая уязвимость библиотеки: host boundary явно описан. Но host integration не должна считать одной проверки подписи или run context достаточной для авторизации конкретного пользователя/сервиса.

## Требуемая гарантия host
До adapter invocation host должен независимо аутентифицировать caller и связать approval issuer/subject, operation scope и target с этим caller и политикой. Verifier должен fail closed при несовпадении.

## Доказательства
Историческая оценка 2026-12-10; исходная запись `HANDOFF-APPROVAL-PRINCIPAL-BINDING-001`, commit reference `5ccbe250` (assessment only). Host identity provider/integration в проверенном call path отсутствует.

## Следующий шаг
Проверять в отдельной host integration, когда она появится. Не создавать unit test в AI-Toolbox, который притворяется доказательством внешней аутентификации.
