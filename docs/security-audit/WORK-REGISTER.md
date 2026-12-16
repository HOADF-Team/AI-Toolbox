# Реестр проблем и задач аудита AI-Toolbox

**Репозиторий:** `HOADF-Team/AI-Toolbox`  
**Дата пересборки:** 2026-12-16  
**Migration baseline SHA (не текущий main):** `2d645a466a17965fbcc11a756b501e1746173de5`

## Как продолжать аудит

1. Сначала читать только этот файл.
2. Выбрать запись со статусом `IN_PROGRESS`, `FOUND`, `BLOCKED` или `NOT_TESTED` по приоритету.
3. Открыть только связанный с ней документ из `issues/`.
4. Перед началом работы обновить main SHA, открытые PR, последний merge и CI.
5. Сверить сценарий с историей и существующими тестами. Полные дубли не создавать.
6. В карточке фиксировать первопричину, влияние, доказательства, исправление, тесты, PR/SHA и следующий шаг.
7. `FIXED` означает, что код/настройка изменены, но проверки ещё не доказали корректность. `PASSED` — только после фактического успешного теста/CI.
8. Не перечитывать завершённые карточки без изменения кода, регрессии или необходимости проверить доказательства.

## Реестр проблем и работ

| ID | Проблема / задача | Компонент | Тип | Карточка | Статус | Evidence / PR | Следующий шаг |
|---|---|---|---|---|---|---|---|
| ISSUE-001 | Handoff stage ID позволял path traversal при чтении артефактов | `validate_handoff_payloads.py` | Подтверждённый дефект, исправлен | [Карточка](issues/ISSUE-001-handoff-stage-path-traversal.md) | PASSED | PR #440, merge `e327300f...` | Повторять только при изменении path handling |
| ISSUE-002 | Для main не настроены branch protection / rulesets / required checks | GitHub repository settings | Конфигурационная слабость | [Карточка](issues/ISSUE-002-main-branch-governance.md) | BLOCKED | Повторная проверка на main `2d9043966555e8e0a5f6a990bcfe4ff18ad6deba`: `protected=false`, rulesets `[]`; branch-protection details API 403 | Владелец включает PR-only updates и required CI; затем verify effective configuration |
| ISSUE-003 | SSRF enforcement для будущего host network adapter не подтверждён | Внешний host/runtime | Непроверенная граница интеграции | [Карточка](issues/ISSUE-003-network-url-ssrf-boundary.md) | BLOCKED | PR #437, assessment only | Вернуться при появлении реального network adapter |
| ISSUE-004 | ZIP/TAR extraction отсутствует, поэтому archive extraction threats не тестируются | ZIP/TAR import | Нереализованная область | [Карточка](issues/ISSUE-004-zip-tar-not-implemented.md) | BLOCKED | Историческая оценка 2026-12-10 | Вернуться при добавлении extractor |
| ISSUE-005 | Связь approval с authenticated principal делегирована host | Approval / host auth | Граница ответственности | [Карточка](issues/ISSUE-005-approval-principal-binding.md) | BLOCKED | Assessment `5ccbe250` | Проверять на реальной host integration |
| ISSUE-006 | SQLite ledger path можно перенаправить symlink после init при доступе к parent directory | Approval consumption store | Условный риск / threat-model decision | [Карточка](issues/ISSUE-006-approval-ledger-symlink-race.md) | BLOCKED | Local reproduction, assessment `b58f99e0...` | Сначала определить поддерживаемую модель угроз |
| ISSUE-007 | Проверка bounded inventory command probe | `inventory.probe` | Дополнительное тестовое покрытие, уязвимость не заявлена | [Карточка](issues/ISSUE-007-inventory-command-probe-coverage.md) | PASSED | PR #461 merge `e4fce98244c3442fdba28e05a1f16b75338b86a7`; PR CI и 4 post-merge workflows — success | Не повторять без изменения кода или регрессии |
| ISSUE-008 | Smoke workflows имеют неполную фиксацию транзитивных зависимостей и mutable image/package references | GitHub Actions | Hardening observation | [Карточка](issues/ISSUE-008-ci-supply-chain-reproducibility.md) | OBSERVATION | PR #466–#501, #504–#505; SBOM exact binding passed; upstream recheck 2026-12-16: Mockoon v9.11.0 still pins Faker 9.9.0, advisory fixed in >=10.5.0 | Ждать совместимого Mockoon/Faker release; затем npm audit + local OpenAPI HTTP smoke |
| ISSUE-009 | OCSP verifier path не обнаружен; OCSP не подтверждён как поддерживаемый | PKI verifier | Непроверенная функциональная область | [Карточка](issues/ISSUE-009-ocsp-not-implemented.md) | BLOCKED | Повторная проверка 2026-12-14 на main `a73d220...`: OCSP/OCSPRequest/OCSPResponse отсутствуют в `scripts/trust_registry.py`, `scripts/trust_registry_history.py` и связанных тестах; CRL path присутствует в TSA history verifier | Вернуться только при продуктовом требовании или появлении OCSP verifier |
| ISSUE-010 | Hard-link aliases inside directory-based artifact archives are not distinguished from standalone regular files | `safe_archive_io.py`, `runtime_run_archive.py` | Hardening observation / storage-boundary decision | [Карточка](issues/ISSUE-010-hardlink-archive-boundary.md) | OBSERVATION | Static source review + local filesystem characterization 2026-12-15; no application vulnerability or privilege escalation confirmed | Определить, могут ли source/archive roots быть доступны на запись недоверенным субъектам и требуется ли inode-self-contained archive policy |
| ISSUE-011 | Windows fallback terminates only the direct child; descendants may survive and retain capture pipes | `bounded_process.py` | Platform hardening observation; support boundary not declared | [Карточка](issues/ISSUE-011-windows-process-tree-cleanup.md) | OBSERVATION | Static review at main `45ab66216a47b14bb799e483827a59662568316c`; Python 3.12 `Popen.kill()` semantics; no Windows runtime test | Windows support не объявлена и не подтверждена: README/AGENTS/pyproject не задают OS scope, проверенный Python CI только ubuntu-latest; требуется решение владельца о платформенном контракте |
| ISSUE-012 | Gitleaks проверял только рабочее дерево и не видел удалённые секреты в Git history | `.github/workflows/security-tools.yml`, `.gitleaksignore` | Security-scanner coverage observation; no actual secret confirmed | [Карточка](issues/ISSUE-012-gitleaks-history-scan.md) | PASSED | PR #508, merge `dd886ac7dc644904f687b6628fcd92790a312ff6`; PR CI 2/2; post-merge CI 4/4; Gitleaks 2,582 commits scanned, no unignored leaks; Python 794 tests OK | Не повторять без изменений scanner config или Git history |

## Что уже подтверждено и не нужно проверять повторно

- Историческая матрица содержит **102 сценария**: 98 `PASSED`, 4 `BLOCKED`. Все 102 полные строки сохранены в единственном каноническом архиве; тематические документы теперь содержат только индексы ID и уникальные пояснения.
- Исторические тесты по PKI/CRL/TSA, runtime/handoff, файлам и каталогам не удалены и не переписаны как findings.
- В частности, malformed Skill mapping и unhashable workflow catalog fields уже имеют исторические регрессионные проверки (например, `SKILL-TOOLS-MAPPING-SCHEMA-001` — PR #430; `WORKFLOW-CATALOG-UNHASHABLE-FIELDS-001` — PR #434). Не заводить повторную задачу «malformed skill_map» без нового входа/условия, которое не покрыто этими тестами.
- Handoff path traversal из PR #440 — отдельный подтверждённый исторический дефект, уже исправленный и проверенный; не считать его открытой проблемой.

- PR #468 (2026-12-12): статически проверены все 19 workflow. Runtime-код не менялся; ISSUE-008 остаётся `OBSERVATION`. PR #468 объединён в `2268f0e07321e56e25a8cbb81a8c350aaabe0d10`; PR #469 записал post-merge CI для этого SHA: 4/4 success (Python quality `48966331280`, Security tools `48966331340`, SBOM `48966331293`, compatibility `48966331304`).
- PR #469 (2026-12-12): документационная фиксация post-merge evidence для PR #468. Объединён в `80a70c235aa00678392438819652087a4ee06f06`; post-merge CI на точном main SHA — 4/4 success: Python quality `48971871114`, Security tools `48971871121`, compatibility `48971871126`, SBOM/provenance `48971871162`.
- Governance recheck (2026-12-12): на main `80a70c235aa00678392438819652087a4ee06f06` branch metadata показывает `protected=false`, rulesets endpoint — `[]`; branch-protection details API недоступен (403). ISSUE-002 остаётся `BLOCKED`.
- PR #470 (2026-12-12): документационная актуализация ISSUE-002 объединена в `ca9ff8a2b5cb1c9add95c5e33173dd01c348d7f1`. PR CI 2/2 success; post-merge CI на точном merge SHA 4/4 completed/success: Python quality `48975618281`, Security tools `48975618273`, Personal-AI-Library compatibility `48975618239`, SBOM/provenance `48975618332`. Актуальный `main` подтверждён на этом SHA; открытых PR нет. ISSUE-002 остаётся `BLOCKED`.

## История и тематические материалы

Старые записи сохранены без потери: полные строки и evidence находятся в единственном каноническом источнике — [архиве матрицы (102 записи)](history/coverage-matrix-legacy-2026-12-12.md). Тематические документы `works/` — короткие указатели ID и уникальные narrative assessments, а не копии строк матрицы.
- [PKI / CRL / TSA — 62 сценария](works/work-001-pki-crl-tsa.md)
- [Runtime / handoff / approvals — 19 сценариев](works/work-002-runtime-handoff-approval.md)
- [Files / artifacts / archives — 15 сценариев](works/work-003-files-artifacts-archives.md)
- [Catalog / inventory / processes — 5 сценариев](works/work-004-catalog-inventory-processes.md)
- [Network / unimplemented boundaries — 1 сценарий](works/work-005-network-and-unimplemented-boundaries.md)
- [CI/CD и governance — историческая оценка](works/work-007-ci-cd-and-repository-governance.md)
- [Методика аудита](audit-plan.md)

`works/` и архив — история выполненных проверок и их evidence. Текущие проблемы и дальнейшие действия ведутся в этом реестре и карточках `issues/`.

## Статусы

- `NOT_TESTED` — область определена, проверка не выполнена.
- `IN_PROGRESS` — работа начата, результат не завершён.
- `FOUND` — дефект/слабость подтверждены, исправление ещё не внесено.
- `FIXED` — изменение внесено, но успешная проверка ещё не подтверждена.
- `PASSED` — проверка/исправление фактически прошло.
- `FAILED` — тест или обязательная проверка завершились ошибкой.
- `BLOCKED` — требуется внешнее решение, реализация или доступ.
- `OBSERVATION` — замечание по укреплению, уязвимость не подтверждена.
- `SUPERSEDED` — заменено более актуальной записью.
- `DUPLICATE` — полностью покрыто другой записью; ссылка на неё обязательна.

Неизвестные ошибки заранее не выдумываются. Новая карточка создаётся только после появления конкретного проверяемого сценария или подтверждённого finding.

- PR #471 (2026-12-12): документационная фиксация post-merge evidence для PR #470. PR #471 объединён в `4d18b02ac602a9fc2892c9b699cd47749906ca42`; PR CI 2/2 success, post-merge CI на точном merge SHA 4/4 completed/success: Security tools smoke tests `48979523582`, SBOM/provenance `48979523544`, Ruff and mypy `48979523558`, external Skills mapping `48979523552`. `main` подтверждён на этом SHA; открытых PR нет. ISSUE-002 остаётся `BLOCKED`.


- PR #472 (2026-12-12): документационная фиксация post-merge evidence для PR #471. Объединён в `a925f7037091b4bd1a3a11af338cb136a69f12a7`; PR CI 2/2 success, post-merge CI на точном merge SHA 4/4 completed/success: Security tools `48986484508`, SBOM/provenance `48986484494`, Python quality `48986484481`, Personal-AI-Library compatibility `48986484548`. Повторная проверка ISSUE-002 на этом main: `protected=false`, enforcement `off`, rulesets `[]`, details API 403. ISSUE-002 остаётся `BLOCKED`.


- PR #474 (2026-12-12): в .github/workflows/crypto-research-smoke.yml закреплён pytest==9.2.0 и добавлен вывод версии. PR head 81c7ab3b47af65bebc6ea2949af595bb8c19d353; PR CI 3/3 success. Squash merge и подтверждённый main: 8f240ca33aa3c1755e0ef6c421c76477977ef0ee. Post-merge CI на точном SHA 5/5 completed/success: Python quality 49003160348, Security tools 49003160341, Crypto research smoke 49003160301, Personal-AI-Library compatibility 49003160277, SBOM/provenance 49003160293. ISSUE-008 остаётся OBSERVATION: это узкое hardening, не подтверждённая уязвимость и не полная фиксация транзитивных зависимостей. Следующая точечная задача: оценить неприкреплённую версию pip в rembg-smoke.yml либо lock-файлы для одного npm workflow.


- PR #475 (2026-12-12): документационная фиксация evidence PR #474. Merge SHA `7cdbfd56cc6985b7c8f7c8c2d2549bcc2185dcb2`; PR CI 2/2 success; post-merge CI 4/4 success. ISSUE-008 остаётся `OBSERVATION`.
- PR #476 (2026-12-12): в `.github/workflows/rembg-smoke.yml` закреплён pip на `26.3.1` и добавлен вывод версии; `rembg[cpu,cli]==2.0.88` оставлен без изменений. PR head `af0b052c43fadb7ea1c2c8f26a50858308d28528`; PR CI 3/3 success (Python quality, Security tools, rembg local inference). Squash merge / подтверждённый `main`: `581ae529e9f88e33acdffda7533a7e549f9b86e0`. Post-merge CI на точном SHA 5/5 `completed/success`: security tools run `49014344364`, rembg inference `49014344407`, SBOM/provenance `49014344326`, Skills mapping `49014344424`, Ruff/mypy `49014344314`. Открытых PR нет. ISSUE-008 остаётся `OBSERVATION`: это hardening воспроизводимости, не подтверждённая уязвимость. Следующий отдельный сценарий — оценить один npm smoke workflow без lock-файла.


- PR audit note (2026-12-13): точечно проверен `.github/workflows/playwright-smoke.yml` на main `e4a445daeb4c641d7fffca10a5b4fe0d0c9ce3d4`. Workflow создаёт временный npm-проект, точно закрепляет прямую зависимость `@playwright/test@1.65.1`, но lockfile остаётся только в runner и пересоздаётся при каждом запуске. Это подтверждённый пробел воспроизводимости, не уязвимость. Без корректно сгенерированного и протестированного committed lockfile изменение на `npm ci` не выполнялось. ISSUE-008 остаётся `OBSERVATION`; следующий шаг — подготовить постоянный smoke-проект с проверенным lockfile.


- PR #479 (2026-12-13): в репозитории создан постоянный изолированный Playwright smoke-проект `.github/smoke-tests/playwright/`; npm lockfile v3 с полным деревом `@playwright/test@1.65.1`, `playwright@1.65.1`, `playwright-core@1.65.1` и integrity hashes сгенерирован npm 10.9.9 на GitHub Actions runner. Workflow переведён на `npm ci --ignore-scripts`, кеш npm привязан к committed lockfile; тест вынесен в отдельный JS-файл. Bootstrap npm audit сообщил 0 vulnerabilities; финальный Playwright CI подтвердил `npm ci`, установку Chromium и browser interaction test: 1 passed. PR head `1e016a65c4cc1aa8ef2c89506b5255eb1f834a3a`; PR CI 3/3 success (Playwright, Python quality, Security tools). Squash merge / подтверждённый main: `605b611b3fbd5933929a7b20a127e51e6779e5f6`. Post-merge CI на точном SHA 4/4 completed/success: SBOM/provenance run `49150090694`, Skills mapping `49150090658`, Python quality `49150090588`, Security tools `49150090539`. Подпись merge-коммита проверена GitHub; открытых PR нет. ISSUE-008 остаётся `OBSERVATION`: это укрепление воспроизводимости, не подтверждённая уязвимость. Следующий узкий сценарий — оценить npm lockfile в `.github/workflows/web-audit-smoke.yml`.


- PR #480 (2026-12-13): документационная фиксация evidence PR #479. Merge SHA `947f733307ebbebc6b63a10ee265fe3225dbff82`; PR CI 2/2 success; post-merge CI на точном SHA 4/4 success: Security tools `49150378856`, Personal-AI-Library compatibility `49150378845`, SBOM/provenance `49150378925`, Python quality `49150378836`.

- PR #481 (2026-12-14): в `.github/smoke-tests/web-audit/` добавлен постоянный npm smoke-проект с committed lockfile v3; `.github/workflows/web-audit-smoke.yml` переведён на `npm ci --ignore-scripts` с кешем по lockfile. PR head `152f9e5e562794c9039515ce7fc8e2ff9956fd4d`; PR CI 3/3 success: Lighthouse/axe-core `49214738667`, Security tools `49214738681`, Python quality `49214738682`. Squash merge / подтверждённый `main`: `0eb151db4b8de3da1b7210f3debb97dbd7aeecab`; GitHub подтвердил valid signature. Post-merge CI на точном SHA 4/4 success: Personal-AI-Library compatibility `49232527180`, SBOM/provenance `49232527169`, Python quality `49232527312`, Security tools `49232527198`. ISSUE-008 остаётся `OBSERVATION`: это hardening воспроизводимости, не подтверждённая уязвимость.


- PR #483 (2026-12-14): документационная фиксация evidence PR #480 и #481 в реестре и ISSUE-008. PR head `5af86ba37a06263779ae1ab0a6ceb4c7c66aa27f`; PR CI 2/2 success (Security tools, Ruff/mypy). Squash merge / подтверждённый `main`: `f8e49accf47cb129db6d1ca9d2f782494015c72a`; post-merge CI на точном SHA 4/4 completed/success: Skills mapping `49236188052`, SBOM/provenance `49236188068`, Security tools `49236188075`, Ruff/mypy `49236188108`.
- ISSUE-008 assessment (2026-12-14): статически оценён только `.github/workflows/podman-smoke.yml` на main `f8e49accf47cb129db6d1ca9d2f782494015c72a` (workflow blob `3c3b9ecd1e16232f3a3a997886d7419ebc09e259`). `apt-get update` затем `apt-get install --yes podman` устанавливает версию из текущего Ubuntu runner apt repository; точная версия в этом проходе не запускалась/не фиксировалась. Решение: не добавлять жёсткий apt version pin. На `ubuntu-latest` доступность старой версии в репозитории меняется вместе с образом runner; pin может сделать workflow хрупким или удерживать пакет без актуальных security updates, при этом не фиксирует сам runner image и apt repository snapshot. Сохранить получение актуального пакета и явную проверку `podman --version` плюс rootless runtime smoke. Alpine test image уже закреплён по multi-platform OCI digest. Это обоснованное решение по воспроизводимости/обновлениям, не finding уязвимости; runtime-проверка apt package version в этом assessment не выполнялась. ISSUE-008 остаётся `OBSERVATION`.


- PR #484 (2026-12-14): документационная фиксация evidence PR #483 и оценка apt pinning в Podman workflow. PR head `cf2d08351f6e2d0c4a9720a0285d648cf290d429`; PR CI 2/2 success. Squash merge / подтверждённый `main`: `641627d698b08cc86d9724cbf52c4fcfcebb21ef`. Post-merge CI на точном SHA 4/4 completed/success: Security tools `49247426974`, SBOM/provenance `49247426957`, Skills mapping `49247426953`, Python quality `49247426829`.
- ISSUE-008 assessment (2026-12-14): статически оценён только `.github/workflows/curl-jq-smoke.yml` на main `641627d698b08cc86d9724cbf52c4fcfcebb21ef` (blob `6d4d34a546f9601b8a4b768e5a8208a523497643`). Workflow устанавливает актуальные curl/jq из Ubuntu apt repository, печатает версии, проверяет inventory и GET/POST/HTTP 404/JSON поведение. Жёсткий apt pin не рекомендован: особенно для curl важно не задерживать security updates; pin при mutable runner image/repository не обеспечивает полной воспроизводимости. Статическая оценка, runtime apt install не повторялся; уязвимость не подтверждена.
- ISSUE-008 assessment (2026-12-14): статически оценён только `.github/workflows/exiftool-smoke.yml` на том же main SHA (blob `9e30f0268d452476c2f590176febf54b5152a4bf`). Устанавливается `libimage-exiftool-perl` из Ubuntu apt repository; версия выводится через `exiftool -ver`; функциональный smoke читает PNG metadata и проверяет round-trip запись/чтение Comment. Жёсткий apt pin не рекомендован: не фиксирует runner/repository snapshot, усложняет доступность обновлённого пакета и может сделать workflow хрупким. Статическая оценка, runtime apt install не повторялся; уязвимость не подтверждена. ISSUE-008 остаётся `OBSERVATION`.

- ISSUE-008 assessment (2026-12-14): статически оценён только `.github/workflows/ffmpeg-smoke.yml` на main `641627d698b08cc86d9724cbf52c4fcfcebb21ef` (blob `831a5db0794a3b26ad860f915c378a3ae3d9ff5c`). Устанавливается FFmpeg из Ubuntu apt repository без version pin; workflow выводит версии ffmpeg/ffprobe и build configuration, генерирует синтетический audio/video MP4, проверяет потоки/параметры через ffprobe и выполняет decode smoke. Жёсткий apt pin не рекомендован: не фиксирует runner image/repository snapshot, а может усложнить security updates; для воспроизводимости нужен контролируемый image, а не pin одного пакета. Статическая оценка, runtime apt install/encode/decode не повторялись; уязвимость не подтверждена. ISSUE-008 остаётся `OBSERVATION`.


- ISSUE-008 assessment (2026-12-14): статически оценён только `.github/workflows/gimp-smoke.yml` на main `4b3d182f9440eec5ca5fe393b5d7cb785d05fbae` (blob `21bd97fcd3f17437b02579582f35c3301c22a216`). Workflow устанавливает GIMP из Ubuntu apt repository без version pin, выводит `gimp --version`, проверяет batch-интерпретатор и выполняет headless Script-Fu smoke на минимальном PNG. Решение: оставить актуальный пакет без pin; один apt pin не фиксирует runner/repository snapshot и может задержать security updates. Статическая оценка, apt install/GIMP runtime в рамках assessment не запускались; подтверждённой уязвимости нет. ISSUE-008 остаётся `OBSERVATION`.


- PR #488 (2026-12-14): в `.github/smoke-tests/redocly/` добавлены `package.json` и npm-generated `package-lock.json` v3 для `@redocly/cli@2.83.0`; `.github/workflows/redocly-openapi-smoke.yml` переведён с `npm install --no-save --no-package-lock` на `npm ci --ignore-scripts`, cache keyed to lockfile, добавлен `npm audit --audit-level=high`. Bootstrap run `49273628625`: lockfile сгенерирован npm, `npm ci` успешно, `npm audit` — 0 vulnerabilities, Redocly `2.83.0`, OpenAPI lint и Arazzo local API smoke успешно. Финальный PR head `14735cadb039422fbed6d525a466f4ad286268a4`; PR CI 3/3 completed/success: Python quality `49273886167`, Redocly smoke `49273886230`, Security tools `49273886130`. PR #488 открыт, merge и post-merge CI ещё не выполнены. PR #487 содержит устаревшее описание до появления lockfile и закрывается как superseded; его assessment сохранён и уточнён здесь. ISSUE-008 остаётся `OBSERVATION`: это улучшение воспроизводимости, подтверждённая уязвимость не установлена.


- PR #488 (2026-12-14): Redocly lockfile implementation объединена в `main` (`e394563f33957367b479a4f987046de0854d55c1`). На точном merge SHA все 5 post-merge workflows завершились `completed/success`: Python quality `49285772385`, SBOM/provenance `49285772343`, Personal-AI-Library compatibility `49285772239`, Security tools smoke `49285772386`, Redocly OpenAPI/API smoke `49285772274`. PR CI на финальном head также 3/3 success. Post-merge evidence подтверждено; ISSUE-008 остаётся `OBSERVATION`, поскольку речь о воспроизводимости CI supply chain, а не о подтверждённой уязвимости.


- ISSUE-008 assessment (2026-12-14): проверен только `.github/workflows/mockoon-smoke.yml` на main `b212ff89f559a87e0939b5c0fcb43acf8cb49522` (workflow blob `d40c6e41999909ce8e12e5f40667aee1f7f0c5f1`). Workflow закрепляет прямую версию `@mockoon/cli@9.10.0`, но использует глобальный npm install без committed lockfile. На runner npm audit для 9.10.0 сообщил 10 findings (7 high, 3 moderate); для официальной 9.11.0 — 6 (3 high, 3 moderate). Functional smoke 9.11.0 (npm ci, OpenAPI import/validate, HTTP response) прошёл в run `49295621326`, но audit high findings остались. Upstream GHSA-qxc2-j82w-r537 затрагивает `@faker-js/faker` до 10.5.0; Mockoon 9.11.0 использует Faker 9.9.0 и wrapper exposes `helpers.fake`. Для текущего CI с доверенным fixture и loopback listener эксплуатация не доказана; не объявлять finding AI-Toolbox. Автоматическое исправление требует downgrade CLI до 1.5.0 (semver-major), поэтому безопасный fix не применялся. Mockoon lockfile/CI migration отложены до upstream security update; ISSUE-008 остаётся `OBSERVATION`. Следующий точечный сценарий — оценить только `.github/workflows/schemathesis-smoke.yml`.


## Post-merge evidence — PR #490 — 2026-12-14

- PR #490: https://github.com/HOADF-Team/AI-Toolbox/pull/490; documentation-only update of WORK-REGISTER and ISSUE-008 Mockoon assessment.
- PR head SHA `0221b566f790faf9433a83187164adeb08ef6960`; PR CI 2/2 completed/success: Security tools `49296104129`, Python quality `49296104018`.
- Squash merge / confirmed main SHA: `ec50e1582fb0c7c0a4bbdacff0a6295da17c1d13`.
- Post-merge CI on exact main SHA 4/4 completed/success: Python quality `49296386456`, Security tools `49296386207`, Personal-AI-Library compatibility `49296386267`, SBOM/provenance `49296386239`.
- This merge records assessment evidence only. Mockoon workflow remains unchanged because upstream transitive high-severity findings remain unresolved; ISSUE-008 stays `OBSERVATION`.


- PR #490 (2026-12-14): документационная фиксация Mockoon assessment объединена в `ec50e1582fb0c7c0a4bbdacff0a6295da17c1d13`; PR CI 2/2 success, post-merge CI 4/4 success.
- PR #491 (2026-12-14): post-merge evidence для PR #490 записан в реестр и карточку; PR CI 2/2 success, squash merge `6dbf43230d2fc677876482fc077f32360f65861e`; post-merge CI 4/4 success (Python quality `49298090799`, Security tools `49298090864`, compatibility `49298090968`, SBOM/provenance `49298090792`).
- PR #492 (2026-12-14): в `.github/smoke-tests/schemathesis/` добавлены изолированный `pyproject.toml` и uv lockfile v1; `.github/workflows/schemathesis-smoke.yml` переведён на `uv sync --locked`, закреплён uv `0.13.15`, кеш привязан к lockfile, добавлен запуск locked `pip-audit`. Lockfile сгенерирован uv на GitHub Actions runner, а не вручную. Bootstrap run `49298663812`: uv `0.13.15`, Python `3.13.18`, 46 разрешённых пакетов, Schemathesis `4.33.1`, pip-audit `2.10.1`, результат `No known vulnerabilities found`.
- PR #492 head `8b28b913ae14fbf5312408737e0c79d1c4408e47`; PR CI 3/3 completed/success: Schemathesis smoke `49298909736`, Security tools `49298909578`, Python quality `49298909593`. Полный Python suite: 790 tests, OK.
- PR #492 squash-merged; точный новый main SHA `0a42d7be08ce4993c03d8bbbe127d91ee84ad343`. Post-merge CI на этом SHA 5/5 completed/success: Schemathesis smoke `49299141620`, Python quality `49299141593`, Security tools `49299141727`, Personal-AI-Library compatibility `49299141681`, SBOM/provenance `49299141570`.
- Schemathesis workflow no longer resolves a mutable dependency graph at each run. This is a confirmed reproducibility gap and hardening fix, not a confirmed application vulnerability. ISSUE-008 remains `OBSERVATION` because Mockoon still has unresolved upstream advisories and the issue covers several workflows.
- Next uncovered scenario selected from the current workflow inventory: inspect only `.github/workflows/bandit-smoke.yml` for transitive dependency reproducibility. Direct Bandit version is pinned to `1.9.4`, but no dedicated lockfile is currently present. Do not revisit Schemathesis or other already recorded workflows.


- PR #493 (2026-12-14): документационная фиксация Schemathesis assessment и PR #492 evidence объединена в `14ee22cc23232f10c322c2fbf6278c0017fa3ac3`. PR CI 2/2 success (Python quality `49299615504`, Security tools `49299615247`); post-merge CI на точном SHA 4/4 success: Python quality `49299907375`, Security tools `49299907391`, Personal-AI-Library compatibility `49299907335`, SBOM/provenance `49299907483`.
- PR #494 (2026-12-14): в `.github/smoke-tests/bandit/` добавлены изолированный `pyproject.toml` и uv lockfile; `.github/workflows/bandit-smoke.yml` переведён на `uv sync --locked`, закреплён uv `0.13.15`, cache keyed to lockfile, добавлен locked `pip-audit`. Bootstrap run `49300244312`: uv `0.13.15`, Python `3.13.18`, 33 пакета, Bandit `1.9.4`, pip-audit `2.10.1`; результат `No known vulnerabilities found`. Существующие safe/unsafe fixtures проверяются как исходный текст, не исполняются.
- PR #494 head `34d5c87cb516660b78d2d784d1a02ee1fbfc2429`; PR CI 3/3 completed/success: Bandit smoke `49300422209`, Python quality `49300422101`, Security tools `49300422079`.
- PR #494 squash-merged; точный новый main SHA `fc561f404c1fd3c9c74ed998686c4931e6c0b622`. Post-merge CI на этом SHA 5/5 completed/success: compatibility `49300706084`, SBOM/provenance `49300706065`, Bandit smoke `49300705915`, Python quality `49300705868`, Security tools `49300705945`.
- Bandit smoke dependency graph теперь воспроизводим; pip-audit не обнаружил известных уязвимостей. Это hardening CI supply chain, не подтверждённая уязвимость приложения. ISSUE-008 остаётся `OBSERVATION` из-за незакрытого upstream риска Mockoon.
- Следующий непокрытый сценарий: только `.github/workflows/ccxt-smoke.yml`; прямой `ccxt==4.5.94` закреплён, но dedicated lockfile отсутствует. Не повторять Schemathesis и Bandit.


- PR #495 (2026-12-14): документационная фиксация Bandit assessment и PR #494 evidence объединена в ebc2f90cb04ac0e89619090b0a72376f1fff27dd. PR CI 2/2 success (Python quality 49301113365, Security tools 49301113537); post-merge CI на точном SHA 4/4 success: Python quality 49301359698, compatibility 49301359872, Security tools 49301359650, SBOM/provenance 49301359653.
- PR #496 (2026-12-14): в .github/smoke-tests/ccxt/ добавлены изолированный pyproject.toml и uv lockfile; .github/workflows/ccxt-smoke.yml переведён на uv sync --locked, закреплён uv 0.13.15, cache keyed to lockfile, добавлен locked pip-audit. Initial bootstrap run 49301711076 обнаружил 4 advisory в транзитивном orjson 3.13.0: PYSEC-2026-4403/4404/4405/4406 (CVE-2026-111182/111186/111189/120506); fix_versions отсутствуют. Не применять downgrade: Trail of Bits сообщает, что upstream patched release отсутствует и рекомендует миграцию с orjson.
- Dependency tree uv tree --invert --package orjson показал путь ccxt 4.5.94 -> orjson 3.13.0. В upstream CCXT v4.5.94 python/ccxt/base/exchange.py код явно ловит ImportError для orjson и использует stdlib json. Поэтому для изолированного smoke environment задано [tool.uv] exclude-dependencies = ["orjson"]; не добавлялся временный meteorjson shim и не менялась версия CCXT.
- Bootstrap run 49302098709: 47 пакетов, uv 0.13.15, CCXT 4.5.94; тест подтвердил, что orjson не установлен и CCXT выбрал стандартный json; pip-audit — No known vulnerabilities found. Lockfile сгенерирован uv на GitHub Actions runner.
- PR #496: https://github.com/HOADF-Team/AI-Toolbox/pull/496. Head ef1a52583d294bbdc9208accab7d8937f70d71bf; PR CI 3/3 completed/success: CCXT public API smoke 49302350288, Python quality 49302350286, Security tools 49302350333.
- PR #496 public API result: BingX spot, BingX swap and OKX spot passed. Binance returned HTTP 451 due to regional eligibility restriction; Bybit returned HTTP 403 due to regional CloudFront block. The smoke intentionally reports secondary venue failures individually and only requires primary BingX spot; do not mark Binance or Bybit verified.
- PR #496 squash-merged; confirmed main SHA 5780312baa0e3759bb4170a8d8b9691226c8b37a. Post-merge CI on exact SHA 5/5 completed/success: SBOM/provenance 49302648585, Personal-AI-Library compatibility 49302648716, Security tools 49302648432, CCXT smoke 49302648467, Python quality 49302648697.
- CCXT workflow now has a reproducible 47-package graph and excludes the known-vulnerable optional orjson dependency while exercising the upstream-documented standard-library fallback. This is a confirmed supply-chain weakness in the CI environment, not a confirmed application vulnerability. ISSUE-008 remains OBSERVATION due to unresolved upstream Mockoon advisories.
- Next uncovered scenario selected from current workflow inventory: inspect only .github/workflows/data-analysis-smoke.yml. It pins pandas==3.1.1 and matplotlib==3.11.2 but has no committed transitive dependency lockfile. Do not repeat CCXT, Bandit or Schemathesis.


- PR #497 (2026-12-14): документационная фиксация CCXT dependency assessment и PR #496 evidence объединена в 8f513ce182e0f63d5be266c2233665959e775b9a. PR CI 2/2 success (Security tools 49303070788, Python quality 49303070775); post-merge CI на точном SHA 4/4 success: Security tools 49303347211, Personal-AI-Library compatibility 49303347156, SBOM/provenance 49303347113, Python quality 49303347450.
- PR #498 (2026-12-14): в .github/smoke-tests/data-analysis/ добавлены изолированный pyproject.toml и uv lockfile; .github/workflows/data-analysis-smoke.yml переведён на uv sync --locked, закреплён uv 0.13.15, cache keyed to lockfile, добавлен locked pip-audit. Bootstrap run 49303893093: 39 пакетов, pandas 3.1.1, Matplotlib 3.11.2, NumPy 2.5.5, pip-audit 2.10.1; pip-audit — No known vulnerabilities found. Smoke подтвердил pandas groupby/aggregation, CSV/JSON round-trip и Matplotlib Agg PNG 640x480.
- PR #498 head 04b5c29c0305f0640d4b0f7e24fd067fe319c777; PR CI 3/3 completed/success: data-analysis smoke 49304082779, Python quality 49304082860, Security tools 49304082912.
- PR #498 squash-merged; точный новый main SHA f42eb461b0cfcbdb3ba4da0833e2e484aeb490e6. Post-merge CI на точном SHA 5/5 completed/success: SBOM/provenance 49304416514, Security tools 49304416597, Python quality 49304416531, data-analysis smoke 49304416548, Personal-AI-Library compatibility 49304416420.
- pandas/Matplotlib smoke dependency graph теперь воспроизводим; pip-audit не обнаружил известных уязвимостей. Это hardening CI supply chain, не подтверждённая уязвимость приложения. ISSUE-008 остаётся OBSERVATION из-за незакрытых upstream advisories Mockoon.
- Следующий непокрытый сценарий: только .github/workflows/crypto-research-smoke.yml. Workflow закрепляет ta_py==2.1.0, backtesting==0.6.6 и pytest==9.2.0, но committed transitive dependency lockfile отсутствует. Не повторять data-analysis, CCXT, Bandit или Schemathesis.


- ISSUE-009 recheck (2026-12-14, main `a73d220ffe629af0b31376bfbb0422be811a6be6`): проверены `scripts/trust_registry.py`, `scripts/trust_registry_history.py`, `TESTS/test_trust_registry.py`, `TESTS/test_trust_registry_history.py`. Поиск OCSP/OCSPRequest/OCSPResponse в этих четырёх файлах не дал совпадений; `trust_registry_history.py` содержит CRL-based TSA revocation path (`-crl_check`). Это подтверждает отсутствие OCSP в проверенном PKI verifier path, но не доказывает отсутствие OCSP во внешнем host stack и не является уязвимостью. Код и тесты не менялись; новые тесты не добавлялись, поскольку проверяется отсутствие незаявленной функции. ISSUE-009 переведён в `BLOCKED`: до появления продуктового требования или реализации OCSP работа не продолжается.


- ISSUE-010 assessment (2026-12-15, base main `d92909150b26777f2ed70b6141adc528509b9bc5`): `safe_archive_io.read_regular_file` uses descriptor-relative `O_NOFOLLOW` and verifies regular-file type, but does not check `st_nlink`; `runtime_run_archive._archive_files` also accepts hard-linked regular entries. A local filesystem characterization confirmed that an in-root hard-link name can reference the same inode and bytes as a name outside the root (`st_nlink == 2`). Existing matrix coverage includes symlinks, FIFOs, sockets, path traversal and TOCTOU but no dedicated hard-link alias case. This is a hardening observation only: exploitability depends on untrusted write access to source/archive roots and host file permissions; Linux protected-hardlink policy constrains cross-owner linking. No runtime changes or tests were made because the supported storage policy is not specified. See [ISSUE-010](issues/ISSUE-010-hardlink-archive-boundary.md).


- Provenance trust-boundary assessment (2026-12-15, main `5881424d838563edb529fc0b6eb0f880bb19b5ee`): reviewed only `.github/workflows/sbom-attestation.yml` and relevant artifact provenance/integrity contracts. Run `49503610671` completed successfully: Syft `1.57.1` and its archive were checksum-verified; CycloneDX SBOM contained 392 components; both SBOM and SLSA provenance attestations were created for source archive digest `sha256:7fb3e01c0f275572a4282fff792de04db466125bb013c04b31fa7882ba5accce`; Sigstore identity claims bound repository, exact workflow path, `refs/heads/main`, and exact source SHA; both `gh attestation verify` steps succeeded. No runtime code/tests changed. Trust boundary: attestation establishes workflow/source identity, not human review or branch-gate enforcement. Current main remains unprotected (`protected=false`, enforcement off, rulesets empty), already tracked by ISSUE-002; no duplicate issue created. SBOM is generated from checkout workspace while subject archive is independently created by `git archive`; both came from the same commit and no mismatch was shown, but exact byte-source equivalence is not asserted. See ISSUE-008 assessment; next hardening candidate is to generate SBOM from extracted attested archive.


- SBOM subject-binding hardening (2026-12-15, base main `d8f8f44eb7fbd200802a26f7878a5c2e2281e593`): `.github/workflows/sbom-attestation.yml` now creates the exact source archive before SBOM generation, extracts it to a fresh temporary tree, and runs Syft against that extracted tree; both SBOM and SLSA attestations continue to reference that same archive. Added `TESTS/test_sbom_attestation_workflow.py` to assert ordering and subject binding. PR validation and exact-SHA post-merge SBOM/provenance run are pending; do not mark PASSED before both succeed.


- ISSUE-011 assessment (2026-12-16, main `45ab66216a47b14bb799e483827a59662568316c`): `scripts/bounded_process.py` kills the POSIX process group but uses `Popen.kill()` on non-POSIX platforms; Python 3.12 documents Windows `kill()` as an alias for `terminate()` / `TerminateProcess()` on the direct child. Existing detached-descendant tests are POSIX-only. A Windows descendant can therefore survive and keep inherited capture pipes open; with `timeout=None`, joins may wait indefinitely. Current repository does not declare Windows support and no Windows execution was run, so this is an `OBSERVATION`, not a confirmed vulnerability. Call sites in `inventory.py`, `run_skill_preflight.py`, and `runtime_archive_cli.py` use finite timeouts. Historical POSIX case `BOUNDED-PROCESS-DETACHED-DESCENDANT-TIMEOUT-001` is already PASSED and was not duplicated. See [ISSUE-011](issues/ISSUE-011-windows-process-tree-cleanup.md). Next step: confirm Windows support before implementation.


- PR #508 (2026-12-16): Gitleaks history coverage hardening merged in `dd886ac7dc644904f687b6628fcd92790a312ff6`. Security workflow now fetches full commit history, retains the redacted working-tree scan, and runs a redacted history scan. Six historical private-key matches were reviewed as marker-string/test-fixture false positives and allowlisted by exact fingerprint only. PR CI 2/2 success; post-merge CI on exact main SHA 4/4 success (Python quality `49735022544`, Security tools `49735022584`, compatibility `49735022530`, SBOM/provenance `49735022520`). Gitleaks checked 2,582 commits with no unignored leaks; full Python suite: 794 tests, OK. ISSUE-012 PASSED.


## Документационная проверка проекта (2026-12-16)

Проведена инвентаризация документации корня репозитория, `CATALOG/`, `REQUESTS/`, всех 41 карточек инструментов в `TOOLS/`, `INTEGRATION/`, `TESTS/`, `SECURITY/` и `docs/`. Для каталога сверены 41 записи `CATALOG/tools.json`, существование путей и статусы (38 `tested`, 3 `reviewed`). Проверены ключевые ссылки, повторяющиеся/противоречивые разделы и утверждения о CI по фактическим workflow. Это проверка согласованности документации, а не повторный runtime-аудит каждого инструмента и не подтверждение всех заявленных платформ.

Подтверждённые несоответствия исправлены в PR #510:

- Две ссылки на отсутствующий `TOOLS/crypto-engines/ENGINE-COMPATIBILITY.md` заменены ссылками на существующие карточки Freqtrade и Hummingbot.
- В `TESTS/ENVIRONMENT-DISCOVERY.md` буквальные символы `\n\n` заменены реальными пустыми строками.
- Уточнено, что `.github/workflows/security-tools.yml` регулярно проверяет семь инструментов, а Bandit запускается отдельным path-filtered workflow; обновлена карточка Bandit с evidence locked CI.
- `TOOLS/security/SBOM-ATTESTATION-PLAN.md` приведён в соответствие с текущим workflow: SBOM создаётся из извлечённого точного source archive; удалено устаревшее утверждение, что этот workflow валидирует Skill map внешнего репозитория.
- В карточках mypy и Ruff устранены повторные заголовки `Verification` и противоречивое утверждение, что установка/запуск не проверялись, хотя ниже приведены успешные CI результаты.
- Карточка CCXT приведена к фактическому тестовому охвату: BingX spot/swap и OKX spot прошли; Binance/Bybit остаются непроверенными из-за региональных ограничений runner.
- Карточка Gitleaks обновлена с учётом redacted scan всей reachable Git history; карточка Syft обновлена с evidence точной привязки SBOM и source archive.
- ISSUE-002 и строка реестра актуализированы по текущему main: `protected=false`, rulesets `[]`, endpoint branch-protection details возвращает 403; статус остаётся `BLOCKED`.

Изменённые документы в PR #510: `CATALOG/README.md`, `CATALOG/SKILL-MAP.md`, `TESTS/ENVIRONMENT-DISCOVERY.md`, `TESTS/SECURITY-TOOL-SMOKE.md`, `TOOLS/security/README.md`, `TOOLS/security/SBOM-ATTESTATION-PLAN.md`, `TOOLS/python/mypy/TOOL.md`, `TOOLS/python/ruff/TOOL.md`, `TOOLS/crypto/ccxt/TOOL.md`, `TOOLS/security/gitleaks/TOOL.md`, `TOOLS/security/syft/TOOL.md`, `TOOLS/security/bandit/TOOL.md`, `docs/security-audit/issues/ISSUE-002-main-branch-governance.md` и реестр.

- PR #510: [docs: reconcile project guides and verification claims](https://github.com/HOADF-Team/AI-Toolbox/pull/510), squash-merged.
- PR CI: **5/5 completed/success** на head `5a24a8cfac0b60c440e49ebd195cf6a40655d58a` — Python quality `49739131591`, Security tools `49739131600`, Validate catalog `49739131675`, Bandit `49739131608`, CCXT `49739131590`.
- Merge SHA и актуальный `main`: `d7b767a3db9594a0a3405466965654f642df204e`.
- Post-merge CI: **7/7 completed/success** — Python quality `49739317069`, CCXT `49739317072`, Validate catalog `49739317110`, Security tools `49739317138`, Bandit `49739317159`, compatibility `49739317178`, SBOM/provenance `49739317233`.
- Дополнительная фиксация post-merge evidence и актуализация ISSUE-002 выполняются в PR #511.
