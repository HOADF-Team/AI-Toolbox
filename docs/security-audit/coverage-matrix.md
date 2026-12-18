# Архивный указатель матрицы покрытия

**Единственный канонический источник полной исторической матрицы:** [архив исходной матрицы](history/coverage-matrix-legacy-2026-12-12.md). Его исходная табличная часть содержит **100 строк сценариев**: 96 PASSED и 4 BLOCKED.

В архиве также сохранены два дополнительных исторических сценария как narrative evidence, но не как отдельные строки исходной таблицы:
- TSA-CMS-UNRELATED-CERT-001 — PR #291: PR CI 3/3 и post-merge CI 4/4 успешно; merge 45a6b7125b0a663df1090ba274add27e14f9cfc5.
- TRUST-REGISTRY-UNHASHABLE-POLICY-VALUES-001 — PR #446: PR CI 3/3 и post-merge CI 4/4 успешно; merge ca14e21b60afa0f65b1279a44e90b58802a34452.

**Итого:** 102 уникальных исторических ID — 98 PASSED (96 строк таблицы и 2 дополнительных сценария) и 4 BLOCKED. Оба дополнительных ID также перечислены в тематическом указателе works/work-001-pki-crl-tsa.md.

Тематические файлы в [works/](works/) не дублируют полные строки матрицы. Они содержат группировку ID и уникальные narrative assessments. Распределение ID: PKI/CRL/TSA — 62; runtime/handoff/approvals — 19; files/artifacts/archives — 15; catalog/inventory/processes — 5; network/unimplemented boundaries — 1.

**Рабочая точка входа для новых задач:** [WORK-REGISTER.md](WORK-REGISTER.md). Новые статусы и задачи ведутся там и в карточках [issues/](issues/). Архивные записи не переписывать; при необходимости актуализации добавлять новую запись с новым evidence.
