# ISSUE-008 — CI supply-chain reproducibility observations

**Тип:** hardening observation; уязвимость не подтверждена  
**Статус:** OBSERVATION  
**Компонент:** GitHub Actions smoke workflows, apt packages, container image references

## Наблюдение
Часть smoke workflows устанавливает инструменты по pinned direct versions, но не использует committed lockfiles или полностью hash-locked transitive dependencies. Версии apt packages и Podman test image tag `alpine:3.22` mutable.

## Влияние и границы
Это снижает воспроизводимость и детерминированность supply chain. Эксплойт, компрометация зависимости или нарушение целостности не воспроизводились. Не объявлять это уязвимостью и не менять production конфигурацию без оценки конкретного workflow.

## Доказательства
Статическая оценка 2026-12-10, сохранена в open findings исходной матрицы и work-007. Статический просмотр, не динамический тест.

## Возможное улучшение
Поэтапно добавить lock/hash verification там, где это оправдано; использовать immutable image digests и контролируемые версии системных пакетов.

## Следующий шаг
При отдельном изменении workflow оценивать соответствующий инструмент/зависимость и риск supply-chain drift; не заводить повторные задачи без конкретного scope.
