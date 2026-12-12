# ISSUE-009 — OCSP verification not implemented in inspected PKI path

**Тип:** непроверенная функциональная область  
**Статус:** NOT_TESTED  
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
