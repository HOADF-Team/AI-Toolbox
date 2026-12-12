# ISSUE-003 — Network / URL / SSRF enforcement boundary

**Тип:** непроверенная гарантия внешней интеграции, не подтверждённая уязвимость  
**Статус:** BLOCKED  
**Компонент:** будущий host/runtime network adapter; tool guidance curl / Playwright

## Суть
В AI-Toolbox найдены инструкции для сетевых инструментов, но не production URL-fetching adapter или enforcement layer для недоверенных URL. Не обнаружена реализация, которая централизованно ограничивает схемы, redirects, DNS/IP destinations и browser egress.

## Влияние и границы
Внутри текущего репозитория нет соответствующего endpoint, на котором можно воспроизвести SSRF. Нельзя утверждать, что приложение уязвимо или что защита реализована. Гарантия зависит от будущего host/runtime.

## Доказательства
- Историческая оценка 2026-12-10, PR #437 / commit `1af19f7f50d5e6b80b7b9522b606ef4e1806fe7d`.
- Проверялись `TOOLS/networking/curl/TOOL.md`, `TOOLS/web-testing/playwright/TOOL.md` и smoke workflows.
- CI использует фиксированные loopback fixtures; это не general-purpose URL-fetching service.

## Требуемое исправление при появлении интеграции
Enforce scheme allowlist; validate every redirect; resolve and reject loopback/private/link-local/reserved destinations at connection time; defend against DNS rebinding; constrain browser/network egress.

## Следующий шаг
Вернуться к задаче только при добавлении реального host network adapter. Тогда создать интеграционные тесты на redirect-to-private-IP, DNS rebinding и запрещённые схемы.
