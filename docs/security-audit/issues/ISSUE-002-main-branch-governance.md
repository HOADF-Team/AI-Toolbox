# ISSUE-002 — Отсутствие защиты main branch

**Тип:** подтверждённая конфигурационная слабость GitHub  
**Статус:** BLOCKED (finding подтверждён; исправление требует настройки GitHub)  
**Компонент:** GitHub repository settings — `main` branch protection / rulesets

## Суть
На зафиксированном baseline GitHub branch metadata показала `protected: false`, `protection.enabled: false`, пустой список required status checks; rulesets endpoint вернул пустой список. Значит, GitHub не обеспечивал enforcement обязательного PR и успешных CI перед обновлением main.

## Влияние и границы
Это ослабляет защиту от случайного или неконтролируемого изменения default branch. Само по себе не доказывает наличие несанкционированного write access и не является уязвимостью Python-кода.

## Доказательства
- Baseline audit: 2026-12-11, зафиксирован в прежнем открытом findings-разделе и work-007.
- Исходная проверка: branch metadata и rulesets endpoint.
- Изменение настроек через текущую GitHub-интеграцию недоступно (read-only).
- Репозиторий: https://github.com/HOADF-Team/AI-Toolbox

## Исправление
Включить PR-only updates, обязательные успешные CI checks, approval requirement по возможности; ограничить bypass actors и force pushes.

## Проверка после исправления
Повторно запросить effective branch-protection/ruleset configuration и убедиться, что правила реально применяются к `main`. До этой проверки статус не менять на PASSED.


## Повторная проверка — 2026-12-12

- Проверенный актуальный main SHA: `7316a97b23db0cacce5457429697a9424b326ff0` (merge PR #463).
- GitHub branch metadata для `main` снова вернула `protected: false`, `protection.enabled: false`, `required_status_checks.enforcement_level: off` и пустой список checks.
- Repository rulesets endpoint вернул пустой список: `[]`.
- Прямой запрос branch-protection details вернул HTTP 403 `Resource not accessible by integration`; effective ruleset/branch-protection details через этот endpoint недоступны текущей интеграции.
- Вывод: finding остаётся подтверждённым по доступным branch metadata и rulesets. Настройки не изменены; статус остаётся `BLOCKED`. Это не дефект Python-кода.
- Post-merge CI для SHA `7316a97b23db0cacce5457429697a9424b326ff0`: Python quality, Security tools smoke tests, Validate Personal-AI-Library compatibility и SBOM/build provenance — все четыре workflow завершились `success`.
- Следующее действие: владелец репозитория включает защиту `main`; после этого повторить проверку эффективной конфигурации.

## Post-merge проверка PR #464 — 2026-12-12

- PR #464 (`docs(audit): refresh main branch governance evidence`) объединён.
- Merge commit и подтверждённый новый `main` SHA: `512fbc15145b2e1fe7ad0fc43aa04619de517d7c`.
- Проверены GitHub check runs именно для этого SHA: все 4 завершились с `conclusion: success`:
  - `Ruff and mypy` — run `48953651359`.
  - `Validate external Skills mapping` — run `48953651360`.
  - `Generate, attest and verify source SBOM` — run `48953651306`.
  - `Install and exercise security tools in an isolated runner` — run `48953651338`.
- Workflow-run API для push на merge SHA также вернул 4 завершённых workflow с `success`.
- Это подтверждает успешность CI после merge документационного PR; finding о branch protection этим не исправлен.
- Статус ISSUE-002 остаётся `BLOCKED`: branch metadata на новом main по-прежнему показывает `protected: false` и required checks enforcement `off`; изменение GitHub settings требует владельца репозитория.
