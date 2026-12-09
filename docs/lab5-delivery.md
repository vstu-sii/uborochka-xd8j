# Lab 5 Delivery — Testing Deliverables

## Цель и границы

Роль Delivery отвечает за проверку поведения системы под нагрузкой и при
отказах, фиксацию воспроизводимого релиза и отчёт надёжности. Этот документ —
единая точка входа для проверяющего. Он оценивает доказательства Delivery и
показывает статус общего Definition of Done Lab 5; наличие этого PR не означает,
что работа остальных ролей завершена.

Официальная [версия задания для агента](https://sii.sergeivolchkov.ru/labs/lab5.md)
содержит 13 пунктов DoD, тогда как страница курса отображает 12. Таблица ниже
следует полному списку из markdown-версии.

## Архитектура и выполненные работы

FastAPI обрабатывает запросы на оценку фото, PostgreSQL хранит данные и
пользовательские лимиты. Primary-провайдер — GigaChat-2-Max через
`gigachat==0.2.4`; Pillow fallback — `baseline-heuristic-v1`. Лимиты и guards
остаются в приложении, а не передаются модели. Prometheus собирает метрики,
структурированные логи направляются через Alloy в Loki, а OpenTelemetry traces
экспортируются в Tempo и доступны из Grafana.

- Проведены отдельные нагрузочные матрицы для Pillow и тестового mock primary,
  проверены лимит запросов, восстановление после резкого снижения нагрузки и
  пятиминутный soak. Сырые данные и условия — в
  [отчёте и evidence нагрузочного теста](./load-testing.md).
- В изолированном Compose проверены отказ PostgreSQL с HTTP 503 и восстановление
  после её запуска; ошибки primary-провайдера проверялись SDK-моками, включая
  fallback. Результаты и команды — в [сценариях отказов](./failure-scenarios.md).
- Проверены метрики, логи, traces, dashboard и два alert rules. Отдельно
  записано, какие проверки относятся к mock и к локальной инфраструктуре, — в
  [отчёте надёжности](./reliability.md) и
  [evidence reliability](./evidence/lab5/reliability/).
- Выполнено только короткое read-only наблюдение Render: 21 из 21 запросов
  `/health` успешны за 600.215 секунд. Это 100% выборки за 10 минут, не
  долгосрочный uptime, SLA или недельная стабильность. Render не сообщил
  deployed Git SHA; `/live` вернул 404.
- Lockfiles с hashes созданы pip-tools для production и dev/CI; Docker runtime
  и инфраструктурные образы закреплены тегами и digest. Подробности и команды
  — в [инструкции релиза](./release.md). Параметры образов не обновлялись ради
  перехода на более новые версии.
- GigaChat adapter следует выбранной в
  [ADR-0002](./adr/0002-ai-engineer-model.md) фактической модели из
  `origin/AI_engineer3` (source commit
  `c981e14a40d1b4531b8a47da4ce0f019cf8d0555`), адаптированной к provider
  contract приложения. Проверка TLS включена; SDK загружает временный файл и
  удаляет его после запроса. Для primary заданы `max_tokens=500`,
  `temperature=0.1`, timeout по умолчанию 2 секунды, один retry по умолчанию,
  bounded backoff и отключены generic retries SDK. Модельный alias поставщика
  не фиксирует внешнюю ревизию весов.
- Реальный smoke-test GigaChat не выполнялся: `GIGACHAT_AUTH_KEY` отсутствует
  в process environment и локальном `.env`. Тесты интеграции используют моки;
  их latency и token count не являются измерениями реального GigaChat.

## Результаты и воспроизведение

Все числа ниже относятся к конкретным версиям из исходных отчётов, а не
переносятся автоматически на текущий commit:

| Сценарий | Результат | Ограничение |
|---|---|---|
| Pillow, нагрузочный commit `75455b0cd84a7986659b787ae99b2a977fc6c650` | Ступень 25 пользователей: 14.36 RPS, p95 1,684.2 мс; 50 пользователей превысили SLO p95 2 с (3,805.9 мс). | 25 — максимальная проверенная ступень в рамках SLO в этом окружении, не абсолютная ёмкость. |
| Mock GigaChat, тот же commit | Ступень 10 пользователей: 8.54 RPS, p95 794.1 мс; на 25 пользователях p95 2,957 мс. | Mock добавляет фиксированные 50 мс и не вызывает API; 10 — максимальная проверенная ступень в рамках SLO. |
| PostgreSQL outage, commit `9727563b1d5d80e84688ef0ffcf9a64fa60acf9d` | Изолированная БД остановлена: `/health` и операция инспекции вернули ожидаемый 503; после старта БД health восстановился и запрос сохранил одну запись. | Проверен конкретный отказ до вызова модели/записи; общая идемпотентность и неоднозначный обрыв после COMMIT не доказаны. |
| Render sample, commit тестового приложения `591093eaba8224519f02f996799da6b7c986683f` | `/health`: 21/21 HTTP 2xx, выборочная доступность 100% за 600.215 с; p95 512.770 мс. | Только выборка из 21 запроса за 10 минут. Deployed production SHA неизвестен; долгосрочный uptime не измерен. |

Нагрузочные испытания использовали отдельные Compose projects и тестовые volumes;
production PostgreSQL и production POST-запросы не затрагивались. Для
Codespaces TCP workaround применялся только тестовый host-gateway override.
Воспроизводимые команды и исходные measurements находятся в
[load-testing.md](./load-testing.md),
[failure-scenarios.md](./failure-scenarios.md) и
[evidence/lab5/](./evidence/lab5/).

Установка и минимальный локальный прогон из корня репозитория:

```bash
python -m pip install --require-hashes -r requirements-dev.txt
python -m ruff check .
python -m black --check .
python -m pytest -q
python -m pip check
docker build .
```

Для Compose-конфигураций и полного результата финальной проверки см.
[final-check.md](./evidence/lab5/final-check.md).

## Обязательные артефакты Delivery

| Требование / артефакт | Файл или доказательство |
|---|---|
| Отчёт нагрузочного тестирования | [docs/load-testing.md](./load-testing.md), [load-testing evidence](./evidence/lab5/load-testing/) |
| Сценарии отказов модели и БД | [docs/failure-scenarios.md](./failure-scenarios.md), [PostgreSQL outage evidence](./evidence/lab5/failure-scenarios/postgres-outage.json) |
| Фиксация релизных зависимостей | [requirements.in](../requirements.in), [requirements.txt](../requirements.txt), [requirements-dev.in](../requirements-dev.in), [requirements-dev.txt](../requirements-dev.txt), [docs/release.md](./release.md) |
| Релизный Git tag | `lab5-delivery-release-v2`; аннотированный тег на финальном проверенном commit. Первый тег оставлен неизменным после ошибки runner |
| Отчёт надёжности и доступности | [docs/reliability.md](./reliability.md), [reliability evidence](./evidence/lab5/reliability/) |
| Принятый выбор primary/fallback | [ADR-0001](./adr/0001-model-degradation.md), [ADR-0002](./adr/0002-ai-engineer-model.md) |
| Набор load / uptime сценариев | [tests/load/](../tests/load/), [scripts/check_uptime.py](../scripts/check_uptime.py) |
| Итоговые команды и результаты этой проверки | [docs/evidence/lab5/final-check.md](./evidence/lab5/final-check.md) |

## Definition of Done

Статус указывает, что доказано в репозитории и доступных результатах на момент
подготовки Delivery PR. «Не выполнено» означает, что артефакт или доказательство
не обнаружены в проверяемой версии, а не что другой участник не работает над
ним. Вся Lab 5 не объявляется завершённой, пока незакрытые строки не приняты.

| Требование Lab 5 | Реализация | Файл или доказательство | Статус |
|---|---|---|---|
| Финальные evals прогнаны на релизном теге против критериев успеха | Evals на release tag не найдены | `tests/evals/` отсутствует; реальный GigaChat smoke не выполнялся | не выполнено |
| Названы решения, давшие прирост, и те, что не сработали | Ablation / experiment report в доступном репозитории не найден | `docs/experiments/lab5.md` отсутствует | не выполнено |
| Отчёт качества содержит динамику за семестр и ограничения | Артефакт Quality & Safety в этой проверке не найден | `docs/quality/final-quality-report.md` отсутствует | не выполнено |
| Отчёт безопасности содержит повторные атаки и оценку рисков | Артефакт Quality & Safety в этой проверке не найден | `docs/quality/final-security-report.md` отсутствует | не выполнено |
| Quality-gates зелёные на релизе | CI runner закреплён на Ubuntu 24.04; новый PR/tag run проверяется отдельно. Первый tag run завершился до тестов из-за недоступности Python 3.14.2 на Ubuntu 26.04 | [CI workflow](../.github/workflows/ci.yml), [final check](./evidence/lab5/final-check.md) | выполнено с ограничениями |
| Нагрузочное проведено, предел системы записан | Матрица измерений, SLO-порог и максимальные проверенные ступени записаны отдельно для Pillow и mock | [load report](./load-testing.md), commit `75455b0cd84a7986659b787ae99b2a977fc6c650` | выполнено |
| Отказ модели и БД обрабатывается штатно | DB outage возвращал ожидаемый 503 и восстановился; provider retries/fallback проверены с SDK-моками | [failure report](./failure-scenarios.md), commit `9727563b1d5d80e84688ef0ffcf9a64fa60acf9d` | выполнено с ограничениями |
| Релизный тег собирается воспроизводимо | Hash-locked dependencies, pinned runtime/container digests; новый tag v2 указывает на финальный commit | [release guide](./release.md), [final check](./evidence/lab5/final-check.md) | выполнено с ограничениями |
| Аптайм и латентность за период приведены в отчёте | 21/21 `/health` check за 600.215 секунд; долгосрочная стабильность не подтверждена | [reliability report](./reliability.md), [uptime CSV](./evidence/lab5/reliability/uptime.csv) | выполнено с ограничениями |
| North Star измерена и сравнена с целью | Product артефакт не обнаружен | `docs/north-star.md` отсутствует | не выполнено |
| Каждая боль PRD классифицирована с примером | Product acceptance артефакт не обнаружен | `docs/acceptance.md` отсутствует | не выполнено |
| План доработок к демо приоритизирован | План Product не обнаружен | `docs/acceptance.md` отсутствует | не выполнено |
| Нарратив Demo Day опирается на цифры спринта | Product narrative артефакт не обнаружен | `docs/demo-narrative.md` отсутствует | не выполнено |

## Известные ограничения

- Требуемая курсом неделя стабильного production uptime не подтверждена:
  имеющаяся Render-выборка длится 10 минут; Git SHA развёрнутого сервиса
  неизвестен.
- Реальная модель не вызывалась из-за отсутствия `GIGACHAT_AUTH_KEY`. Mock
  результаты не характеризуют качество, стоимость или latency поставщика.
- В нагрузочных отчётах разные измерения привязаны к разным commits; их нельзя
  складывать в результаты одного запуска.
- Capacity вывод ограничен проверенными профилем, окружением и ступенями. Для
  Pillow 25 пользователей и для mock 10 — только максимальные ступени в SLO,
  не абсолютные пределы системы.
- В доступной ветке отсутствуют обязательные Product, AI Engineer и Quality &
  Safety артефакты, перечисленные в таблице DoD. Эта Delivery сдача не заменяет
  PR остальных ролей и не подтверждает их выполнение.
- Первый release tag `lab5-delivery-release` не перемещался: его GitHub Actions
  run завершился на выборе Python для Ubuntu 26.04 до установки зависимостей.
  Новый candidate tag `lab5-delivery-release-v2` должен быть создан только
  после успешной проверки исправленного runner в PR.
