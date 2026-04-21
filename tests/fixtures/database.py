from collections.abc import AsyncIterator

import asyncpg
import pytest_asyncio

from core.config import Settings
from tests.fixtures.integration import purge_rabbit_queues, reset_app_state, truncate_payments


@pytest_asyncio.fixture
async def db_connection(settings: Settings) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        user=settings.postgres_user,
        password=settings.postgres_password,
        database=settings.postgres_db,
    )
    try:
        yield conn
    finally:
        await conn.close()


@pytest_asyncio.fixture(autouse=True)
async def clean_between_tests(
    integration_stack: None,
    db_connection: asyncpg.Connection,
) -> AsyncIterator[None]:
    await truncate_payments(db_connection)
    await purge_rabbit_queues()
    reset_app_state()
    yield
    await truncate_payments(db_connection)
    await purge_rabbit_queues()
    reset_app_state()
