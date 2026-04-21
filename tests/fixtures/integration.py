"""
Инфраструктура из docker-compose (postgres, rabbitmq).

Перед тестами: `docker compose up -d` — в том числе сервис **migration** применяет
миграции. Pytest не запускает Alembic сам.

Подключение к PostgreSQL — фикстура **`db_connection`** в `tests.fixtures.database`.
"""

from __future__ import annotations

import os

import aio_pika
import asyncpg
import pytest


@pytest.fixture(scope="session", autouse=True)
def integration_stack() -> None:
    """Env для подключения к уже поднятым сервисам (схема БД — из compose).

    Синхронная session-фикстура: async-вариант без await создавал отдельный
    session event loop в pytest-asyncio и ломал asyncpg / aio_pika на другом цикле.
    """
    os.environ.setdefault("POSTGRES_HOST", "localhost")
    os.environ.setdefault("POSTGRES_PORT", "5432")
    os.environ.setdefault("POSTGRES_DB", "payments")
    os.environ.setdefault("POSTGRES_USER", "postgres")
    os.environ.setdefault("POSTGRES_PASSWORD", "postgres")
    os.environ.setdefault("RABBIT_URL", "amqp://guest:guest@localhost:5672/")
    os.environ.setdefault("OUTBOX_POLL_INTERVAL_SEC", "0.15")

    reset_app_state()


def reset_app_state() -> None:
    import core.config as core_config
    from db.database import reset_db_runtime

    core_config.get_settings.cache_clear()
    reset_db_runtime()


async def truncate_payments(conn: asyncpg.Connection) -> None:
    await conn.execute("TRUNCATE TABLE payments RESTART IDENTITY CASCADE")


async def purge_rabbit_queues() -> None:
    try:
        conn = await aio_pika.connect_robust(os.environ["RABBIT_URL"])
    except Exception:
        return
    try:
        ch = await conn.channel()
        for name in ("payments.new", "payments.new.test", "payments.new.dlq"):
            try:
                await ch.queue_purge(name)
            except Exception:
                pass
    finally:
        await conn.close()
