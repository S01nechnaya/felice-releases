# FELICE HUB 1.0 — единая ветка разработки

**Target:** HUB/Agent 1.0.0, installed baseline 0.9.84. Not a deployable plugin release.

Source of truth: [`docs/FELICE_HUB_1_0_WORK_CHARTER.md`](../../docs/FELICE_HUB_1_0_WORK_CHARTER.md) and original approved strategy.

## Начатая работа (этап A)

- `core/agent_evidence.py`: изолированный, безопасный слой проверки маркетинговых обращений, количественного расхода и черновиков решений. Он **не подключён** к работающему ХАБу и не обращается к API, MariaDB или финансовому модулю.
- `tests/test_agent_evidence.py`: независимые тесты бизнес-инвариантов.
- `.github/workflows/felice-hub-1-0-dev-ci.yml`: проверка на GitHub, без обращения к рабочему серверу.

## Важно

Первый код — **контракты и изолированные алгоритмы**, не готовые readers и не установочный пакет. Далее адаптеры подключаются к реальным таблицам и существующему `agent_management_readers` после проверки релизной базы 0.9.84 в GitHub CI. Отдельные скрипты ручной диагностики 0.9.85 в штатную установку не включаются.

Не изменять `latest-hub.json` до подтверждённого Release Gate 1.0.0.

## Тесты

```bash
python3 -m unittest discover -s development/hub-1.0/tests -p 'test_*.py' -v
```