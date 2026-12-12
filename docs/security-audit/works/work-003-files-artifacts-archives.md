# Файлы, целостность, артефакты и архивы

**Статус:** HISTORICAL; исходные статусы сценариев сохранены.
**Базовый SHA миграции:** `2d645a466a17965fbcc11a756b501e1746173de5`

## Назначение и границы

Перенесённые исторические записи: TOCTOU, symlink, descriptor-relative I/O, content binding, provenance и архивные операции.

## Этапы и результаты

1. Инвентаризация истории — выполнено: записи извлечены из исходной матрицы.
2. Сопоставление evidence — выполнено на уровне исходных записей: сохранены тесты, ожидаемые и фактические результаты, workflow run IDs, commit SHA, PR и даты.
3. Сохранение статусов — выполнено: статусы не повышались; BLOCKED не превращён в FAILED или PASSED.
4. Актуализация — требуется только при изменении затронутого кода/зависимостей, регрессии или появлении новой проверяемой гипотезы.

## Сводка

- Всего записей: 15
- Статусы: PASSED: 14, BLOCKED: 1


## Исторические записи — указатель ID

Полные строки со всеми полями и evidence хранятся только в [единственном каноническом архиве](../history/coverage-matrix-legacy-2026-12-12.md). Этот файл сохраняет тематическую группировку и дополнительные пояснения, но не копирует таблицу целиком.

**Количество:** 15. **ID:**

`FILE-ARCHIVE-SOCKET-001`, `FILE-READ-FIFO-001`, `ARCHIVE-EXECUTION-CONTEXT-TTL-CHARACTERIZATION-001`, `ARCHIVE-METADATA-SNAPSHOT-TOCTOU-001`, `ARCHIVE-REGISTRY-CURRENT-SNAPSHOT-001`, `ARTIFACT-BINDING-NONSTRING-KEYS-001`, `ARTIFACT-INTEGRITY-CANONICAL-JSON-DEPTH-001`, `ARTIFACT-INTEGRITY-STATEMENT-VERSION-TYPE-001`, `ARTIFACT-RESOLVER-SUBCLASS-BINDING-001`, `PROVENANCE-ENUM-TYPE-FAIL-CLOSED-001`, `SAFE-FILE-WRITER-RELATIVE-PARENT-SYMLINK-001`, `ARCHIVE-EXPORT-SOURCE-SNAPSHOT-TOCTOU-001`, `ARCHIVE-EXTRACTION-FORMATS-NOT-IMPLEMENTED-001`, `ARCHIVE-RUN-STATUS-UNHASHABLE-TYPE-001`, `ARTIFACT-SIGNING-DUPLICATE-EVIDENCE-REFS-001`


## Дополнительная историческая оценка

### ZIP/TAR extraction boundary — 2026-12-10

В репозитории проверялась файловая реализация runtime archive: это directory-tree package, а не ZIP/TAR container. Текущие directory-archive механизмы включают нормализацию относительных путей, descriptor-relative no-follow чтение/запись, отказ для symlink и специальных файлов, проверку manifest paths и лимиты файлов/размера. ZIP/TAR parser или extraction entry point не обнаружен. Поэтому ZIP Slip, symlink/hardlink escape и decompression bomb нельзя протестировать против отсутствующего extractor. Это BLOCKED / not implemented, а не уязвимость и не PASSED. При появлении ZIP/TAR import обязательны private staging, descriptor-rooted extraction, отказ для ссылок/специальных файлов и лимиты compressed/uncompressed size, member count и nesting depth.

