# Runtime, handoff-контракты и подтверждение действий

**Статус:** HISTORICAL; исходные статусы сценариев сохранены.
**Базовый SHA миграции:** `2d645a466a17965fbcc11a756b501e1746173de5`

## Назначение и границы

Перенесённые исторические записи: Типы payload, stage IDs, manifest binding, approval scope, principal binding, replay, expiry и атомарное потребление approvals.

## Этапы и результаты

1. Инвентаризация истории — выполнено: записи извлечены из исходной матрицы.
2. Сопоставление evidence — выполнено на уровне исходных записей: сохранены тесты, ожидаемые и фактические результаты, workflow run IDs, commit SHA, PR и даты.
3. Сохранение статусов — выполнено: статусы не повышались; BLOCKED не превращён в FAILED или PASSED.
4. Актуализация — требуется только при изменении затронутого кода/зависимостей, регрессии или появлении новой проверяемой гипотезы.

## Сводка

- Всего записей: 19
- Статусы: PASSED: 17, BLOCKED: 2


## Исторические записи — указатель ID

Полные строки со всеми полями и evidence хранятся только в [единственном каноническом архиве](../history/coverage-matrix-legacy-2026-12-12.md). Этот файл сохраняет тематическую группировку и дополнительные пояснения, но не копирует таблицу целиком.

**Количество:** 19. **ID:**

`HANDOFF-APPROVAL-ATOMIC-CONSUME-001`, `HANDOFF-APPROVAL-REPLAY-001`, `HANDOFF-APPROVAL-RUN-CONTEXT-001`, `HANDOFF-APPROVAL-SCOPE-MUTATION-001`, `HANDOFF-APPROVAL-STRICT-FAIL-CLOSED-001`, `HANDOFF-APPROVAL-INTEGRITY-RUN-CONTEXT-001`, `HANDOFF-APPROVAL-EXPIRY-TOCTOU-001`, `HANDOFF-APPROVAL-LEDGER-PATH-RACE-001`, `HANDOFF-APPROVAL-STORE-UNAVAILABLE-001`, `HANDOFF-PLAN-ROOT-INPUT-BINDING-001`, `HANDOFF-PLAN-SKILL-MANIFEST-BINDING-001`, `HANDOFF-ADAPTER-ENVELOPE-MUTATION-001`, `HANDOFF-APPROVAL-PRINCIPAL-BINDING-001`, `HANDOFF-STAGE-STATUS-UNHASHABLE-TYPE-001`, `HANDOFF-CONTRACT-DUPLICATE-STAGE-ID-001`, `HANDOFF-PAYLOAD-STAGE-ID-PATH-TRAVERSAL-001`, `INTER-SKILL-HANDOFF-STAGE-PATH-TRAVERSAL-001`, `PROVIDER-NEUTRAL-RUNTIME-DECISION-TYPE-001`, `SKILL-SELECTION-MALFORMED-CONTRACT-001`


## Дополнительная историческая оценка

### Handoff stage-artifact path audit — 2026-12-11

CLI `scripts/validate_handoff_payloads.py` ранее строил artifact paths непосредственно из JSON-поля `stage['id']`. Это позволяло разделителям пути и сегментам `..` выходить за пределы `--artifacts-dir` при чтении артефактов. PR #440 добавил ограниченную грамматику portable slug и регрессионные тесты, подтверждающие отказ до вызова file loader. В исторической записи `HANDOFF-PAYLOAD-STAGE-ID-PATH-TRAVERSAL-001` результат обозначен PASSED. PR CI и четыре post-merge workflow были указаны как успешные. Это дефект ограничения CLI-пути, а не доказательство удалённого выполнения кода.

