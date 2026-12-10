# Резервная демонстрация Delivery — 2–3 минуты

Это резервный сценарий **локального** demo stack, не production-деплой.
Выполнять из корня репозитория. Подготовить заранее: Docker образы,
`scripts/demo-seed/photos/room-needs-attention.png`, запущенный demo Compose и
засеянные строки. Для Codespaces использовать оба demo override-файла.

## Тайминг и действия (около 2:30)

**0:00–0:20 — назвать сценарий.** «Проверяем фото номера после уборки.
Интерфейс локальный, данные синтетические; GigaChat key отсутствует, поэтому
оценку считает Pillow baseline».

**0:20–0:45 — открыть интерфейс.** Перейти на
<http://localhost:18000>, выбрать фотографию `room-needs-attention.png`.
В форме указать room ID `номер-118`, employee ID `demo-lab6:igor`, API key
оставить пустым. Это локальная открытая конфигурация, не production auth.

**0:45–1:20 — отправить один запрос.** Нажать «Проверить фото» и дождаться
оценки. Показать score и рекомендации; назвать фактически отображённую модель
`baseline-heuristic-v1`. Не обещать точность профессиональной инспекции и не
называть результат GigaChat.

**1:20–1:50 — подтвердить сохранение.** В отдельном заранее подготовленном
терминале выполнить read-only запрос к отдельной demo DB:

```bash
docker compose --env-file /dev/null -p uborochka-lab6-demo \
  -f compose.yml -f scripts/demo-seed/compose.demo.yml \
  -f scripts/demo-seed/compose.codespaces.yml \
  exec -T db psql -U uborochka_demo -d uborochka_demo -c \
  "SELECT a.room_id, a.score, a.model_used, a.status, a.is_demo
   FROM assessments a
   WHERE a.maid_id='demo-lab6:igor'
   ORDER BY a.created_at DESC LIMIT 3;"
```

Вывод доказывает только запись в локальную демонстрационную БД.

**1:50–2:20 — показать наблюдаемость.** Если Grafana уже запущена и проверена,
открыть dashboard **Уборочка — Production overview** и показать панель модели.
Для текущего local no-key пути metric labels показывают baseline и
`degraded=false`. Если dashboard не запущена, не запускать/пересоздавать её во
время показа: открыть <http://localhost:18000/metrics> и показать
`model_calls_total`. Это метрики приложения, не Grafana dashboard.

**2:20–2:30 — закончить честным статусом.** Сказать, что локальная резервная
версия прошла запрос и запись, а публичный Render UI/deployed SHA и live
monitoring перед выступлением нужно подтвердить отдельно.

## Подготовка данных

Однокомандное заполнение и безопасный reset описаны в
[`scripts/demo-seed/README.md`](../../scripts/demo-seed/README.md). Не
выполнять reset во время презентации: для повторного прогона перезаполнить
изолированный demo namespace заранее.
