from collections.abc import AsyncIterator

import pytest_asyncio
from asgi_lifespan import LifespanManager
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from core.config import Settings
from services.main import create_app


@pytest_asyncio.fixture
async def application(integration_stack: None) -> AsyncIterator[FastAPI]:
    yield create_app()


@pytest_asyncio.fixture
async def client(application: FastAPI) -> AsyncIterator[AsyncClient]:
    async with LifespanManager(application):
        async with AsyncClient(
                transport=ASGITransport(app=application),
                base_url="http://test",
        ) as ac:
            yield ac


@pytest_asyncio.fixture
async def api_headers(settings: Settings) -> dict[str, str]:
    return {
        "X-API-Key": settings.api_key,
        "Content-Type": "application/json",
    }
