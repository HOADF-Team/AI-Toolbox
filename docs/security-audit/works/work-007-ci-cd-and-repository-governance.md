# Work 007 — CI/CD и управление репозиторием

**Статус:** BLOCKED — часть конфигурации нельзя изменить через текущую интеграцию.  
**Базовый SHA миграции:** `2d645a466a17965fbcc11a756b501e1746173de5`  
**Дата фиксации:** 2026-12-12

## Назначение

Сохранить отдельные результаты статического анализа GitHub Actions, границ ответственности между AI-Toolbox и внешним Skills-репозиторием, а также branch governance. Эти результаты не являются тестами runtime-кода.

## Этапы и результаты

1. **Workflow inventory** — выполнено: на baseline проверено 19 workflow-файлов под `.github/workflows/`.
2. **Static security review** — выполнено: workflow-level permissions read-only `contents: read`; внешние `uses:` были pinned к полным commit SHA; checkout отключал persist credentials; не обнаружены `pull_request_target`, `workflow_run`, shell interpolation недоверенных `github.event.*`, ссылки на secrets или self-hosted runners в просмотренных workflow.
3. **Elevated permissions review** — выполнено: `id-token: write` и `attestations: write` ограничены main-branch SBOM/provenance workflow; `contents: write` не обнаружен.
4. **Supply-chain hardening observations** — зафиксировано без объявления уязвимости: часть smoke workflows использует pinned direct versions без committed lockfiles/hash-locked transitive dependencies; apt package versions и Podman image tag mutable. Эксплойт или integrity failure не воспроизведён.
5. **External repository boundary** — зафиксирован проектный дизайн: SBOM/provenance должен описывать exact AI-Toolbox checkout; проверка Personal-AI-Library должна быть отдельной compatibility workflow и не должна делать внешний репозиторий runtime dependency. Execution/post-merge behavior в исходной записи не был подтверждён.
6. **Branch governance** — подтверждённая конфигурационная слабость на baseline: GitHub branch metadata показала `protected: false`, `protection.enabled: false`, пустой required status-check list; rulesets endpoint вернул пустой список. Это не доказывает наличие несанкционированного write access. Изменить защиту через текущую интеграцию нельзя (read-only permission); поэтому remediation BLOCKED.
7. **Post-change validation** — не выполнено в рамках миграции; требуется проверить актуальные rulesets/branch protection после того, как владелец применит настройки.

## Рекомендации и условия разблокировки

- Включить PR-only updates и обязательные успешные CI checks.
- Добавить approval requirement, где это практично.
- Ограничить bypass actors и force pushes.
- Проверить effective ruleset/branch-protection response после изменения.
- Отдельно проверить, что SBOM workflow и Skills compatibility workflow изолированы по назначению и не смешивают provenance AI-Toolbox с внешним репозиторием.

## Ограничения

Статический просмотр workflow — не динамический тест и не доказательство безопасности всей CI/CD цепочки. Supply-chain observations — hardening notes, не подтверждённые уязвимости.