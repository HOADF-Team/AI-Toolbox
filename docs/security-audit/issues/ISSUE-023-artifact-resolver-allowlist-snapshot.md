# ISSUE-023 — Artifact resolver allowlist configuration aliasing

**Тип:** подтверждённый configuration-integrity hardening defect; удалённая эксплуатация не установлена  
**Статус:** PASSED — исправление и PR/post-merge CI подтверждены  
**Компонент:** `scripts/artifact_resolver.py`, `InMemoryArtifactResolver`

## Наблюдение и первопричина

Конструктор сохранял `allowed_ref_prefixes` и `allowed_media_types` напрямую, не создавая собственные immutable snapshots. Хотя аннотации типов объявляли tuple/frozenset, runtime принимал mutable list/set и удерживал ссылки на них. Изменение исходных контейнеров после создания resolver меняло его эффективную allowlist.

Это не доказывает удалённую уязвимость: изменение конфигурации требует доступа к объекту конфигурации в host process. Однако это нарушает ожидаемую изоляцию политики уже созданного resolver и может непреднамеренно расширить разрешённые ссылки или media types.

## Исправление

- Конструктор копирует reference prefixes в tuple.
- Media-type allowlist копируется в frozenset.
- Строки/bytes отклоняются как контейнеры allowlist, чтобы одиночная строка не интерпретировалась как последовательность отдельных префиксов/типов.
- Некорректные контейнеры media types и нестроковые значения отклоняются fail-closed.
- Остальные ограничения resolver и byte-level verification не менялись.

## Регрессионное покрытие

Добавлены тесты:
- изменение исходного списка префиксов не расширяет allowlist существующего resolver;
- изменение исходного set media types не расширяет allowlist существующего resolver;
- одиночная строка не принимается вместо контейнера префиксов или media types.

Существующие тесты byte identity, immutable storage version, exact bytes, size limit и media-type policy сохранены.

## Границы проверки

`InMemoryArtifactResolver` предназначен для тестов и локальной валидации. Производственный host resolver, live handoff и archive integration в репозитории пока не подключены. Эта задача не подтверждает безопасность внешнего storage backend и не меняет host trust boundary.

## Evidence

- Базовый `main`: `d2a413e48955ad82c3fbdf9d9cf8c36eed644e4d`.
- Исходные файлы: `scripts/artifact_resolver.py` и `TESTS/test_artifact_resolver.py`.
- PR #568: https://github.com/HOADF-Team/AI-Toolbox/pull/568; squash merge.
- Merge commit / exact `main` SHA: `bb9f8e9793e04fb662a4e71783bae38fc15f60d8`.
- PR CI: 6/6 workflows success; full unit suite `Ran 825 tests`, `OK (skipped=3)`; all four new resolver regression tests explicitly passed in the full suite.
- Post-merge CI on exact `main` SHA: 6/6 workflows completed successfully (run IDs `52366181872`, `52366181942`, `52366181797`, `52366181859`, `52366181804`, `52366181964`). Conditional SBOM publication check on PR was skipped as designed, not failed.

## Итог и границы

ISSUE-023 — PASSED: PR #568 объединён, обязательные PR checks и post-merge CI на точном SHA `main` успешны. Отдельный запуск только `TESTS.test_artifact_resolver` не выполнялся; целевые регрессионные тесты подтверждены в полном unit suite. `InMemoryArtifactResolver` остаётся тестовым/локальным resolver: безопасность production host storage и live handoff integration этой задачей не подтверждаются.


## Documentation synchronization after PR #569

- Documentation PR #569: https://github.com/HOADF-Team/AI-Toolbox/pull/569; squash-merged.
- Exact merge commit / current `main` SHA: `98440ff3ae4c4c4a5908ed687cc2c51e4446e28e` (parent `bb9f8e9793e04fb662a4e71783bae38fc15f60d8`, which contains the ISSUE-023 implementation from PR #568).
- PR #569 checks: 5/5 workflows completed successfully before merge.
- Post-merge CI on exact `main` SHA: 5/5 workflows completed successfully — SBOM/build provenance (`52370953020`), Personal-AI-Library compatibility (`52370953055`), Security tools smoke tests (`52370953108`), Python quality (`52370953026`), Trading engines smoke tests (`52370953062`).
- PR #569 changed documentation only; no runtime code or tests changed. This records the documentation merge verification and does not expand ISSUE-023's technical scope.
