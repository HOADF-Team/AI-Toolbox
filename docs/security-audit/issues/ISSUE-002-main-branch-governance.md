# ISSUE-002 — Отсутствие защиты main branch

**Тип:** подтверждённая конфигурационная слабость GitHub  
**Статус:** PASSED (ruleset enforcement и обязательные проверки подтверждены на PR и после объединения)  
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



## Повторная проверка и исправление CI triggers — 2026-12-21

- Ruleset `30113908` подтверждён как `enforcement=active` для `refs/heads/main`. Он требует PR и четыре CI contexts; bypass actors отсутствуют.
- На PR #532 и первоначальном head PR #533 check-runs показали, что `Validate external Skills mapping` и `Generate, attest and verify source SBOM` не запускаются. Проверка Actions API подтвердила, что на PR head создавались только Python quality, Trading engines smoke tests и Security tools smoke tests.
- Причина подтверждена исходниками:
  - `.github/workflows/skills-compatibility.yml` слушал только `push` в `main`, а job имел дополнительное условие `github.ref == 'refs/heads/main'`.
  - `.github/workflows/sbom-attestation.yml` слушал только `push` в `main`. Он выдаёт `id-token: write` и `attestations: write` для подписания provenance/SBOM, поэтому нельзя просто запускать этот privileged job на PR.
- Исправление в PR #533:
  - Skills mapping workflow запускается также на `pull_request`; ограничение job только на main удалено. Workflow остаётся read-only.
  - SBOM workflow запускает отдельный PR job с тем же required check context, который только генерирует и проверяет CycloneDX SBOM с `contents: read`. Подписывающий job переименован и остаётся только для push в `main` с job-level `id-token: write` и `attestations: write`. PR validation не получает права подписывать attestations.
- Ruleset и фактический blocking подтверждены, но исправление ещё не PASSED: нужно дождаться PR #533 CI и проверить, что все четыре required contexts появляются и успешно завершаются на одном PR head. До этого PR #533 не объединять.
- Базовый main SHA: `5adef222a47c677c2a2fadd611469eccd453d268`. PR #532 не изменялся и не объединялся. Post-merge CI на baseline main: 5/5 success (runs `50507345922`, `50507345858`, `50507345964`, `50507345877`, `50507345861`).
- **Статус ISSUE-002: FIXED, pending CI verification.** Не считать PASSED до успешного прохождения всех четырёх required contexts, merge и post-merge проверки.


## Итоговая проверка — 2026-12-21

- PR #533 успешно объединён; merge commit и подтверждённый актуальный `main`: `efe65ee55f3457f1e9bcd3735bc32342cbe74580`.
- Ruleset `30113908` повторно прочитан после объединения: `enforcement=active`, target `refs/heads/main`, обязательны PR и четыре status contexts; список bypass actors пуст.
- На PR head `28b289a9c23a827a1a1566bd38b6a9e23463a679` все четыре обязательные проверки завершились успешно: Ruff and mypy; Install and exercise security tools in an isolated runner; Validate external Skills mapping; Generate, attest and verify source SBOM.
- Подписание SBOM/provenance на PR намеренно пропущено. Вместо него на PR выполняется отдельная read-only unsigned SBOM validation с `contents: read`; привилегированная подпись остаётся только в push-to-main job.
- Post-merge CI на точном SHA `efe65ee55f3457f1e9bcd3735bc32342cbe74580`: **5/5 completed/success** — Python quality (`50793404790`), Security tools smoke tests (`50793404772`), Trading engines smoke tests (`50793404683`), SBOM and build provenance attestations (`50793404695`), Personal-AI-Library compatibility (`50793404646`).
- GitHub подтверждает, что `main` указывает на merge SHA; PR #533 закрыт как merged.
- **Вывод: ISSUE-002 PASSED.** Подтверждено применение PR-only updates и успешных обязательных проверок. Ограничение: проверка не доказывает безопасность всех остальных настроек репозитория.
- Следующая доступная задача: ISSUE-008 — повторно оценить зависимость Mockoon/Faker после появления совместимого upstream release; до этого не выполнять бесполезные повторные проверки.
