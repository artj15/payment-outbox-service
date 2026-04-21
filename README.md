# Асинхронный сервис процессинга платежей

Микросервис принимает запросы на оплату, сохраняет их в PostgreSQL, публикует событие в RabbitMQ по **Outbox**, обрабатывает сообщение одним **consumer** (эмуляция платёжного шлюза) и вызывает **webhook** клиента с повторными попытками.

## Стек

FastAPI, Pydantic v2, SQLAlchemy 2 async, PostgreSQL, RabbitMQ, FastStream, Alembic, Docker Compose.

## Запуск

Используется **Docker Compose v2**.

Из корня репозитория:

```bash
docker compose up --build
```

Сервисы: `postgres`, `rabbitmq`, `migration` (Alembic), `app` (API на порту **8000**), `consumer`. Образ один: контекст сборки — **корень проекта** (`.`), код монтируется одним volume `.:/app`.

Переменные окружения задаются в `.env` (пример уже в репозитории): `POSTGRES_*`, `RABBIT_URL`, `API_KEY`.

## Аутентификация

Для эндпоинтов **`/api/v1/*`** нужен заголовок `X-API-Key` (значение из `API_KEY`). В ТЗ указано «для всех эндпоинтов»; для **healthcheck** оставлен `GET /health` без ключа (удобно для Docker/Kubernetes).

## Соответствие ТЗ

| Требование | Реализация |
|------------|------------|
| Сущность Payment (сумма, валюта RUB/USD/EUR, описание, metadata JSON, статусы, idempotency, webhook, даты) | `db/models/payment.py`, `schemas/payment.py`, enum валют/статусов |
| `POST /api/v1/payments` + `Idempotency-Key`, тело, **202** | `api/v1/payments.py` |
| `GET /api/v1/payments/{id}` | `api/v1/payments.py` |
| Событие в очередь **`payments.new`** | публикация из outbox + `core/messaging.py` |
| Один consumer: очередь → эмуляция 2–5 с, 90/10 → БД → webhook → retry | `worker/consumer.py` |
| **Outbox** | таблица `outbox`, запись в одной транзакции с платежом, цикл в `main.py` + `services/outbox_publisher.py` |
| **Idempotency** | `payment_service.create_payment` |
| **DLQ** после 3 попыток обработки с backoff | `payments.new.dlq`, `_process_with_retries` |
| **Retry webhook** (3 попытки, паузы 1 с и 2 с) | `_send_webhook` |
| **X-API-Key** | `core/security.py`, dependency на роутере платежей |
| Стек: FastAPI, Pydantic v2, SQLAlchemy 2 async, Postgres, RabbitMQ (FastStream), Alembic, Docker Compose | `requirements.txt`, `docker-compose.yaml` |
| Миграции `payments` + `outbox` | `migrations/versions/001_initial_schema.py` |
| README с запуском и примерами | этот файл |

## Создание платежа

Обязательные заголовки: `X-API-Key`, `Idempotency-Key`.

```bash
curl -sS -X POST "http://localhost:8000/api/v1/payments" \
  -H "X-API-Key: supersecretkey" \
  -H "Idempotency-Key: demo-1" \
  -H "Content-Type: application/json" \
  -d '{
    "amount": "10.50",
    "currency": "RUB",
    "description": "Test order",
    "metadata": {"order_id": "42"},
    "webhook_url": "https://httpbin.org/post"
  }'
```

Ответ **202**: `payment_id`, `status` (`pending`), `created_at`.

Повтор того же `Idempotency-Key` с тем же телом возвращает тот же платёж (идемпотентность), новая запись в БД не создаётся.

## Получение платежа

```bash
curl -sS "http://localhost:8000/api/v1/payments/<payment_id>" \
  -H "X-API-Key: supersecretkey"
```

## Очереди RabbitMQ

Топология (exchange **`payments`**, очереди **`payments.new`**, **`payments.new.test`** (копия привязки для интеграционных тестов) и **`payments.new.dlq`**) задаётся **файлом** `rabbitmq/definitions.json` и подхватывается брокером при старте (`rabbitmq/rabbitmq.conf`, volume в `docker-compose.yaml`). Приложение и consumer только **подключаются** к уже существующим объектам (`declare=False` в `core/messaging.py`).

- Сообщения о новом платеже: **outbox** публикует в exchange **`payments`** с routing key **`payments.new`** (`services/outbox_publisher.py`) — сообщение попадает в **`payments.new`** (consumer) и в **`payments.new.test`** (тесты читают отсюда, чтобы не конкурировать с consumer за `basic.get`).
- После **трёх** неудачных попыток обработки (паузы 1 с, 2 с) сообщение уходит в очередь **`payments.new.dlq`** (публикация в default exchange с routing key имени очереди).

Имена по умолчанию совпадают с `core/config.py` (`payments_exchange`, `payments_routing_key`, `payments_dlq_queue`, `payments_test_queue`); при смене — обновите и `definitions.json`, и настройки.

Управление и мониторинг: http://localhost:15672 (guest / guest).

## Outbox

Создание платежа и запись в таблицу `outbox` выполняются в одной транзакции. Отдельный цикл в процессе API читает неотправленные строки outbox, публикует их в RabbitMQ и выставляет `published_at`.

## Интеграционные тесты

Тесты в `tests/services/` (**app** и **consumer**); pytest выполняется **только** в одноразовом контейнере сервиса **`app`** (зависимости из `requirements.txt` уже в образе, код монтируется в `/app`).

Поднимите инфраструктуру (PostgreSQL, RabbitMQ, миграции). Достаточно держать стек запущенным в фоне:

```bash
docker compose up -d
```

Команда `docker compose run --rm app …` сама дождётся **healthy** Postgres/Rabbit и завершённого сервиса **`migration`**, затем запустит переданную команду в том же compose-проекте (хосты из `.env`, например `postgres` и `rabbitmq`, резолвятся внутри сети compose).

Запуск тестов (примеры из корня репозитория):

```bash
docker compose run --rm app pytest tests/services
```

Для запуска с выводом в терминал использовать -s.

```bash
docker compose run --rm app pytest tests/services/app/test_payments_integration.py -s
```

Покрытие (**pytest-cov**, настройки в `pytest.ini` и `.coveragerc`, отчёт в `htmlcov/` внутри volume проекта):

```bash
docker compose run --rm app pytest tests/services -v --cov-report=term-missing
```

Фикстуры в `tests/fixtures/` (**async**, `pytest-asyncio`, **`asyncio_mode = strict`** в `pytest.ini`), корневой `conftest.py` подключает их через `pytest_plugins`. У async-тестов — **`@pytest.mark.asyncio`**. Фикстура **`client`** оборачивает приложение в **`asgi_lifespan.LifespanManager`**, чтобы отработал ASGI **lifespan** (RabbitMQ и цикл outbox в `main.py`): у **`httpx.ASGITransport`** по умолчанию lifespan не вызывается.

## Pylint

Конфигурация в `.pylintrc`. Пример (JUnit в `pylint.xml` и цветной вывод) — тоже через **`app`**:

```bash
docker compose run --rm app pylint --verbose --recursive=y \
  --output-format=pylint_junit.JUnitReporter:pylint.xml,colorized \
  api core db main.py models schemas services worker
```

## Health

`GET http://localhost:8000/health` — без API-ключа.
