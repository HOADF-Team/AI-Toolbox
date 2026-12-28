# ISSUE-023 — Artifact resolver allowlist configuration aliasing

**Тип:** подтверждённый configuration-integrity hardening defect; удалённая эксплуатация не установлена  
**Статус:** FIXED — ожидает узкий тест, обязательный PR CI и post-merge CI  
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
- Узкий тест / PR CI / merge / post-merge CI: pending.

## Следующий шаг

Запустить `python -m unittest TESTS.test_artifact_resolver -v`, затем обязательные PR workflows. Не переводить в PASSED до успешного CI на PR head и post-merge exact main SHA.
