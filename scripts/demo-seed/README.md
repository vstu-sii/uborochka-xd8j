# Изолированное демо-окружение

Окружение поднимает локальный FastAPI, отдельную PostgreSQL с БД
`uborochka_demo` и собственный volume. Порты: UI/API `18000`, PostgreSQL
`55432`. `.env` проекта не подключается. Ключ GigaChat пустой, поэтому
запросы используют Pillow `baseline-heuristic-v1`; production и внешняя модель
не затрагиваются.

Нужны Docker Compose, Python 3.14.2 и установленные зависимости из
`requirements-dev.txt` в активном окружении. Из корня репозитория запустить:

```bash
docker compose --env-file /dev/null -p uborochka-lab6-demo \
  -f compose.yml -f scripts/demo-seed/compose.demo.yml up -d --build

DATABASE_URL=postgresql://uborochka_demo:demo_only@127.0.0.1:55432/uborochka_demo \
  python scripts/demo-seed/seed.py seed
```

В Codespaces, где bridge TCP между контейнерами ограничен, добавьте только
demo-specific host-gateway override к команде Compose:

```bash
docker compose --env-file /dev/null -p uborochka-lab6-demo \
  -f compose.yml \
  -f scripts/demo-seed/compose.demo.yml \
  -f scripts/demo-seed/compose.codespaces.yml \
  up -d --build
```

Этот вариант направляет только app и мигратор к опубликованному локальному
порту demo PostgreSQL. Не подключайте к нему внешнюю или production БД.

Откройте <http://localhost:18000>, загрузите одну из фотографий в
`scripts/demo-seed/photos/`, и используйте `demo-lab6:anna` либо
`demo-lab6:igor` как ID сотрудника. Для локальной demo-конфигурации API key
оставьте пустым. UI отправит запрос в `/inspection`; Pillow fallback рассчитает
новую оценку и PostgreSQL сохранит её.

Заполнение повторяемо: `seed` заменяет только аккаунты с префиксом
`demo-lab6:` и их связанные оценки. Очистка данных этого демо-сценария — одной
командой:

```bash
DATABASE_URL=postgresql://uborochka_demo:demo_only@127.0.0.1:55432/uborochka_demo \
  python scripts/demo-seed/seed.py reset
```

Seed/reset принимают только соединение к loopback (`localhost`, `127.0.0.1` или
`::1`), порту `55432`, database `uborochka_demo`, пользователю
`uborochka_demo`, локальному паролю `demo_only` и `APP_ENV` не равному
`production`. Удаляются только users с собственным `demo-lab6:` namespace;
каскадно удаляются только их оценки и рекомендации; связанные daily/monthly
usage counters также очищаются по тому же namespace. Скрипт не принимает
удалённые hosts, другой порт или другое имя базы. Не передавайте ему production
`DATABASE_URL`.

Для выключения изолированного Compose проекта без удаления его volume:

```bash
docker compose --env-file /dev/null -p uborochka-lab6-demo \
  -f compose.yml -f scripts/demo-seed/compose.demo.yml down
```

Удаление volume намеренно не включено в инструкцию: оно необратимо стирает
всю БД этого проекта. Demo reset удаляет только записи с отмеченным префиксом.

Синтетические PNG генерируются seed-командой Pillow для тестов загрузки. Это
иллюстративные изображения, а не реальные помещения или фотографии клиентов.
