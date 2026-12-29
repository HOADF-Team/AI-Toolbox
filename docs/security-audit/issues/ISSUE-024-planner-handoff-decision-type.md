# ISSUE-024 — Planner → Handoff Bridge: malformed decision type

**Статус:** FIXED (исправление и два регрессионных теста добавлены; проверки ожидаются)  
**Приоритет:** низкий; robustness / input validation  
**Компоненты:** `scripts/planner_handoff_bridge.py`, `TESTS/test_planner_handoff_bridge.py`  
**Обнаружено:** 2026-12-29  
**Базовый main SHA:** `82334c78dde3ffb3d995a30fbe4311c646e58899`

## Краткое описание

Функция `prepare_workflow_from_planner()` читает поле `decision` из входного словаря и сразу проверяет его выражением:

```python
if decision not in {"select", "abstain", "clarify"}:
    raise PlannerHandoffBridgeError("invalid planner decision")
```

Если поле содержит нехешируемое значение, например список `[]` или словарь `{}`, проверка членства в множестве выбрасывает встроенный `TypeError`. Это происходит до подготовки workflow, но в обход предусмотренного исключения `PlannerHandoffBridgeError`.

## Подтверждённые факты и границы вывода

- На базовом `main` указанная проверка присутствует в `scripts/planner_handoff_bridge.py`.
- В `TESTS/test_planner_handoff_bridge.py` есть проверки допустимых решений, revision mismatch, duplicate Skills, отсутствующего manifest, неоднозначного contract и порядка Skills; отдельной проверки нехешируемого `decision` нет.
- Семантика Python: проверка списка/словаря на членство в set приводит к `TypeError`.
- Тесты репозитория в рамках первичного обнаружения не запускались. Не считать дефект подтверждённым репозиторным regression test до добавления и фактического запуска тестов.

Это дефект устойчивости и обработки некорректного входа. Не установлены удалённая эксплуатация, выполнение кода или обход approval; функция подготавливает план и сама не исполняет Skill.

## Ожидаемое исправление

Проверять тип до проверки членства:

```python
if not isinstance(decision, str) or decision not in {"select", "abstain", "clarify"}:
    raise PlannerHandoffBridgeError("invalid planner decision")
```

Добавить регрессионные тесты, передающие `decision=[]` и `decision={}`, и проверяющие, что в обоих случаях выбрасывается `PlannerHandoffBridgeError`, а не `TypeError`.

## План проверки

1. Узкие тесты `TESTS/test_planner_handoff_bridge.py` с новыми случаями.
2. Связанные тесты planner/handoff bridge.
3. Полный обязательный CI репозитория.
4. После merge проверить новый SHA `main` и post-merge CI.

## Текущее evidence

- Исходник: `scripts/planner_handoff_bridge.py`, функция `prepare_workflow_from_planner()`.
- Тесты: `TESTS/test_planner_handoff_bridge.py`.
- Базовый commit: `82334c78dde3ffb3d995a30fbe4311c646e58899`.
- Ветка для документирования задачи: `audit/issue-024-planner-decision-type-2026-12-29`.
- Исправление: перед проверкой членства добавлен `isinstance(decision, str)`; список и словарь теперь приводятся к `PlannerHandoffBridgeError("invalid planner decision")`.
- Регрессионные тесты: `test_list_decision_is_rejected_with_bridge_error` и `test_dict_decision_is_rejected_with_bridge_error` добавлены.
- Ветка: `fix/issue-024-planner-decision-type-2026-12-29`; основана на main `91230b9a03cf6851460fda4e6a3fac987670454f`.
- Узкие тесты и CI: **ожидают запуска/завершения; PASSED не выставлен**.

## Следующий шаг

Запустить два новых теста, затем весь `TESTS/test_planner_handoff_bridge.py`, связанный набор и обязательный CI. После успешного merge проверить новый `main` SHA и post-merge CI.
