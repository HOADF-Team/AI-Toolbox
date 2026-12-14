# ISSUE-009 — OCSP verification not implemented in inspected PKI path

**Тип:** непроверенная функциональная область  
**Статус:** BLOCKED  
**Компонент:** `scripts/trust_registry.py`, `scripts/trust_registry_history.py`

## Суть
В историческом аудите не обнаружен OCSP request/response validation path. Проверенная TSA revocation реализация использует CRLs. Нельзя считать OCSP проверенным или поддерживаемым.

## Влияние и границы
Это отсутствие заявленной реализации в изученном verifier path, а не подтверждённая уязвимость и не доказательство отсутствия OCSP во всём внешнем host stack.

## Если OCSP будет добавлен
Потребуются отдельные тесты responder authorization (включая delegated responders), response signature, CertID matching, thisUpdate/nextUpdate, nonce policy, stale/unknown/revoked statuses и fail-closed behavior.

## Доказательства
Историческая оценка 2026-12-07 в исходной матрице; отдельный OCSP PASSED сценарий отсутствует.

## Следующий шаг
Не начинать реализацию без продуктового требования. При появлении OCSP verifier создать отдельный аудит и тест-план.


## Повторная проверка — 2026-12-14

На актуальном `main` SHA `a73d220ffe629af0b31376bfbb0422be811a6be6` проверены связанные исходники и тесты:

- `scripts/trust_registry.py` — нет OCSP-кода или OCSP API; функция реестра проверяет Ed25519 signing keys, fingerprint, статус и период действия.
- `scripts/trust_registry_history.py` — OCSP/OCSPRequest/OCSPResponse не обнаружены; TSA revocation реализован через CRL (`-crl_check`).
- `TESTS/test_trust_registry.py` и `TESTS/test_trust_registry_history.py` — OCSP-тестов нет; тестовое покрытие соответствует реализованному CRL/TSA пути.

**Вывод:** отсутствие OCSP в проверенном PKI verifier path подтверждено повторно. Это неподдерживаемая функция, а не уязвимость. Нельзя делать вывод о внешнем host stack. Код и тесты не изменялись; тестовый запуск не требовался для статической проверки отсутствующей функции. Статус `BLOCKED` — до появления продуктового требования или реализации OCSP.

**Следующий шаг:** не повторять эту проверку; вернуться к OCSP только при появлении требования или нового verifier path.
