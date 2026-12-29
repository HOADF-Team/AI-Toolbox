# ISSUE-008 — CI supply-chain reproducibility observations

**Тип:** hardening observation; уязвимость не подтверждена  
**Статус:** PASSED  
**Компонент:** GitHub Actions smoke workflows, apt packages, container image references

## Наблюдение
Часть smoke workflows устанавливает инструменты по pinned direct versions, но не использует committed lockfiles или полностью hash-locked transitive dependencies. Версии apt packages и Podman test image tag были mutable.

## Влияние и границы
Это снижает воспроизводимость и детерминированность supply chain. Эксплойт, компрометация зависимости или нарушение целостности не воспроизводились. Не объявлять это уязвимостью и не менять production конфигурацию без оценки конкретного workflow.

## Доказательства
- Статическая оценка 2026-12-10, сохранена в open findings исходной матрицы и work-007.
- Повторная проверка 2026-12-12: `.github/workflows/podman-smoke.yml` устанавливала Podman через `apt-get install podman` без версии, а тестовый контейнер запускался по mutable tag `docker.io/library/alpine:3.22`.
- Официальные Docker Library metadata для `alpine:3.22` показывают multi-platform OCI manifest digest `sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f` (источник: docker-library/repo-info, tag-details.md; просмотрено 2026-12-12).

## Выполненное частичное hardening
- В ветке `audit/issue-008-podman-image-digest-2026-12-12` заменён mutable tag на проверенный multi-platform manifest digest.
- Добавлен комментарий в workflow о контролируемом обновлении digest по официальным Docker Library metadata.
- Установка Podman через Ubuntu apt оставлена без жёсткого pin: pinning системного пакета требует отдельной оценки обновлений безопасности и совместимости runner image.
- PR #466 объединён в `main`; merge SHA `878edc2e8f4cb68aa653e2e99165722ea358f50d`.
- Post-merge CI на точном merge SHA: 5/5 check runs завершились `completed/success` — Skills mapping, SBOM attestation, isolated security tools, Podman rootless smoke, Ruff/mypy.
- Это подтверждает работоспособность изменения, но не устраняет все причины supply-chain drift. Статус остаётся `OBSERVATION`.


## Дополнительная статическая проверка workflow — 2026-12-12

Проверены все 19 файлов в `.github/workflows/` на текущем main `de85df5217667a457d800aaddc4db3871d444ebe`. Выявлены дополнительные источники dependency drift:

- `crypto-research-smoke.yml`: `ta_py==2.1.0` и `backtesting==0.6.6` закреплены, но `pytest` устанавливается без версии.
- `rembg-smoke.yml`: перед установкой `rembg[cpu,cli]==2.0.88` выполняется `pip install --upgrade pip` без закреплённой версии pip.
- `playwright-smoke.yml` и `web-audit-smoke.yml`: npm-пакеты имеют прямые версии, но установка выполняется без lock-файла; транзитивное дерево не зафиксировано.
- `curl-jq-smoke.yml`, `exiftool-smoke.yml`, `ffmpeg-smoke.yml`, `gimp-smoke.yml` и `podman-smoke.yml`: системные пакеты устанавливаются из актуального Ubuntu runner apt-репозитория без фиксации версии.

Это статические признаки неполной воспроизводимости, а не доказательство компрометации или уязвимости. Workflow используют временные smoke-окружения; фиксация apt/pip пакетов должна учитывать своевременность security updates. Изменения кода и runtime-поведение в этой проверке не тестировались. Статус остаётся `OBSERVATION`.

## Рекомендация

При следующем изменении соответствующего workflow добавить lock-файл для npm-проектов и фиксировать инструменты, где это не мешает оперативному получению security updates. Для apt-пакетов отдельно оценивать пользу pinning относительно обновлений runner image. Не превращать весь перечень в один массовый pinning PR.

## Post-merge проверка PR #468 — 2026-12-12

- PR #468 объединён squash merge; merge commit и актуальный `main`: `2268f0e07321e56e25a8cbb81a8c350aaabe0d10`.
- PR CI на head `9b54bd2b8e2a0d86c2a98d548851dbccb8e1b10a`: Python quality и Security tools smoke tests — оба `completed/success`.
- Post-merge CI на точном merge SHA: 4/4 workflow завершились `completed/success`:
  - Python quality — run `48966331280`.
  - Security tools smoke tests — run `48966331340`.
  - SBOM and build provenance attestations — run `48966331293`.
  - Validate Personal-AI-Library compatibility — run `48966331304`.
- PR #468 изменял только документацию; runtime-код и тесты не менялись.
- Статус остаётся `OBSERVATION`: dependency drift описан, но уязвимость/компрометация не подтверждена.

## Следующий шаг
Оценить фиксацию версии apt-пакета Podman и остальные mutable/transitive dependency references по конкретным workflow; не задерживать security updates без обоснования.


## Post-merge evidence — PR #474 — 2026-12-12

- Изменён .github/workflows/crypto-research-smoke.yml: установка pytest закреплена на pytest==9.2.0; диагностический вывод теперь сообщает установленную версию.
- PR #474: https://github.com/HOADF-Team/AI-Toolbox/pull/474; PR head SHA 81c7ab3b47af65bebc6ea2949af595bb8c19d353; PR CI 3/3 completed/success: Python quality, Security tools smoke tests, Crypto research and backtesting smoke tests.
- Squash merge commit и подтверждённый main: 8f240ca33aa3c1755e0ef6c421c76477977ef0ee.
- Post-merge CI на точном merge SHA: 5/5 completed/success — Python quality run 49003160348, Security tools smoke tests 49003160341, Crypto research and backtesting smoke tests 49003160301, Personal-AI-Library compatibility 49003160277, SBOM and build provenance attestations 49003160293.
- Изменение ограничено воспроизводимостью smoke workflow; уязвимость не подтверждена, полная фиксация транзитивных зависимостей не заявляется.
- Статус ISSUE-008 остаётся OBSERVATION: другие источники dependency drift из предыдущего анализа не устранены.

## Следующий шаг

Точечно оценить rembg-smoke.yml с неприкреплённой версией pip либо npm smoke workflows без lock-файлов; выбрать один конкретный workflow и не объединять массовые изменения.


## Post-merge evidence — PR #476 — 2026-12-13

- В `.github/workflows/rembg-smoke.yml` команда обновления pip закреплена на `pip==26.3.1`; добавлен диагностический вывод версии pip. `rembg[cpu,cli]==2.0.88` и остальная логика workflow сохранены.
- PR #476: https://github.com/HOADF-Team/AI-Toolbox/pull/476; head SHA `af0b052c43fadb7ea1c2c8f26a50858308d28528`; PR CI 3/3 completed/success: Python quality, Security tools smoke tests, rembg CPU smoke (установка и локальный inference).
- Squash merge и подтверждённый `main`: `581ae529e9f88e33acdffda7533a7e549f9b86e0`.
- Post-merge CI на точном SHA: 5/5 `completed/success`:
  - Install and exercise security tools — run `49014344364`.
  - Install rembg CPU backend and run local inference — run `49014344407`.
  - Generate, attest and verify source SBOM — run `49014344326`.
  - Validate external Skills mapping — run `49014344424`.
  - Ruff and mypy — run `49014344314`.
- Проверка актуального `main` подтвердила тот же SHA; открытых PR на момент фиксации нет.
- Это изменение улучшает воспроизводимость smoke workflow, но не устраняет все источники dependency drift и не является исправлением подтверждённой уязвимости. Статус ISSUE-008 остаётся `OBSERVATION`.

## Следующий шаг

Точечно оценить lock-файл в одном npm smoke workflow (например, `playwright-smoke.yml`), не объединяя несколько workflow в массовое изменение.


## Точечная оценка npm — playwright-smoke.yml — 2026-12-13

- Проверен `.github/workflows/playwright-smoke.yml` на main SHA `e4a445daeb4c641d7fffca10a5b4fe0d0c9ce3d4`; blob SHA workflow: `4a4bb124b6fedd29e76ef72619e339c00a5c2829`.
- Workflow создаёт новый временный каталог `playwright-smoke` на каждом запуске, выполняет `npm init -y`, затем `npm install --save-dev @playwright/test@1.65.1`.
- Прямая версия `@playwright/test` закреплена точно, но `package.json` и создаваемый npm `package-lock.json` остаются внутри временного каталога runner и не хранятся в репозитории. Следовательно, lockfile пересоздаётся при каждом запуске, а ожидаемые версии и integrity hashes не фиксируются в Git.
- Далее команды `npx playwright install --with-deps chromium` и `npx playwright test` используют установленный в этом временном проекте пакет.
- Это подтверждённый недостаток воспроизводимости/фиксации npm supply chain, но не доказательство уязвимости, компрометации или выполнения недоверенного кода.
- Исправление в этом проходе не внесено: безопасное исправление требует создать и проверить committed lockfile для изолированного smoke-проекта, затем заменить установку на `npm ci`. Не генерировать lockfile вручную и не объявлять задачу исправленной без проверки фактического npm lock graph и успешного workflow.
- Результат: `OBSERVATION`; runtime-поведение и npm install не запускались локально. Статический анализ workflow завершён.

**Следующий шаг:** подготовить отдельный постоянный smoke-проект с корректно сгенерированным lockfile и проверить его через `npm ci` и Playwright workflow; до этого оставить текущий workflow без рискованной импровизированной правки.


## Post-merge evidence — PR #479 — 2026-12-13

- Создан постоянный изолированный проект `.github/smoke-tests/playwright/`: `package.json`, npm-generated `package-lock.json` (lockfileVersion 3), и `tests/smoke.spec.js`. Lockfile включает прямую зависимость `@playwright/test@1.65.1` и точные транзитивные пакеты `playwright@1.65.1` / `playwright-core@1.65.1` с npm integrity hashes.
- Lockfile был создан командой npm 10.9.9 на GitHub Actions runner; bootstrap install сообщил 0 vulnerabilities. В финальном workflow ephemeral `npm install` заменён на `npm ci --ignore-scripts`; добавлен npm cache, связанный с committed lockfile. Chromium устанавливается отдельной официальной командой Playwright.
- PR #479: https://github.com/HOADF-Team/AI-Toolbox/pull/479; финальный head SHA `1e016a65c4cc1aa8ef2c89506b5255eb1f834a3a`; PR CI 3/3 completed/success: Playwright smoke (npm ci + Chromium + 1 browser test passed), Python quality (Ruff, mypy, unit tests), Security tools smoke tests.
- Squash merge commit и подтверждённый `main`: `605b611b3fbd5933929a7b20a127e51e6779e5f6`; GitHub сообщил valid signature.
- Post-merge CI на точном SHA: 4/4 completed/success — SBOM/provenance run `49150090694`, Skills mapping `49150090658`, Python quality `49150090588`, Security tools `49150090539`.
- Изменение ограничено CI smoke infrastructure; оно повышает воспроизводимость npm-зависимостей, но не устраняет все источники dependency drift и не является исправлением подтверждённой уязвимости. Статус ISSUE-008 остаётся `OBSERVATION`.

## Следующий шаг

Точечно оценить `.github/workflows/web-audit-smoke.yml` — второй npm smoke workflow без committed lockfile. Сначала проверить его фактическую структуру и существующие каталоги, затем при необходимости повторить схему с npm-generated lockfile и `npm ci`; не менять несколько workflow одновременно.


## Post-merge evidence — PR #480 — 2026-12-13

- PR #480 зафиксировал результаты PR #479 в реестре и карточке. Squash merge SHA `947f733307ebbebc6b63a10ee265fe3225dbff82`; PR CI 2/2 success.
- Post-merge CI на точном SHA 4/4 completed/success: Security tools `49150378856`, Personal-AI-Library compatibility `49150378845`, SBOM/provenance `49150378925`, Python quality `49150378836`.
- Это документационный PR; изменения исходного кода не вносились.

## Post-merge evidence — PR #481 — 2026-12-14

- В `.github/smoke-tests/web-audit/` создан постоянный npm smoke-проект: `package.json`, `package-lock.json`, HTML fixture, локальный сервер и axe-core browser test. Lockfile сгенерирован npm и закоммичен; workflow использует `npm ci --ignore-scripts`, npm cache привязан к lockfile.
- PR #481: https://github.com/HOADF-Team/AI-Toolbox/pull/481; head SHA `152f9e5e562794c9039515ce7fc8e2ff9956fd4d`; PR CI 3/3 completed/success: Lighthouse/axe-core `49214738667`, Security tools `49214738681`, Python quality `49214738682`.
- Squash merge и подтверждённый `main`: `0eb151db4b8de3da1b7210f3debb97dbd7aeecab`; GitHub сообщил valid signature.
- Post-merge CI на точном SHA 4/4 completed/success: Personal-AI-Library compatibility `49232527180`, SBOM/provenance `49232527169`, Python quality `49232527312`, Security tools `49232527198`.
- Статус ISSUE-008 остаётся `OBSERVATION`: изменение укрепляет воспроизводимость CI dependencies; подтверждённая уязвимость не установлена.

**Следующий шаг:** точечно оценить mutable apt package references в одном CI workflow, не менять все workflows сразу и учитывать необходимость своевременных security updates.


## Точечная оценка apt — podman-smoke.yml — 2026-12-14

- Проверен только `.github/workflows/podman-smoke.yml` на main SHA `f8e49accf47cb129db6d1ca9d2f782494015c72a`; blob SHA workflow: `3c3b9ecd1e16232f3a3a997886d7419ebc09e259`.
- Workflow выполняет `sudo apt-get update`, затем `sudo apt-get install --yes podman`; версия Podman из Ubuntu runner apt repository явно не закреплена. После установки выводится `podman --version`, затем проверяются inventory detection, rootless mode и запуск изолированного контейнера.
- Тестовый Alpine image уже закреплён по multi-platform OCI manifest digest `sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f`.
- Решение: не добавлять жёсткий apt version pin в этот workflow. На `ubuntu-latest` доступность конкретной версии в текущем Ubuntu repository меняется вместе с runner image; pin может перестать разрешаться, повысить хрупкость CI или задержать получение security updates. Pin одного пакета при mutable runner image и apt repository snapshot также не обеспечивает полной воспроизводимости.
- Сохранить `apt-get update` и установку актуального Podman из runner repository. Текущие проверки `podman --version`, `inventory.py` и rootless container execution дают runtime-контроль установленного инструмента. Более сильная фиксация потребовала бы контролируемого runner/container image и отдельного процесса обновления, что непропорционально этому smoke workflow.
- Это статическая оценка workflow; apt install и фактическая версия пакета в рамках этого assessment отдельно не запускались. Не заявлять `PASSED` для runtime-поведения и не считать observation уязвимостью.
- Результат: оставить workflow без изменения; ISSUE-008 остаётся `OBSERVATION`.

**Следующий шаг:** аналогично оценить только `.github/workflows/curl-jq-smoke.yml`; не объединять несколько apt workflows в один массовый pinning PR.


## Точечная оценка apt — curl-jq-smoke.yml — 2026-12-14

- Проверен только `.github/workflows/curl-jq-smoke.yml` на main SHA `641627d698b08cc86d9724cbf52c4fcfcebb21ef`; blob SHA workflow: `6d4d34a546f9601b8a4b768e5a8208a523497643`.
- Workflow выполняет `apt-get update` и `apt-get install --yes --reinstall curl jq`, выводит `curl --version` и `jq --version`, затем проверяет обнаружение инструментов через `scripts/inventory.py`.
- Функциональный smoke охватывает локальные HTTP GET и POST, обработку HTTP 404 через `curl --fail`, а также jq-фильтры и проверку JSON-ответов. В workflow нет жёсткой фиксации версий apt-пакетов.
- Решение: не добавлять apt version pin. Особенно для curl важно не задерживать получение исправлений безопасности. Pin пакетов на `ubuntu-latest` при изменяемом runner image и apt repository snapshot не обеспечит полной воспроизводимости и может сделать workflow хрупким.
- Диагностический вывод версий, inventory check и реальные GET/POST/error/JSON smoke tests дают достаточную проверку этого временного CI-инструмента. Workflow оставлен без изменений.
- Это статическая оценка workflow; apt install и версии пакетов отдельно в рамках assessment не запускались. Уязвимость/компрометация не подтверждена; ISSUE-008 остаётся `OBSERVATION`.

## Точечная оценка apt — exiftool-smoke.yml — 2026-12-14

- Проверен только `.github/workflows/exiftool-smoke.yml` на том же main SHA `641627d698b08cc86d9724cbf52c4fcfcebb21ef`; blob SHA workflow: `9e30f0268d452476c2f590176febf54b5152a4bf`.
- Workflow устанавливает `libimage-exiftool-perl` из Ubuntu runner repository через `apt-get update` и `apt-get install --yes`; затем выполняет `exiftool -ver` и `command -v exiftool`.
- После установки workflow генерирует минимальный PNG fixture, читает тип/размер изображения и проверяет round-trip запись/чтение Comment metadata. Это функциональная проверка установленного ExifTool, а не только проверка наличия бинарного файла.
- Решение: не закреплять apt package version. Фиксация одной версии на `ubuntu-latest` без фиксации runner image и apt snapshot не даёт полной воспроизводимости, но может усложнить обновления пакета и сделать smoke workflow зависимым от доступности старой версии в Ubuntu repository. Сохранить получение актуального пакета и runtime metadata round-trip.
- Это статическая оценка; установка apt package и ExifTool runtime отдельно в рамках assessment не запускались. Подтверждённой уязвимости нет; ISSUE-008 остаётся `OBSERVATION`.

**Следующий шаг:** оценить только `.github/workflows/ffmpeg-smoke.yml` на том же критерии — есть ли разумная причина закреплять apt package version с учётом обновлений безопасности и имеющихся runtime checks. Не менять workflow без доказанного выигрыша.


## Точечная оценка apt — ffmpeg-smoke.yml — 2026-12-14

- Проверен только `.github/workflows/ffmpeg-smoke.yml` на main SHA `641627d698b08cc86d9724cbf52c4fcfcebb21ef`; blob SHA workflow: `831a5db0794a3b26ad860f915c378a3ae3d9ff5c`.
- Workflow выполняет `apt-get update` и `apt-get install --yes ffmpeg`; затем выводит версии `ffmpeg` и `ffprobe`, а также build configuration FFmpeg. Версия apt-пакета жёстко не закреплена.
- Функциональный smoke генерирует синтетический MP4 с видео и аудио, проверяет через ffprobe наличие ожидаемых потоков, размер видео, sample rate и положительную длительность, затем полностью декодирует файл в null output.
- Решение: не добавлять apt version pin. FFmpeg связан с системными библиотеками и сборочной конфигурацией runner; закрепление только пакета при mutable `ubuntu-latest` image и apt repository snapshot не обеспечит полной воспроизводимости и может ограничить получение security fixes. Вывод версии и build configuration плюс encode/probe/decode smoke дают полезный контроль фактической сборки.
- Более строгая воспроизводимость потребовала бы фиксированного runner/container image и процесса регулярного обновления этого образа, а не одного apt pin. Для временного smoke workflow это сейчас непропорционально.
- Это статическая оценка workflow; apt install и runtime encode/decode отдельно в рамках assessment не запускались. Уязвимость/компрометация не подтверждена; ISSUE-008 остаётся `OBSERVATION`.

**Следующий шаг:** оценить только `.github/workflows/gimp-smoke.yml` по тому же критерию; не менять workflow без доказанного выигрыша.


## Точечная оценка apt — gimp-smoke.yml — 2026-12-14

- Проверен только `.github/workflows/gimp-smoke.yml` на main SHA `4b3d182f9440eec5ca5fe393b5d7cb785d05fbae`; blob SHA workflow: `21bd97fcd3f17437b02579582f35c3301c22a216`.
- Workflow устанавливает GIMP командой `sudo apt-get update` / `sudo apt-get install --yes gimp` из Ubuntu runner repository на `ubuntu-latest`. После установки выводит `gimp --version` и проверяет наличие batch-интерпретатора.
- Функциональный smoke создаёт минимальный PNG fixture и запускает GIMP без интерфейса с Script-Fu batch-командой. Checkout action закреплён по полному commit SHA; `persist-credentials: false`, `contents: read`, timeout ограничен 15 минутами.
- Решение: не добавлять apt version pin. Фиксация только GIMP при изменяемых runner image и apt repository snapshot не обеспечит полной воспроизводимости всей графической/system dependency chain, зато может затруднить получение актуальных исправлений безопасности и доступность пакета. Для строгой воспроизводимости потребовался бы контролируемый runner/container image с регламентом обновления, а не pin одного apt-пакета.
- Диагностический вывод `gimp --version`, проверка batch-интерпретатора и реальный headless Script-Fu smoke дают контроль установленной версии и критического режима запуска. Workflow оставлен без изменений.
- Это статическая оценка workflow; apt install и GIMP runtime отдельно в рамках assessment не запускались. Не заявлять runtime `PASSED`; подтверждённой уязвимости или компрометации нет. ISSUE-008 остаётся `OBSERVATION`.

**Следующий шаг:** не повторять оценку apt workflows curl, ExifTool, FFmpeg, Podman и GIMP. Перед новой задачей ISSUE-008 определить конкретный оставшийся mutable/transitive dependency reference по актуальному workflow; без такого evidence не создавать ещё один pinning PR.


## Redocly npm lockfile — implementation evidence — 2026-12-14

- Подтверждённый исходный пробел: workflow устанавливал `@redocly/cli@2.83.0` через `npm install --no-save --no-package-lock`, поэтому dependency graph не сохранялся в Git. Это observation воспроизводимости, не finding уязвимости.
- В PR #488 создан изолированный npm smoke-проект `.github/smoke-tests/redocly/` с `package.json` и npm-generated `package-lock.json` (lockfileVersion 3); lockfile получен от npm в GitHub Actions artifact, не написан вручную.
- `.github/workflows/redocly-openapi-smoke.yml` использует `npm ci --prefix .github/smoke-tests/redocly --ignore-scripts`; npm cache привязан к lockfile. Добавлен `npm audit --audit-level=high`; существующие OpenAPI lint и Arazzo local API smoke сохранены.
- Bootstrap run `49273628625`: генерация lockfile и `npm ci` успешны; `npm audit` сообщил 0 vulnerabilities; CLI version `2.83.0`; OpenAPI lint и Arazzo smoke успешны.
- PR #488: https://github.com/HOADF-Team/AI-Toolbox/pull/488; branch `audit/issue-008-redocly-lockfile-bootstrap-2026-12-14`; head `14735cadb039422fbed6d525a466f4ad286268a4`. Финальный PR CI 3/3 `completed/success`: Python quality run `49273886167`, Redocly OpenAPI lint/API smoke run `49273886230`, Security tools run `49273886130`.
- На момент записи PR #488 открыт; merge SHA и post-merge CI ещё отсутствуют. Не отмечать post-merge validation как PASSED до отдельной проверки main.
- Предыдущий PR #487 содержал assessment и неверно устаревшее утверждение, что lockfile/runtime smoke ещё не выполнены. Assessment сохранён; его устаревшее состояние superseded результатами bootstrap и PR #488. PR #487 закрывается без merge, чтобы не объединять дублирующие документационные изменения.
- ISSUE-008 остаётся `OBSERVATION`: техническое укрепление CI выполнено и PR CI прошёл, но это не исправление подтверждённой уязвимости и не доказательство безопасности всего supply chain.

**Следующий шаг:** после merge PR #488 проверить новый SHA `main` и все обязательные post-merge workflows; затем выбрать следующий конкретный непокрытый workflow.


## Post-merge evidence — PR #488 — 2026-12-14

- PR #488 объединён squash merge; актуальный `main` подтверждён на merge SHA `e394563f33957367b479a4f987046de0854d55c1` (commit message: `build(ci): bootstrap and verify Redocly npm lockfile (#488)`).
- PR CI на финальном head `6adf87c0920683a0b2992324f1eac306549424ff`: 3/3 completed/success — Python quality `49274590215`, Redocly OpenAPI lint/API smoke `49274590235`, Security tools smoke `49274590130`.
- Post-merge CI на точном `main` SHA `e394563f33957367b479a4f987046de0854d55c1`: 5/5 completed/success — Python quality `49285772385`, SBOM/provenance `49285772343`, Personal-AI-Library compatibility `49285772239`, Security tools smoke `49285772386`, Redocly OpenAPI/API smoke `49285772274`.
- Следовательно, изменения Redocly lockfile прошли и PR CI, и обязательные post-merge workflows. Это подтверждает работоспособность конкретного изменения; не означает, что весь supply chain или репозиторий полностью безопасен.
- Статус ISSUE-008 остаётся `OBSERVATION`: источник dependency drift для Redocly smoke workflow устранён, но сама карточка охватывает несколько независимых workflow и не является подтверждённой уязвимостью.

**Следующий шаг:** не повторять уже закрытые npm lockfile проверки (Playwright, web-audit, Redocly) и оценки apt workflows (Podman, curl/jq, ExifTool, FFmpeg, GIMP). При продолжении сначала найти в актуальных workflow новый конкретный mutable/transitive dependency reference; без такого evidence новую задачу не создавать.


## Точечная оценка npm — Mockoon CLI — 2026-12-14

- Проверен только `.github/workflows/mockoon-smoke.yml` на main SHA `b212ff89f559a87e0939b5c0fcb43acf8cb49522`; blob SHA workflow: `d40c6e41999909ce8e12e5f40667aee1f7f0c5f1`.
- Исходный workflow закрепляет прямую версию `@mockoon/cli@9.10.0`, но устанавливает её глобально через `npm install --global`; committed `package-lock.json` отсутствует. Это подтверждённый пробел воспроизводимости транзитивного dependency graph, не самостоятельная уязвимость AI-Toolbox.
- Bootstrap на GitHub Actions runner подтвердил: для `@mockoon/cli@9.10.0` npm audit сообщил 10 уязвимостей в дереве зависимостей (7 high, 3 moderate). Для официального Mockoon CLI `9.11.0` (release от 2026-12-03) npm audit сообщил 6 (3 high, 3 moderate). В lockfile 9.11.0 остались `@faker-js/faker@9.9.0`, `@oclif/core@4.14.0` и `minimatch@10.2.6`; исправления для основной группы npm audit предлагает через downgrade CLI до `1.5.0` (semver-major), поэтому автоматический `npm audit fix --force` не является безопасным обновлением.
- Подтверждение upstream advisory: `@faker-js/faker` до 10.5.0 содержит GHSA-qxc2-j82w-r537 (CVE-2026-73231), уязвимость в `faker.helpers.fake`. Mockoon v9.11.0 использует Faker 9.9.0; его `FakerWrapper` допускает вызов `helpers.fake` через шаблонный helper. Это делает advisory релевантным для обработки недоверенных Mockoon environment files, но не доказывает эксплуатацию в CI данного репозитория: workflow использует статический доверенный OpenAPI fixture и привязывает mock server к `127.0.0.1`. Не классифицировать это как подтверждённую уязвимость AI-Toolbox.
- Временный bootstrap run `49295621326` на CLI `9.11.0` подтвердил успешные `npm ci`, импорт OpenAPI, Mockoon validate и локальный HTTP smoke. Это подтверждает работоспособность конкретного тестового сценария; npm audit при этом не прошёл порог high и был сохранён как evidence, а не проигнорирован.
- Решение: не добавлять lockfile и не переводить workflow на `npm ci` в этом PR. Сначала дождаться upstream-обновления Mockoon/Faker и повторить audit; не подменять Faker major override без подтверждения совместимости. Не применять downgrade CLI и не ослаблять security gate ради зелёного CI.
- Временные изменения были только в отдельной экспериментальной ветке; в `main` код не менялся. Статус ISSUE-008 остаётся `OBSERVATION`: обнаружены dependency drift и upstream advisories, но эксплуатация через текущий доверенный CI fixture не доказана.

Evidence:
- Mockoon workflow: https://github.com/HOADF-Team/AI-Toolbox/blob/main/.github/workflows/mockoon-smoke.yml
- Mockoon v9.11.0 source wrapper: https://github.com/mockoon/mockoon/blob/v9.11.0/packages/commons-server/src/libs/templating-helpers/faker-wrapper.ts
- Faker advisory: https://github.com/advisories/GHSA-qxc2-j82w-r537
- Mockoon v9.11.0 release: https://github.com/mockoon/mockoon/releases/tag/v9.11.0

**Следующий шаг:** проверить только `.github/workflows/schemathesis-smoke.yml` на наличие аналогичного незакреплённого Python dependency graph; не менять Mockoon workflow до upstream security update.


## Post-merge evidence — PR #490 — 2026-12-14

- PR #490 merged successfully: https://github.com/HOADF-Team/AI-Toolbox/pull/490.
- PR head SHA `0221b566f790faf9433a83187164adeb08ef6960`; PR CI 2/2 completed/success: Security tools `49296104129`, Python quality `49296104018`.
- Squash merge and confirmed `main`: `ec50e1582fb0c7c0a4bbdacff0a6295da17c1d13`.
- Post-merge CI on that exact SHA 4/4 completed/success: Python quality `49296386456`, Security tools `49296386207`, Personal-AI-Library compatibility `49296386267`, SBOM/provenance `49296386239`.
- The PR records assessment only; Mockoon workflow was not changed. Its unresolved upstream dependency advisories remain open, so ISSUE-008 remains `OBSERVATION`.

**Next step:** assess only `.github/workflows/schemathesis-smoke.yml`; do not revisit Mockoon until Mockoon/Faker publishes a compatible patched dependency set.


## Schemathesis Python dependency graph — 2026-12-14

- Reviewed only `.github/workflows/schemathesis-smoke.yml` at main `6dbf43230d2fc677876482fc077f32360f65861e` (workflow blob `380c186c455a6ac6bccede5425033f9d304cd3be`). The workflow pinned direct `schemathesis==4.33.1` but used `uv tool install` without a committed lockfile; every run could resolve a different transitive dependency graph.
- This is a confirmed reproducibility gap, not an application vulnerability. The workflow sends bounded generated requests only to a local fixture on `127.0.0.1`.
- Bootstrap run `49298663812` on GitHub Actions generated a uv lockfile for 46 packages. Evidence: uv `0.13.15`, Python `3.13.18`, Schemathesis `4.33.1`, pip-audit `2.10.1`; `pip-audit` reported `No known vulnerabilities found`. Lockfile was generated by uv on the runner and committed; no lock data was handwritten.
- PR #492 added `.github/smoke-tests/schemathesis/pyproject.toml` and `uv.lock`; workflow now pins uv `0.13.15`, installs with `uv sync --locked`, keys cache to the lockfile, runs the locked pip-audit tool, and then runs the existing bounded API smoke.
- PR #492: https://github.com/HOADF-Team/AI-Toolbox/pull/492. Head `8b28b913ae14fbf5312408737e0c79d1c4408e47`; PR CI 3/3 completed/success: Schemathesis `49298909736`, Security tools `49298909578`, Python quality `49298909593`. Full Python suite: 790 tests, `OK`.
- Squash merge / confirmed main SHA: `0a42d7be08ce4993c03d8bbbe127d91ee84ad343`.
- Post-merge CI on exact main SHA 5/5 completed/success: Schemathesis `49299141620`, Python quality `49299141593`, Security tools `49299141727`, Personal-AI-Library compatibility `49299141681`, SBOM/provenance `49299141570`.
- Result: the Schemathesis dependency graph is now locked and audited in CI. This closes this workflow's reproducibility gap; it does not prove all workflows or the full repository secure. ISSUE-008 remains `OBSERVATION` because Mockoon remains deferred pending compatible upstream security updates.

**Next uncovered scenario:** inspect only `.github/workflows/bandit-smoke.yml`. It pins direct `bandit==1.9.4` but currently has no dedicated transitive dependency lockfile. Do not repeat Schemathesis, Mockoon, or workflows already recorded above.


## Bandit Python dependency graph — 2026-12-14

- Reviewed only `.github/workflows/bandit-smoke.yml` at main `14ee22cc23232f10c322c2fbf6278c0017fa3ac3` (workflow blob `80a29ca06a87470ad3a4cd63e21f4138afe771ef`). Direct `bandit==1.9.4` was pinned, but CI used pip install without a committed lockfile; transitive dependencies could drift between runs.
- The smoke script `TESTS/smoke_bandit.py` invokes Bandit against safe and intentionally unsafe source fixtures, validates expected B301/B602 findings and zero findings for safe code, and does not execute fixture source. No runtime application vulnerability is asserted.
- Bootstrap run `49300244312` generated a uv lockfile on GitHub Actions for 33 packages. Evidence: uv `0.13.15`, Python `3.13.18`, Bandit `1.9.4`, pip-audit `2.10.1`; `pip-audit` reported `No known vulnerabilities found`.
- PR #494: https://github.com/HOADF-Team/AI-Toolbox/pull/494. Added `.github/smoke-tests/bandit/pyproject.toml` and `uv.lock`; workflow now pins uv `0.13.15`, uses `uv sync --locked`, keys cache to the lockfile, and runs locked pip-audit before the existing fixture scan.
- PR head `34d5c87cb516660b78d2d784d1a02ee1fbfc2429`; PR CI 3/3 completed/success: Bandit smoke `49300422209`, Python quality `49300422101`, Security tools `49300422079`.
- Squash merge / confirmed main SHA: `fc561f404c1fd3c9c74ed998686c4931e6c0b622`.
- Post-merge CI on exact main SHA 5/5 completed/success: compatibility `49300706084`, SBOM/provenance `49300706065`, Bandit smoke `49300705915`, Python quality `49300705868`, Security tools `49300705945`.
- Result: Bandit smoke dependency graph is now locked and audited in CI. This closes the reproducibility gap for this workflow only; it does not prove all workflows or the repository secure. ISSUE-008 remains `OBSERVATION` because Mockoon's upstream advisory remains unresolved.

**Next uncovered scenario:** inspect only `.github/workflows/ccxt-smoke.yml`. It pins direct `ccxt==4.5.94` but currently has no dedicated transitive dependency lockfile. Do not repeat Schemathesis or Bandit.


## CCXT Python dependency graph — 2026-12-14

- Reviewed only .github/workflows/ccxt-smoke.yml at main ebc2f90cb04ac0e89619090b0a72376f1fff27dd (workflow blob f014a03621c4f68d00d0d9fb552c4371eec67cd2), plus the matching CCXT tool card and TESTS/smoke_ccxt.py. Direct ccxt==4.5.94 was pinned, but CI used pip install without a committed lockfile.
- Initial bootstrap run 49301711076 resolved 48 packages and pip-audit found 4 known vulnerabilities in orjson 3.13.0: PYSEC-2026-4403 (CVE-2026-111182), PYSEC-2026-4404 (CVE-2026-111186), PYSEC-2026-4405 (CVE-2026-111189), PYSEC-2026-4406 (CVE-2026-120506). pip-audit reported no fix versions. The initial bootstrap failed closed; no vulnerable lockfile was committed.
- uv tree --invert --package orjson showed ccxt 4.5.94 -> orjson 3.13.0. Upstream Trail of Bits published that no patched upstream orjson release is available and recommends migrating rather than downgrading: https://blog.trailofbits.com/2026/12/10/unpatched-critical-vulnerabilities-in-orjson/
- Inspected CCXT v4.5.94 source at https://github.com/ccxt/ccxt/blob/v4.5.94/python/ccxt/base/exchange.py (blob 6c11c0019bc8a9b202a1a88fa49f31286bfb38ee). It explicitly catches ImportError when importing orjson and falls back to Python standard-library json.
- Safe resolution for this isolated smoke environment: uv project config excludes upstream orjson using exclude-dependencies=["orjson"]. No downgrade and no meteorjson shim are used. Bootstrap run 49302098709 generated a 47-package lock, confirmed orjson is absent, confirmed CCXT uses stdlib json, and pip-audit reported No known vulnerabilities found. uv 0.13.15, Python 3.13.18, CCXT 4.5.94, pip-audit 2.10.1.
- PR #496: https://github.com/HOADF-Team/AI-Toolbox/pull/496. Added .github/smoke-tests/ccxt/pyproject.toml and uv.lock; workflow now uses uv sync --locked, pins uv 0.13.15, caches by lockfile, runs pip-audit and asserts the stdlib JSON fallback before the public market-data test.
- PR head ef1a52583d294bbdc9208accab7d8937f70d71bf; PR CI 3/3 completed/success: CCXT smoke 49302350288, Python quality 49302350286, Security tools 49302350333.
- PR #496 public API results: BingX spot passed, BingX swap passed, OKX spot passed. Binance returned HTTP 451 due to regional eligibility restriction; Bybit returned HTTP 403 due to regional CloudFront block. The smoke only requires primary BingX spot and reports secondary failures individually. Do not mark Binance or Bybit verified.
- Squash merge / confirmed main SHA: 5780312baa0e3759bb4170a8d8b9691226c8b37a.
- Post-merge CI on exact main SHA 5/5 completed/success: SBOM/provenance 49302648585, Personal-AI-Library compatibility 49302648716, Security tools 49302648432, CCXT smoke 49302648467, Python quality 49302648697.
- Result: the CCXT smoke dependency graph is reproducible and does not install vulnerable upstream orjson. This is a confirmed supply-chain issue in the previous CI environment, not a confirmed application vulnerability. ISSUE-008 remains OBSERVATION because Mockoon's upstream advisories remain unresolved.

**Next uncovered scenario:** inspect only .github/workflows/data-analysis-smoke.yml. It pins pandas==3.1.1 and matplotlib==3.11.2 but has no committed transitive dependency lockfile. Do not repeat CCXT, Bandit or Schemathesis.


## pandas and Matplotlib Python dependency graph — 2026-12-14

- Reviewed only .github/workflows/data-analysis-smoke.yml at main 8f513ce182e0f63d5be266c2233665959e775b9a (workflow blob a205c5565dedb52ddb170f63c03913870df65bb3), plus the pandas/Matplotlib tool cards and TESTS/smoke_data_analysis.py. Direct pandas==3.1.1 and matplotlib==3.11.2 were pinned, but CI used pip install without a committed lockfile; transitive dependencies could drift between runs.
- Bootstrap run 49303893093 generated a uv lockfile on GitHub Actions for 39 packages. Evidence: uv 0.13.15, Python 3.13.18, pandas 3.1.1, Matplotlib 3.11.2, NumPy 2.5.5, pip-audit 2.10.1. pip-audit reported No known vulnerabilities found.
- The same bootstrap run passed the existing offline functional smoke: pandas groupby/aggregation, CSV round-trip, JSON round-trip, and Matplotlib Agg PNG output at 640x480.
- PR #498: https://github.com/HOADF-Team/AI-Toolbox/pull/498. Added .github/smoke-tests/data-analysis/pyproject.toml and uv.lock; workflow now pins uv 0.13.15, uses uv sync --locked, keys cache to the lockfile, runs locked pip-audit, and executes the same offline smoke test.
- PR head 04b5c29c0305f0640d4b0f7e24fd067fe319c777; PR CI 3/3 completed/success: data-analysis smoke 49304082779, Python quality 49304082860, Security tools 49304082912.
- Squash merge / confirmed main SHA: f42eb461b0cfcbdb3ba4da0833e2e484aeb490e6.
- Post-merge CI on exact main SHA 5/5 completed/success: SBOM/provenance 49304416514, Security tools 49304416597, Python quality 49304416531, data-analysis smoke 49304416548, Personal-AI-Library compatibility 49304416420.
- Result: pandas/Matplotlib dependency graph is now locked and audited in CI. This closes the reproducibility gap for this workflow only; it does not prove all workflows or the repository secure. ISSUE-008 remains OBSERVATION because Mockoon's upstream advisories remain unresolved.

**Next uncovered scenario:** inspect only .github/workflows/crypto-research-smoke.yml. It pins ta_py==2.1.0, backtesting==0.6.6 and pytest==9.2.0 but has no committed transitive dependency lockfile. Do not repeat data-analysis, CCXT, Bandit or Schemathesis.


## rembg CPU/CLI dependency graph — 2026-12-14

- Reviewed only `.github/workflows/rembg-smoke.yml` and the rembg tool card. The workflow installed `rembg[cpu,cli]==2.0.88` with pip but did not commit a transitive dependency lockfile. The CLI extra pulled `gradio==6.33.0`, which pulled upstream `orjson==3.13.0`; `pip-audit` reported four known advisories for that upstream package.
- Confirmed the dependency path in the resolved graph: `orjson -> gradio -> rembg[cli]`. The original smoke includes actual CPU inference, so simply removing the CLI extra would have broken the test's required behavior.
- Evaluated Trail of Bits' `meteorjson` fork and `meteorjson-orjson` compatibility package. Their published PyPI provenance ties the compatibility package to `trailofbits/meteorjson` and its GitHub Actions publishing workflow. The upstream project explicitly states the fork is temporary and maintained through 2027-05-31; this is a temporary migration bridge, not a permanent dependency strategy.
- Bootstrap run 49308680083 resolved 107 packages using uv 0.13.15 / Python 3.13. The lock excludes upstream `orjson`, retains Gradio and rembg CLI, and uses `meteorjson==3.13.0` plus `meteorjson-orjson==0.1.0`. Import compatibility and JSON round-trip were checked; CLI help and file-input command help passed.
- The bootstrap run also passed real synthetic-image CPU inference. Output assertions: PNG, RGBA, 160x160, non-constant alpha. `pip-audit` reported: No known vulnerabilities found.
- PR #501: https://github.com/HOADF-Team/AI-Toolbox/pull/501. Added `.github/smoke-tests/rembg/pyproject.toml` and `uv.lock`; `.github/workflows/rembg-smoke.yml` now pins uv 0.13.15, installs via `uv sync --locked`, runs `pip-audit`, and preserves real CPU inference.
- PR head 2047f44b982ba8e114329b90517334300dba73c2; PR CI 3/3 completed/success: rembg smoke 49308976915, Python quality 49308977048, Security tools 49308976896.
- Squash merge / confirmed main SHA: ae73ac51a8829d32368a57261bb6edd9ff863c3e.
- Post-merge CI on exact main SHA 5/5 completed/success: SBOM/provenance 49309256482, rembg smoke 49309256465, Skills compatibility 49309256485, Python quality 49309256248, Security tools 49309256382.
- Result: the rembg smoke dependency graph is now locked and audited; the vulnerable upstream `orjson` distribution is absent while Gradio/CLI and actual image inference continue to work. This is supply-chain hardening, not a confirmed vulnerability in AI-Toolbox application code. ISSUE-008 remains `OBSERVATION` because the Mockoon/Faker upstream advisory is still deferred.

**Next uncovered scenario:** re-check only the deferred Mockoon/Faker upstream security update and compatible release status before considering a dependency refresh. Do not repeat rembg, crypto-research, data-analysis, CCXT, Bandit or Schemathesis assessments.


## Mockoon/Faker upstream re-check — 2026-12-14

- Rechecked the latest official Mockoon releases: latest stable remains v9.11.0, published 2026-12-03; no newer stable release is listed as of this audit.
- Inspected upstream v9.11.0 source at exact tag: `packages/commons-server/package.json` still declares `@faker-js/faker: 9.9.0`; `packages/commons-server/src/libs/templating-helpers/faker-wrapper.ts` validates the method path and invokes the selected Faker method. The already-recorded advisory GHSA-qxc2-j82w-r537 affects Faker versions before 10.5.0 and is relevant to `helpers.fake`.
- Therefore the previously recorded issue remains unchanged: latest Mockoon stable still carries the vulnerable Faker version; no compatible upstream patch has been published. Do not update the AI-Toolbox CLI pin to v9.11.0 merely for version freshness, do not add a lockfile that would freeze the vulnerable graph, and do not apply a semver-major downgrade or unverified override.
- No source or workflow changes made for Mockoon. Keep this item deferred until Mockoon updates its Faker dependency to a fixed compatible version and the complete npm audit + local HTTP smoke can pass.

Evidence:
- Latest releases API: https://api.github.com/repos/mockoon/mockoon/releases (v9.11.0, published 2026-12-03).
- Upstream CLI package at v9.11.0: https://github.com/mockoon/mockoon/blob/v9.11.0/packages/cli/package.json
- Upstream commons-server dependencies at v9.11.0: https://github.com/mockoon/mockoon/blob/v9.11.0/packages/commons-server/package.json
- Faker wrapper at v9.11.0: https://github.com/mockoon/mockoon/blob/v9.11.0/packages/commons-server/src/libs/templating-helpers/faker-wrapper.ts
- Advisory: https://github.com/advisories/GHSA-qxc2-j82w-r537

**Next step:** wait for a compatible Mockoon/Faker upstream security update; re-run the targeted npm audit and local OpenAPI HTTP smoke only after that release. No other ISSUE-008 workflow needs repeating.


## SBOM and build-provenance trust-boundary assessment — 2026-12-15

- Reviewed only `.github/workflows/sbom-attestation.yml` and the relevant artifact provenance/integrity contracts. Current workflow run: [49503610671](https://github.com/HOADF-Team/AI-Toolbox/actions/runs/49503610671), on exact main commit `5881424d838563edb529fc0b6eb0f880bb19b5ee`.
- The workflow checks out the exact commit with `actions/checkout` pinned to full commit SHA and `persist-credentials: false`; Syft `1.57.1` is installed only after validating the checksum-manifest digest and the downloaded archive checksum. `actions/attest` is also pinned to a full commit SHA. Job permissions are scoped to `contents: read`, `id-token: write`, and `attestations: write`; no repository write permission is granted.
- The run generated a non-empty CycloneDX SBOM and validated its format; the log reports 392 components. It created both an SBOM attestation and SLSA provenance for the source archive with SHA-256 `7fb3e01c0f275572a4282fff792de04db466125bb013c04b31fa7882ba5accce`. GitHub/Sigstore certificate identity claims identify repository `HOADF-Team/AI-Toolbox`, workflow `.github/workflows/sbom-attestation.yml`, ref `refs/heads/main`, and source commit `5881424d838563edb529fc0b6eb0f880bb19b5ee`; both signatures were recorded in Rekor and stored in the repository (attestation records 81506760 and 81506778).
- Both in-workflow verification steps completed successfully using `gh attestation verify` constrained by repository, exact signer workflow path, and the expected SLSA provenance / CycloneDX predicate types. The complete job finished `success`.
- **Trust limitation:** an attestation proves that the identified GitHub workflow produced a statement for the subject digest; it does not by itself prove that the source commit was reviewed or that required CI/approval gates were enforced before reaching `main`. Current GitHub branch metadata reports `protected=false`, required-check enforcement `off`, and the repository rulesets endpoint returns an empty list. This is the already-recorded ISSUE-002 governance blocker, not a new duplicate finding.
- **SBOM subject-binding note:** Syft scans `$GITHUB_WORKSPACE`, while the attested subject is produced separately with `git archive "$GITHUB_SHA"`. Both derive from the same exact checkout/commit in this run and no content mismatch was demonstrated. However, the workflow does not explicitly generate the SBOM from the extracted attested archive, so byte-for-byte equivalence between the catalog input and attested subject is not independently asserted. Treat this as a hardening opportunity, not a confirmed vulnerability.
- No runtime code or tests changed. This assessment does not claim that all source provenance or the repository is secure. ISSUE-008 remains `OBSERVATION`; ISSUE-002 remains `BLOCKED` pending owner-controlled branch governance.

**Next step:** consider a narrow workflow hardening that generates the SBOM from the exact source archive that is later attested; separately unblock ISSUE-002 by configuring and re-verifying main branch rules.


## Exact SBOM subject binding hardening — 2026-12-15

- Based on the assessment above, changed `.github/workflows/sbom-attestation.yml` so the workflow first creates the deterministic source archive from exact `$GITHUB_SHA`, then extracts that archive into a fresh runner-temporary directory, and runs Syft against that extracted tree.
- The CycloneDX SBOM is therefore generated from the exact archive contents later supplied as `subject-path` to both `actions/attest` steps. The previous separate scan of `$GITHUB_WORKSPACE` is removed.
- Extraction uses `--no-same-owner --no-same-permissions` and asserts expected repository paths exist before scanning.
- Added `TESTS/test_sbom_attestation_workflow.py` to assert step ordering, archive-to-extraction binding, Syft input, and that both attestations still use the same archive subject.
- Validation is pending in PR CI. The SBOM/provenance workflow is configured to run on `main`, so its full attestation behavior must additionally be confirmed by post-merge CI on the exact merge SHA; do not mark this hardening PASSED before that run succeeds.
- No application runtime code changed. This is a provenance consistency hardening, not remediation of a confirmed exploitable vulnerability.


## Exact SBOM subject binding — post-merge verification — 2026-12-15

- PR #505 merged: https://github.com/HOADF-Team/AI-Toolbox/pull/505. Merge commit and exact `main` SHA: `0ab0ed5f115c4be877ff9e59aff8a6176bf749ff`.
- Post-merge workflow run [49516947911](https://github.com/HOADF-Team/AI-Toolbox/actions/runs/49516947911) completed `success` on that exact SHA. Every step succeeded: deterministic source archive creation, extraction of that archive, CycloneDX SBOM generation from the extracted archive, SBOM attestation, SLSA provenance attestation, and both constrained `gh attestation verify` checks.
- Python quality run [49516947783](https://github.com/HOADF-Team/AI-Toolbox/actions/runs/49516947783) completed `success`; Ruff, mypy, and the full unit test suite all passed. Other post-merge workflows also completed `success`: Security tools `49516947621` and Personal-AI-Library compatibility `49516947492`.
- Result: exact SBOM subject binding hardening is verified and may be treated as `PASSED`. This does not close ISSUE-008: Mockoon/Faker remains deferred pending a compatible upstream security update. No application runtime code changed, and this result is not a claim that the entire repository is secure.


## Повторная upstream-проверка Mockoon/Faker — 2026-12-16

- Проверены GitHub releases API репозитория `mockoon/mockoon` и исходники точного последнего stable tag `v9.11.0`.
- Последний stable release остаётся `v9.11.0`, опубликован 2026-12-03; более нового stable release в выдаче releases API нет.
- В `packages/commons-server/package.json` на tag `v9.11.0` зависимость всё ещё закреплена как `"@faker-js/faker": "9.9.0"`.
- GitHub Advisory Database указывает, что `@faker-js/faker` уязвим до `10.4.0` включительно и исправление доступно начиная с `10.5.0` (GHSA-qxc2-j82w-r537 / CVE-2026-73231).
- Следовательно, latest stable Mockoon по-прежнему поставляет уязвимую версию Faker; совместимого upstream исправления в последнем stable tag не обнаружено. Это относится к зависимости Mockoon smoke environment, не является подтверждением уязвимости AI-Toolbox runtime.
- Не менять закреплённый Mockoon CLI и не добавлять lockfile, который зафиксировал бы известную уязвимую транзитивную зависимость. Не форсировать override до Faker 10.x без upstream подтверждения совместимости Mockoon.
- Текущий AI-Toolbox main на момент проверки: `2d9043966555e8e0a5f6a990bcfe4ff18ad6deba`; открытых PR нет.
- Источники: [Mockoon v9.11.0 release](https://github.com/mockoon/mockoon/releases/tag/v9.11.0), [точный commons-server package.json](https://github.com/mockoon/mockoon/blob/v9.11.0/packages/commons-server/package.json), [Faker security advisory](https://github.com/advisories/GHSA-qxc2-j82w-r537).

**Результат:** `OBSERVATION`, без изменения кода и тестов. Следующий шаг прежний: дождаться Mockoon stable release с совместимой исправленной Faker dependency; после него выполнить targeted npm audit и локальный OpenAPI HTTP smoke. Остальные сценарии ISSUE-008 повторно не проверялись.


## Current-state recheck (2026-12-18)

- Текущий AI-Toolbox main на момент проверки: `3e2f4ed5e929115ec2a1021e28b03313898d7e6f`; в `.github/workflows/` находится 20 workflow-файлов. Предыдущая консолидированная статическая проверка охватывала 19 файлов; дополнительный `skills-compatibility.yml` проверен отдельно: workflow и job имеют только `contents: read`, `actions/checkout` закреплён полным commit SHA, `persist-credentials: false`; внешний Personal-AI-Library клонируется как validation input, а точный resolved commit записывается в job summary. Дополнительных write permissions или runtime dependencies не обнаружено. Это не заменяет повторный полный review всех 20 файлов на одном SHA.
- Upstream recheck: latest stable Mockoon release остаётся `v9.11.0` (2026-12-03); `packages/commons-server/package.json` закрепляет `@faker-js/faker` на `9.9.0`. Совместимый stable release с исправленной зависимостью не обнаружен. Изменений в workflow и runtime не внесено; ISSUE-008 остаётся `OBSERVATION`.


## Повторная upstream-проверка Mockoon/Faker — 2026-12-21

- Проверен актуальный workflow AI-Toolbox на main `72daee8fa08a259c9ffd2661b51d3219e0f9526d`: `.github/workflows/mockoon-smoke.yml` устанавливает `@mockoon/cli@9.10.0`, запускает импорт/валидацию OpenAPI и локальный HTTP smoke на loopback.
- Проверен официальный latest stable release Mockoon через GitHub Releases API: `v9.11.0`, опубликован 2026-12-03. Более нового stable release API не возвращает.
- Точные upstream manifests на tag `v9.11.0`: `@mockoon/cli` зависит от `@mockoon/commons-server@9.11.0`; manifest `packages/commons-server/package.json` по-прежнему закрепляет `@faker-js/faker@9.9.0`. Для сравнения, manifest `v9.10.0` также закрепляет Faker `9.9.0`. Следовательно, обновление текущего workflow с CLI 9.10.0 до 9.11.0 не устраняет advisory.
- GitHub Security Advisory `GHSA-qxc2-j82w-r537` указывает affected versions `<=10.4.0`, patched version `10.5.0`. Mockoon latest stable пока не перешёл на исправленную версию.
- Не обновлять workflow до 9.11.0 под видом security fix и не добавлять npm override на Faker 10.x без upstream compatibility evidence: это могло бы создать неподтверждённое сочетание зависимостей. Не добавлять lockfile, фиксирующий известную уязвимую транзитивную версию.
- Источники: [Mockoon v9.11.0 release](https://github.com/mockoon/mockoon/releases/tag/v9.11.0), [v9.11.0 commons-server manifest](https://github.com/mockoon/mockoon/blob/v9.11.0/packages/commons-server/package.json), [v9.10.0 commons-server manifest](https://github.com/mockoon/mockoon/blob/v9.10.0/packages/commons-server/package.json), [Faker advisory](https://github.com/advisories/GHSA-qxc2-j82w-r537).
- В этом проходе выполнена проверка upstream release metadata и точных package manifests; `npm audit` и фактический OpenAPI HTTP smoke не запускались, поскольку совместимая безопасная версия upstream пока отсутствует. Runtime/workflow не менялись.

**Результат:** `OBSERVATION`, совместимое upstream исправление не обнаружено. Следующий шаг — повторить только эту upstream-проверку после нового stable Mockoon release; тогда выполнить `npm audit`, проверить фактическое дерево установки и локальный OpenAPI HTTP smoke. Остальные сценарии ISSUE-008 не повторялись.


## PR #535 post-merge verification — 2026-12-21

- PR #535 merged successfully; exact resulting `main` SHA: `2ca73ec3e7c2b7ebe1b01b3d4d9c5da757070242`.
- GitHub Actions queried for the exact merge SHA and `push` event returned five completed successful workflows: Python quality (`50801782723`), Security tools smoke tests (`50801782690`), Trading engines smoke tests (`50801782636`), SBOM and build provenance attestations (`50801782710`), Personal-AI-Library compatibility (`50801782641`).
- This confirms post-merge CI did run; it corrects the earlier provisional report that no runs were visible at the time of the first query.
- No runtime or workflow code changed in PR #535. ISSUE-008 remains `OBSERVATION`: the Mockoon/Faker upstream dependency has no compatible fixed release yet. Do not mark the observation `PASSED` or `FAILED` based only on documentation CI.

## Current-main documentation synchronization — 2026-12-24

- Current `main` at synchronization start: `dd4a62745b36f86def9eee565fd9f24d7c31f55f`.
- Existing PR #537 (`4e2882e3bb46f69a9fde3fdc444d39446eebc70c`) targeted stale base `26f45b06bfbb509f64d668b277a7a2499e159f4a`; GitHub reported `mergeable=false`, `mergeable_state=dirty`. Its diff was documentation-only and contained the 2026-12-24 upstream recheck in this card plus the corresponding register update.
- Reapplied that evidence on a fresh branch created from the current `main`, rather than merging the stale branch. This preserves intervening documentation, including the ISSUE-014 Pillow remediation and post-merge evidence.
- The upstream result is unchanged: Mockoon v9.12.0's `@mockoon/commons-server@9.12.0` still pins `@faker-js/faker@9.9.0`; the workflow remains on CLI 9.10.0. No forced override, unsafe version bump, or lockfile was added.
- Result remains `OBSERVATION`. `npm audit`, resolved dependency-tree inspection, and local OpenAPI HTTP smoke remain deferred until a compatible Mockoon release updates Faker. No runtime/workflow code or tests changed in this documentation synchronization.
- PR #537 is superseded by the fresh current-main documentation branch and should be closed after its replacement PR is opened.


## Mockoon lockfile workflow reactivation — 2026-12-26

- По отдельному решению владельца возобновлена ранее отложенная проверка Mockoon/Faker в PR #541.
- В `.github/smoke-tests/mockoon-cli/` сохранены отдельный `package.json`, committed `package-lock.json` (lockfileVersion 3) и regression test для CVE-2026-73231. Lockfile фиксирует Mockoon CLI/commons-server 9.12.0, Faker 10.5.0 и integrity hashes.
- `.github/workflows/mockoon-smoke.yml` переведён на `npm ci`; npm cache привязан к `.github/smoke-tests/mockoon-cli/package-lock.json`. Path filters включают весь `.github/smoke-tests/mockoon-cli/**`.
- Workflow выполняет `npm ls`, `npm audit --audit-level=high`, `test:faker-security`, проверку версии CLI, inventory detection, OpenAPI import/validate и loopback HTTP smoke.
- PR #541 синхронизирован с актуальным `main` SHA `bd893fcdfe6278146520a2cb58887eba54ac248f`. Новый head: `7ff7012fed4c712a178c2328f9c2a9379a5f97f5`.
- GitHub создал 5 PR workflow runs: Mockoon smoke `51963616967`, Python quality `51963616966`, Security tools `51963616972`, SBOM/provenance `51963616993`, Skills compatibility `51963617023`. На момент записи все пять имели статус `queued`.
- Результат пока `FIXED`, не `PASSED`: конфигурация и lockfile обновлены, но `npm ci`, audit, regression test и runtime smoke должны быть подтверждены CI. Не объединять PR до завершения обязательных проверок и проверки совместимости override.
- Это hardening изолированной CI-среды; подтверждённая уязвимость AI-Toolbox runtime не заявляется.


## PR #541 — post-merge verification (2026-12-27)

- PR #541: https://github.com/HOADF-Team/AI-Toolbox/pull/541 — squash merge выполнен; merge commit и подтверждённый `main` SHA: `18caf00f89391b39682cafba72e2e040b2c671fd`.
- PR head `e9f3dceaccbd51c053da8477b5559555b0cc685b`: все 6 workflow завершились `success` до merge.
- Post-merge CI на точном merge SHA также завершился 6/6 `completed/success`:
  - Trading engines smoke tests — run `52057569950`.
  - Python quality — run `52057569928`.
  - SBOM and build provenance attestations — run `52057569984`.
  - Mockoon CLI API mocking smoke test — run `52057570013`.
  - Validate Personal-AI-Library compatibility — run `52057570011`.
  - Security tools smoke tests — run `52057570002`.
- Mockoon workflow фактически подтвердил установку через `npm ci`, `npm audit --audit-level=high` без уязвимостей, разрешённое дерево `@mockoon/cli@9.12.0` / `@mockoon/commons-server@9.12.0` / `@faker-js/faker@10.5.0`, regression test для CVE-2026-73231 (`PASS`), inventory detection (`PASS`), OpenAPI import/validation и loopback HTTP response (`PASS`).
- Ветка и lockfile относятся к изолированному CI smoke fixture. Это не подтверждает наличие уязвимости в runtime AI-Toolbox и не устраняет автоматически все остальные ранее отмеченные mutable apt package/image references в иных workflows.
- **Результат:** `PASSED` для выполненного Mockoon/Faker smoke workflow и связанных изменений PR #541. Не трактовать как утверждение, что вся supply chain репозитория полностью воспроизводима или безопасна.


## Targeted CI dependency review — Schemathesis workflow — 2026-12-28

- Reviewed only `.github/workflows/schemathesis-smoke.yml` and its dedicated project files on current `main` SHA `baaee12e1df350e1ff24836e724902aa27de224e`.
- Workflow pins `actions/checkout` and `astral-sh/setup-uv` to full commit SHAs, pins uv to `0.13.15`, and uses a committed `.github/smoke-tests/schemathesis/uv.lock` with `uv sync --locked`.
- Direct Schemathesis dependency is exact-pinned (`schemathesis==4.33.1`). The lockfile contains 46 package records; all 45 external dependency records include artifact metadata (sdist and/or wheels with SHA-256 hashes). The single record without artifact metadata is the expected local virtual project root, not an external dependency.
- The audit tool `pip-audit` is included in the dedicated locked `audit` dependency group and executed after installation. The workflow also runs the actual Schemathesis CLI against a loopback-only local OpenAPI fixture; no third-party service or remote API target is used.
- Python is selected as the 3.13 minor line (`uv python install 3.13`, project constraint `>=3.13,<3.14`, lock requirement `==3.13.*`); the patch release is intentionally supplied by uv rather than frozen. No evidence here establishes a supply-chain vulnerability or a reason to delay Python security patch updates.
- No workflow or runtime changes were justified. This was a static configuration/lockfile review; the workflow was not manually re-executed in this assessment.
- **Result:** no new defect found in the Schemathesis dependency graph. Its external Python dependencies are lockfile-pinned with hashes and CI enforces the lock with `--locked`. ISSUE-008 remains a broader hardening observation only; this does not prove every workflow fully reproducible.


## Targeted CI dependency review — OpenSSH smoke workflow — 2026-12-28

- Reviewed only `.github/workflows/openssh-smoke.yml` on current `main` SHA `30c8783567a0eb983d2ff08d62e555303c11554f`.
- The workflow uses `ubuntu-latest`, pins `actions/checkout` to full commit SHA `3d3c42e5aac5ba805825da76410c181273ba90b1`, disables persisted checkout credentials, and grants only `contents: read`.
- It installs `openssh-client` and `openssh-server` from the runner's current Ubuntu apt repository without exact package pins. It records both resolved Debian package versions using `dpkg-query` and records `ssh -V` in the job summary.
- The runtime smoke creates an ephemeral loopback-only sshd instance and ephemeral Ed25519 keys; it verifies public-key login with strict host-key checking and separately asserts that a deliberately incorrect known-hosts key is rejected. Password auth, forwarding, root login, and TTY are disabled in the disposable server configuration.
- Decision: do not pin apt package versions here. Pinning only these packages while both `ubuntu-latest` and the apt repository snapshot remain mutable would not make the environment reproducible, could make package resolution brittle, and could delay security updates. The workflow records the exact installed versions and exercises the security-relevant local SSH behavior.
- This was a static workflow review; no new runtime execution was triggered for this assessment. No vulnerability or supply-chain compromise was demonstrated. No workflow or runtime changes were justified.
- **Result:** no new defect found in this workflow. This is a scoped review only and does not establish full reproducibility of every workflow. ISSUE-008 remains a broader hardening observation; keep its existing status and do not infer repository-wide security from this result.

**Next step:** do not repeat already assessed npm/apt workflows. Revisit ISSUE-008 only when a new workflow introduces a concrete mutable/unlocked dependency reference or when a compatible upstream Mockoon/Faker release warrants a targeted refresh.


## PR #562 dependency update and final synchronization — 2026-12-28

- PR [#562](https://github.com/HOADF-Team/AI-Toolbox/pull/562) обновил только `.github/workflows/mockoon-smoke.yml`: `actions/upload-artifact` с `v4.6.2` на `v7.0.2`, закреплённый полным commit SHA `cf430e030ddbb5b0abf93d22962f4752f3646cd9`.
- Перед merge PR был синхронизирован с актуальным `main`; итоговый PR head: `fbee2451738fdac8ba63db754e1b8b83c851ce2c`. Все 5 PR workflow runs завершились `success`; проверка mergeability — `clean`.
- PR squash-merged 2026-12-28. Merge commit и подтверждённый `main` SHA: `613d7c5c6e35b45e2ca9bcfe542c050e2352b754`.
- Post-merge CI на точном SHA завершён: 5/5 workflows `success` — Python quality (`52284427976`), Security tools smoke tests (`52284428062`), Mockoon CLI API mocking smoke test (`52284427897`), Validate Personal-AI-Library compatibility (`52284427960`), SBOM and build provenance attestations (`52284427964`). Из check runs: Ruff and mypy, Windows bounded-process runtime, Validate external Skills mapping, Install and exercise security tools, Install Mockoon CLI smoke и Publish signed source SBOM attestations — все `success`; `Generate, attest and verify source SBOM` — `skipped` по условию workflow. Это ожидаемый skip, не провал.
- Связанный документационный PR [#563](https://github.com/HOADF-Team/AI-Toolbox/pull/563) ранее был объединён в `e85380dae14e5848baf80b6de57d74afa1e1966b`; он содержит scoped статический review OpenSSH workflow. Его review остаётся ограниченным указанным workflow и не является доказательством полной воспроизводимости всей CI supply chain.
- **Итог ISSUE-008:** `PASSED` для выполненных и перечисленных сценариев/изменений; широкое наблюдение о воспроизводимости CI supply chain не трактуется как устранённое во всём репозитории. Новая уязвимость не подтверждена. Не повторять проверенные сценарии без нового конкретного evidence.
- **Следующий непокрытый шаг:** при появлении нового smoke workflow или изменении существующего точечно проверить его mutable action/image/package references и lockfile enforcement; не повторять уже проверенные Mockoon, Schemathesis и OpenSSH сценарии без изменения их конфигурации.


## Documentation synchronization — PR #564 — 2026-12-28

- PR [#564](https://github.com/HOADF-Team/AI-Toolbox/pull/564) updated this issue card and `docs/security-audit/WORK-REGISTER.md` to record the final ISSUE-008 evidence and current repository state.
- PR head: `452bfff187b3424805b2d8b8d2ad50c71d95757b`; squash merge commit and confirmed `main` SHA: `a29f125980e886b40001a2a9efb2215c6c42ad6d`.
- All five PR workflow runs and all five post-merge workflows on the exact merge SHA completed successfully. The post-merge workflows were Python quality, Personal-AI-Library compatibility, SBOM/build provenance, Security tools, and Trading engines.
- No production code or tests changed in this documentation-only PR. The historical synchronization note for PR #562 is retained unchanged; the register's current-state header and ISSUE-008 evidence row now point to PR #564.


## PR #565 — post-merge verification — 2026-12-28

- PR [#565](https://github.com/HOADF-Team/AI-Toolbox/pull/565) updated `WORK-REGISTER.md` and this card to synchronize the recorded repository state and preserve the preceding evidence.
- PR head SHA: `10a335fe6b647e2cec40d11c8739c5d87d228a7a`; all five PR workflow runs completed successfully before merge.
- PR #565 was squash-merged. Merge commit and independently confirmed `main` SHA: `b89fa5dcbaf85558061d2b8bc3c89bafc0b110bb`. No open PRs.
- All five push-triggered post-merge workflows on the exact merge SHA completed successfully: Python quality, Validate Personal-AI-Library compatibility, SBOM and build provenance attestations, Security tools smoke tests, and Trading engines smoke tests.
- Exact-SHA check runs: 7 completed `success`; `Generate, attest and verify source SBOM` completed `skipped` under the workflow's conditional execution. This is an expected conditional skip, not a failure.
- Documentation-only change: no runtime code or tests changed. The register header, ISSUE-008 row, and this card now record PR #565 and its post-merge evidence. Earlier records for PRs #562–#564 remain intact.


## Targeted CI dependency review — Podman smoke workflow — 2026-12-29

- Reviewed `.github/workflows/podman-smoke.yml` and `TOOLS/container-runtime/podman/TOOL.md` on current `main` SHA `52ca0009c99e728b8dbdc1c8beac62e688a4b551`.
- The workflow installs Podman with `apt-get install --yes podman` from the current Ubuntu runner repository and does not pin the distro package version. It records the installed Podman version during the smoke test. This is an intentional moving security-update source; pinning only the package while `ubuntu-latest` and the apt repository remain mutable would not make the full runner reproducible and could delay security updates. No package pin was introduced.
- The workflow's Alpine test image is pinned to the multi-platform OCI manifest digest `sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f`, and the container runs with `--network=none`. The user-facing Podman tool card still showed the mutable `alpine:3.22` tag in its example; this documentation inconsistency is corrected in this PR to use the same digest.
- This was a scoped static review of one workflow and its tool card. No runtime vulnerability or supply-chain compromise was demonstrated. No workflow/runtime change was justified; documentation only.
- **Result:** no new defect found in the reviewed Podman workflow. This does not establish full reproducibility of every CI workflow. ISSUE-008 remains a broader hardening observation.

## PR #573 documentation synchronization — 2026-12-29

- PR #573 synchronized the ISSUE-024 evidence and register. It was squash-merged as `52ca0009c99e728b8dbdc1c8beac62e688a4b551`.
- Exact-SHA post-merge push workflows: Python quality, Trading engines, Personal-AI-Library compatibility, SBOM/build provenance, and Security tools — all 5/5 completed successfully. No open PRs were present at verification.
- This record does not convert the broader ISSUE-008 supply-chain observation into a repository-wide pass.


## PR #574 — post-merge verification — 2026-12-29

- PR [#574](https://github.com/HOADF-Team/AI-Toolbox/pull/574) was squash-merged after all required PR checks completed successfully on its exact head SHA `5c083b140e3d2ad16366aedb7b367bf1566ee87e`. The four required checks (Ruff and mypy; isolated security tools; external Skills mapping; source SBOM generation/verification) all completed successfully. Other PR workflow checks also completed; the signed-attestation publication job was conditionally skipped as expected for a pull request.
- Confirmed merge commit and current `main` SHA: `9eefb504516dd27fad8da0ad61fe55bce984b44e`; no open PRs at verification time.
- All seven push-triggered post-merge workflows on that exact SHA completed `completed/success`: SBOM/build provenance (`52482898704`), Security tools smoke tests (`52482898629`), Podman rootless container smoke test (`52482898702`), Validate catalog (`52482898705`), Trading engines smoke tests (`52482898643`), Python quality (`52482898762`), and Personal-AI-Library compatibility (`52482898553`).
- The PR changed documentation and the Podman tool-card example only; no runtime code or tests changed. The example now uses the same verified multi-platform Alpine OCI manifest digest as the workflow. Podman remains installed from the current Ubuntu apt repository without a hard version pin for the previously documented runner/security-update reasons.
- **Result:** post-merge CI is confirmed 7/7 successful for this exact `main` SHA. ISSUE-008 remains a scoped hardening observation; this evidence does not establish full reproducibility of every workflow or a repository-wide security pass.
