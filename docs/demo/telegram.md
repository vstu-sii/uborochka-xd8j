# Telegram-бот: настройка и проверка

## Поведение

`POST /webhook/telegram` проверяет заголовок
`X-Telegram-Bot-Api-Secret-Token` постоянным по времени сравнением. Команда
`/start` возвращает инструкцию; фотография скачивается через Telegram Bot API
и передаётся существующему `inspect_photo`, а не отдельной модели или пути
сохранения. Поэтому фото проходит те же image validation, guards, дневные
лимиты, provider selection и PostgreSQL persistence, что и веб-интерфейс.
Telegram user ID используется как `maid_id`, chat ID — как `room_id`.

При установленном `GIGACHAT_AUTH_KEY` вызывается текущий GigaChat primary и
сохраняется Pillow fallback. Ошибки, лимиты и `degraded=true` отражаются
пользователю. Без GigaChat ключа baseline является штатным provider и
`degraded=false`; не называйте это переключением после отказа GigaChat.

## Секреты и доступ

Перед использованием задайте в Render Environment (после разрешённого деплоя)
или другом защищённом secret store:

- `TELEGRAM_BOT_TOKEN` — токен BotFather;
- `TELEGRAM_WEBHOOK_SECRET` — случайная строка из символов `A-Z`, `a-z`, `0-9`,
  `_` или `-`, длиной 1–256 символов;
- `PUBLIC_BASE_URL` — HTTPS URL реально развёрнутого сервиса;
- `INSPECTION_API_KEY` — ключ приложения, необходимый существующим guards в
  `APP_ENV=production`;
- `AUTHORIZED_USER_IDS` — при включённом allowlist добавьте Telegram numeric
  user ID сотрудников.

`GIGACHAT_AUTH_KEY` необязателен для Pillow fallback, но нужен для реальных
вызовов GigaChat. Не передавайте ключи в Git, issue, видеозапись или чат.
В production OpenAPI присутствует `/webhook/telegram`; код маршрута
развёрнут, но бот не запускался, webhook не регистрировался, а наличие Telegram
secrets в Render не подтверждено. В доступном локальном окружении при прежней
проверке Telegram token/secret отсутствовали. Пользовательские production logs
сообщают об ошибке формата GigaChat credentials; ключ не выводился и не
изменялся.

## Запуск приложения

Бот не является отдельным polling-процессом: webhook обслуживается тем же
FastAPI, что и веб-интерфейс и `POST /inspection`. Для локальной разработки
запустите существующие API и PostgreSQL через Compose:

```bash
docker compose up -d --build
```

Откройте `http://localhost:8000`; endpoint `POST /webhook/telegram` доступен
внутри FastAPI. Для реальных updates нужны публичный HTTPS endpoint и настроенные
secrets. Локальный localhost не доступен Telegram напрямую, поэтому не
регистрируйте для него production бота и не используйте туннели без отдельного
согласования. Наличие live webhook не проверено; в рамках текущей задачи бот
не запускать.

## Регистрация webhook после деплоя

Выполните из защищённой административной среды, где переменные уже доступны
как environment variables. Скрипт не печатает токен, secret или ответ Bot API:

```bash
python - <<'PY'
import os

import httpx

token = os.environ["TELEGRAM_BOT_TOKEN"]
secret = os.environ["TELEGRAM_WEBHOOK_SECRET"]
base_url = os.environ["PUBLIC_BASE_URL"].rstrip("/")
try:
    response = httpx.post(
        f"https://api.telegram.org/bot{token}/setWebhook",
        data={
            "url": f"{base_url}/webhook/telegram",
            "secret_token": secret,
            "allowed_updates": '["message"]',
        },
        timeout=httpx.Timeout(10.0, connect=3.0),
    )
    result = response.json()
except (httpx.HTTPError, ValueError):
    raise SystemExit("Webhook registration failed; check the Bot API privately.") from None
if not response.is_success or result.get("ok") is not True:
    raise SystemExit("Webhook registration failed; check the Bot API privately.")
print("Telegram webhook registered.")
PY
```

Для диагностики используйте Telegram `getWebhookInfo` в той же защищённой
среде. Не включайте HTTP debug logging: токен входит в Bot API URL. Приложение
маскирует токен в HTTPX request logs. После регистрации отправьте `/start`, а
затем фотографию; веб-интерфейс остаётся резервом.

## Mock-проверки

Никакого реального обращения к Telegram нет в CI:

```bash
python -m pytest -q tests/test_telegram.py
```

Тесты подменяют Bot API через `httpx.MockTransport` и проверяют `/start`,
обработку фото через существующий inspection handler, отображение результата
деградации, передачу лимита пользователю и отклонение неправильного webhook
secret. Это не доказывает live-доступность Telegram или корректность
production-конфигурации.

Webhook пока не сохраняет обработанные `update_id`. Если Telegram повторит
update после успешной записи оценки, но неудачной отправки ответа, возможна
повторная оценка. Для демонстрации при ошибке доставки проверьте состояние
сообщения, прежде чем повторно присылать фото.
