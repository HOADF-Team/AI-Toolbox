# Сеть и функции, для которых пока нет реализации

**Статус:** HISTORICAL; исходные статусы сценариев сохранены.
**Базовый SHA миграции:** `2d645a466a17965fbcc11a756b501e1746173de5`

## Назначение и границы

Перенесённые исторические записи: Сетевые ограничения и функции, отсутствие реализации которых не позволяет проводить тесты поведения.

## Этапы и результаты

1. Инвентаризация истории — выполнено: записи извлечены из исходной матрицы.
2. Сопоставление evidence — выполнено на уровне исходных записей: сохранены тесты, ожидаемые и фактические результаты, workflow run IDs, commit SHA, PR и даты.
3. Сохранение статусов — выполнено: статусы не повышались; BLOCKED не превращён в FAILED или PASSED.
4. Актуализация — требуется только при изменении затронутого кода/зависимостей, регрессии или появлении новой проверяемой гипотезы.

## Сводка

- Всего записей: 1
- Статусы: BLOCKED: 1

## Исторические записи (поля сохранены)

| NETWORK-URL-SSRF-ENFORCEMENT-001 | Any AI-driven network tool that accepts a caller-supplied URL must constrain schemes, redirects, DNS-resolved destinations and private/link-local/loopback ranges to prevent SSRF and unintended access to internal services | Negative / integration / threat-boundary assessment | No enforcement implementation or regression test exists in this repository; inspected `TOOLS/networking/curl/TOOL.md`, `TOOLS/web-testing/playwright/TOOL.md`, `.github/workflows/curl-jq-smoke.yml`, and `.github/workflows/web-audit-smoke.yml` | Untrusted URLs and every redirect target must be validated against an explicit scheme/host policy and resolved destination IP policy; validation must resist redirects to internal addresses and DNS rebinding; unsupported protocols must be rejected before network access | Repository inventory contains tool guidance records and smoke workflows that contact only loopback fixtures, but no production URL-fetching adapter, browser gateway, URL allowlist, redirect validator, DNS/IP guard, or network egress policy implementation. The curl record warns agents to restrict schemes/hosts/destination networks but gives no enforceable policy or example; Playwright guidance limits authorized targets but does not implement network interception. Therefore SSRF prevention cannot be demonstrated or tested within this repository. No confirmed SSRF vulnerability in an implemented application endpoint is claimed; the guarantee is **BLOCKED** pending a concrete host/agent integration and its network threat model | `1af19f7f50d5e6b80b7b9522b606ef4e1806fe7d` / PR #437 | 2026-12-10 | BLOCKED |


## Дополнительная историческая оценка

### Network / URL / SSRF boundary — 2026-12-10

Проверены дерево репозитория, записи инструментов curl/OpenSSH/Playwright/Lighthouse и связанные CI workflows. CI использует локальные fixture URLs на 127.0.0.1; production HTTP-fetching adapter или enforcement layer для недоверенных URL в репозитории не обнаружен. Документация curl предупреждает о SSRF, но не обеспечивает проверку redirects, DNS/IP ranges или DNS rebinding; Playwright ограничивает использование авторизованными целями, но не реализует browser request interception или egress restrictions. Поэтому воспроизводимого application endpoint для SSRF-проверки нет; гарантия host/runtime остаётся BLOCKED, а не PASSED. Будущая интеграция должна ограничивать схемы, валидировать каждый redirect, проверять destination IP при соединении и тестировать DNS rebinding / redirect-to-private-IP.
