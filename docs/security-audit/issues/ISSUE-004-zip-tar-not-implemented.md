# ISSUE-004 — ZIP/TAR extraction не реализован

**Тип:** непокрытая область / функциональная граница  
**Статус:** BLOCKED (нет реализации для тестирования)  
**Компонент:** импорт и распаковка архивов ZIP/TAR

## Суть
В репозитории обнаружен directory-tree runtime package, но не ZIP/TAR parser или extraction entry point. Поэтому ZIP Slip, archive symlink/hardlink escape и decompression-bomb поведение нельзя проверить на существующем extractor.

## Текущие защитные механизмы
Для реализованного directory-tree package историческая проверка фиксирует normalized relative paths, descriptor-relative no-follow reads/writes, отказ от symlink и non-regular files, manifest path validation, а также ограничения числа файлов и суммарного размера. Не дублировать эти уже покрытые проверки.

## Доказательства
Историческая оценка 2026-12-10 в open findings исходной матрицы; тематический документ work-003. ZIP/TAR extraction implementation не найден.

## Требования до выпуска будущего extractor
Private staging; descriptor-rooted extraction; reject links/special files; normalize member paths; handle collisions; enforce compressed/uncompressed size, member-count and nesting limits.

## Следующий шаг
Открыть задачу повторно только при добавлении ZIP/TAR import/extraction кода.
