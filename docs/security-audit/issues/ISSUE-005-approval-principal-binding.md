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

## Проверка библиотечного контракта (2026-12-27)

Проверены актуальные реализации `scripts/handoff_runtime.py::execute_with_adapter`,
`_strict_approval_context_errors`, `scripts/approval_consumption.py` и существующие
approval regression tests на `main` SHA `680324cbccb1016508be1088c6cdc3b26723b9a7`.

**Результат:** отдельный identity-provider API в AI-Toolbox добавлять не следует.
Библиотека уже предоставляет точку интеграции `approval_verifier`. В strict mode
runtime передаёт verifier-у изолированную копию approval record и принимает только
результат, тождественный `True`; исключение или любой другой результат блокирует
выполнение. Проверка выполняется до consumption ledger и до вызова adapter.

Безопасный host-контракт для этой точки:
1. Host получает principal из собственной доверенной session/authentication boundary,
   а не из параметра запроса, Skill, workflow payload или adapter.
2. Host создаёт verifier closure, захватывающий неизменяемый snapshot этого principal.
3. Verifier проверяет подлинность approval и связывает его issuer/subject с principal,
   а также проверяет разрешённые operation, target, stage/action и execution context.
   Недостаточно проверить только подпись или наличие произвольного `user_id`.
4. Verifier возвращает ровно `True` только при полном совпадении; при неизвестных,
   отсутствующих или несовпадающих данных возвращает `False` либо завершает проверку
   исключением. Runtime fail-closed блокирует adapter.
5. Host не принимает principal identity из недоверенных полей approval как доказательство
   того, кто сейчас аутентифицирован.

Текущие unit tests с verifier lambdas подтверждают только fail-closed поведение callback
и блокировку adapter при отказе. Они **не** доказывают реальную аутентификацию и не
закрывают host identity boundary. В существующей approval schema нет самостоятельного
доверенного principal provider; добавление поля `user_id`, dataclass или fake provider
в библиотеку само по себе создало бы ложное ощущение безопасности.

**Изменение production-кода не требуется и не выполнялось:** подтверждённого дефекта
в библиотечном call path не найдено; расширять API без конкретной host integration
необоснованно. Статус остаётся `BLOCKED`, а не `PASSED`.

## Следующий шаг
Проверять в отдельной host integration, когда она появится. Не создавать unit test в AI-Toolbox, который притворяется доказательством внешней аутентификации.
