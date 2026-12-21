# ISSUE-002 — Отсутствие защиты main branch

**Тип:** подтверждённая конфигурационная слабость GitHub  
**Статус:** PASSED (repository ruleset активен; enforcement наблюдался на реальном PR)  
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

- Проверенный main SHA: `7316a97b23db0cacce5457429697a9424b326ff0` (merge PR #463).
- GitHub branch metadata для `main` вернула `protected: false`, `protection.enabled: false`, `required_status_checks.enforcement_level: off` и пустой список checks.
- Repository rulesets endpoint вернул пустой список: `[]`.
- Прямой запрос branch-protection details вернул HTTP 403 `Resource not accessible by integration`; effective details через этот endpoint недоступны текущей интеграции.
- Вывод: finding остаётся подтверждённым по доступным branch metadata и rulesets. Настройки не изменены; статус остаётся `BLOCKED`. Это не дефект Python-кода.
- Post-merge CI для SHA `7316a97b23db0cacce5457429697a9424b326ff0`: все четыре workflow завершились `success`.
- Следующее действие: владелец репозитория включает защиту `main`; после этого повторить проверку эффективной конфигурации.

## Post-merge проверка PR #464 — 2026-12-12

- PR #464 (`docs(audit): refresh main branch governance evidence`) объединён.
- Merge commit и подтверждённый новый `main` SHA: `512fbc15145b2e1fe7ad0fc43aa04619de517d7c`.
- Все 4 CI checks на этом SHA завершились с `conclusion: success`:
  - `Ruff and mypy` — run `48953651359`.
  - `Validate external Skills mapping` — run `48953651360`.
  - `Generate, attest and verify source SBOM` — run `48953651306`.
  - `Install and exercise security tools in an isolated runner` — run `48953651338`.
- Finding о branch protection этим не исправлен; статус остаётся `BLOCKED`.

## Повторная проверка — актуальный main 2026-12-12

- Проверенный актуальный `main` SHA: `80a70c235aa00678392438819652087a4ee06f06` (последний merge — PR #469).
- GitHub branch metadata снова показывает `protected: false`, `protection.enabled: false`, `required_status_checks.enforcement_level: off`, список required checks пуст.
- Repository rulesets endpoint вернул `[]`.
- Запрос branch-protection details снова вернул HTTP 403 `Resource not accessible by integration`; эффективные детали текущей интеграции недоступны.
- Post-merge CI на точном SHA `80a70c235aa00678392438819652087a4ee06f06`: 4/4 workflow завершились `completed/success`:
  - Python quality — run `48971871114`.
  - Security tools smoke tests — run `48971871121`.
  - Personal-AI-Library compatibility — run `48971871126`.
  - SBOM and build provenance attestations — run `48971871162`.
- Finding не исправлен. Статус остаётся `BLOCKED`; требуется действие владельца GitHub-репозитория.

## Post-merge проверка PR #470 — 2026-12-12

- PR #470 (`docs(audit): refresh main branch governance evidence`) объединён.
- Merge commit и подтверждённый актуальный `main` SHA: `ca9ff8a2b5cb1c9add95c5e33173dd01c348d7f1`.
- PR CI завершился 2/2 success: Ruff and mypy; Security tools smoke tests.
- Post-merge CI проверен по check-runs и workflow-runs API именно для merge SHA: **4/4 completed/success**:
  - Python quality — run `48975618281`.
  - Security tools smoke tests — run `48975618273`.
  - Personal-AI-Library compatibility — run `48975618239`.
  - SBOM and build provenance attestations — run `48975618332`.
- GitHub commits API подтвердил, что `main` указывает на этот SHA. PR #470 закрыт и объединён; на момент проверки открытых PR нет.
- Это документационное обновление и успешный CI; finding о branch protection не исправлен. Статус ISSUE-002 остаётся `BLOCKED` до изменения настроек владельцем репозитория.

## Post-merge проверка PR #471 — 2026-12-12

- PR #471 (`docs(audit): record PR 470 post-merge CI evidence`) объединён.
- Merge commit и подтверждённый актуальный `main` SHA: `4d18b02ac602a9fc2892c9b699cd47749906ca42`.
- PR CI завершился 2/2 success: Python quality; Security tools smoke tests.
- Post-merge CI проверен по check-runs API именно для merge SHA: **4/4 completed/success**:
  - Install and exercise security tools in an isolated runner — run `48979523582`.
  - Generate, attest and verify source SBOM — run `48979523544`.
  - Ruff and mypy — run `48979523558`.
  - Validate external Skills mapping — run `48979523552`.
- GitHub refs API подтвердил, что `main` указывает на этот SHA. PR #471 закрыт и объединён; открытых PR нет.
- Это документационное обновление и успешный CI; finding о branch protection не исправлен. Статус ISSUE-002 остаётся `BLOCKED` до изменения настроек владельцем репозитория.


## Повторная проверка после PR #472 — 2026-12-12

- Актуальный `main` SHA: `a925f7037091b4bd1a3a11af338cb136a69f12a7` (merge PR #472, документационная фиксация post-merge evidence PR #471).
- Branch metadata для `main` возвращает `protected: false`, `protection.enabled: false`, `required_status_checks.enforcement_level: off`; список required checks пуст.
- Repository rulesets endpoint возвращает `[]`.
- Запрос branch-protection details возвращает HTTP 403 `Resource not accessible by integration`; эффективные детали недоступны текущей интеграции.
- CI на точном `main` SHA `a925f7037091b4bd1a3a11af338cb136a69f12a7`: 4/4 completed/success — Security tools smoke tests run `48986484508`, SBOM/provenance run `48986484494`, Python quality run `48986484481`, Personal-AI-Library compatibility run `48986484548`.
- Вывод: finding подтверждён доступными branch metadata и rulesets; настройка не изменилась. Статус остаётся `BLOCKED`; требуется действие владельца репозитория. Эта проверка не доказывает наличие несанкционированного write access и не относится к дефектам Python-кода.


## Повторная проверка — актуальный main 2026-12-16

- Проверенный актуальный `main` SHA: `109375268a1a03233c73cb26afe6cf017f9e78c1`.
- GitHub branch metadata возвращает `protected: false`.
- Repository rulesets endpoint возвращает пустой список: `[]`.
- Запрос `branches/main/protection` возвращает HTTP 403 `Resource not accessible by integration`; effective branch-protection details недоступны текущей интеграции.
- Все четыре workflow на точном SHA завершились `completed/success`: Python quality run `49735465726`, Personal-AI-Library compatibility run `49735465691`, SBOM/provenance run `49735465635`, Security tools smoke tests run `49735465631`.
- Вывод: finding остаётся подтверждённым по доступным branch metadata и rulesets. Защита не включена; статус остаётся `BLOCKED`. Успешный CI не заменяет branch protection. Требуется действие владельца репозитория и повторная проверка после настройки.


## Post-merge проверка PR #510 — актуальный main 2026-12-16

- PR #510 объединён; merge commit и актуальный `main` SHA: `d7b767a3db9594a0a3405466965654f642df204e`.
- Branch metadata по-прежнему возвращает `protected: false`; repository rulesets endpoint возвращает `[]`.
- Запрос effective branch-protection details возвращает HTTP 403 `Resource not accessible by integration`; подробные effective settings недоступны текущей интеграции.
- Все 7 post-merge check-runs на точном SHA завершились `completed/success`: Python quality `49739317069`, CCXT smoke `49739317072`, Validate catalog `49739317110`, Security tools `49739317138`, Bandit smoke `49739317159`, Personal-AI-Library compatibility `49739317178`, SBOM/provenance `49739317233`.
- Вывод: finding не исправлен; статус остаётся `BLOCKED`. Успешные тесты не заменяют branch protection. Требуется действие владельца репозитория.


## Повторная проверка после PR #516 — 2026-12-16

- Актуальный `main` SHA: `2f6ef760c5ce7a421087f53e7673dfba36a49775` (PR #516, восстановление переносов строк в реестре).
- GitHub branch metadata для `main` возвращает `protected: false`.
- Repository rulesets endpoint возвращает пустой список: `[]`.
- Запрос `branches/main/protection` возвращает HTTP 403 `Resource not accessible by integration`; эффективные настройки защиты через этот endpoint недоступны текущей интеграции.
- Все 4 post-merge workflow на точном SHA завершились `completed/success`: Python quality `49863303180`, SBOM/provenance `49863303230`, Personal-AI-Library compatibility `49863303241`, Security tools `49863303302`.
- Вывод: finding остаётся подтверждённым; статус `BLOCKED`. CI успешен, но обязательные PR/CI правила не применяются без branch protection/ruleset. Изменения настроек не выполнялись; требуется действие владельца репозитория.


## Итоговая проверка — 2026-12-21

- Актуальный baseline `main`: `5adef222a47c677c2a2fadd611469eccd453d268`. Открыт PR #532 Dependabot (`ruff` 0.17.7 → 0.17.8); этот PR использован только для наблюдения enforcement, не изменялся и не объединялся.
- Repository ruleset `30113908` (`Protect main`) подтверждён через GitHub API: `enforcement=active`; target — `refs/heads/main`; правила запрещают deletion и non-fast-forward, требуют PR и четыре обязательных CI contexts: `Ruff and mypy`, `Install and exercise security tools in an isolated runner`, `Validate external Skills mapping`, `Generate, attest and verify source SBOM`. `strict_required_status_checks_policy=true`; bypass actors пусты, `current_user_can_bypass=never`.
- На PR #532 head `02a6f1d40cd216c9f27a04cc44c3d3748088b5b3` GitHub API вернул `mergeable_state=blocked`. На head присутствовали успешные check-runs `Ruff and mypy`, `Windows bounded-process runtime`, `Install and exercise security tools in an isolated runner`; два обязательных context (`Validate external Skills mapping`, `Generate, attest and verify source SBOM`) отсутствовали. PR оставался заблокированным. Это практическое подтверждение применения required-check policy; PR не объединяли.
- Branch metadata показывает `protected=false`, но это поле отражает classic branch protection. Оно не отменяет отдельный repository ruleset, который API подтверждает как активный.
- Все пять push workflows на точном main SHA завершились `completed/success`: SBOM/provenance `50507345922`, Personal-AI-Library compatibility `50507345858`, Security tools `50507345964`, Python quality `50507345877`, Trading engines `50507345861`.
- **Вывод:** исходная слабость устранена настройкой активного ruleset; обязательные проверки реально блокируют PR при неполном наборе checks. ISSUE-002 — `PASSED` в пределах проверенной конфигурации и наблюдаемого PR.
