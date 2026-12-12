# ISSUE-008 — CI supply-chain reproducibility observations

**Тип:** hardening observation; уязвимость не подтверждена  
**Статус:** OBSERVATION  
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
