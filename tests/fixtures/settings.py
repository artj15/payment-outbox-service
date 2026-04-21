import pytest_asyncio

from core.config import Settings, get_settings


@pytest_asyncio.fixture
async def settings(integration_stack: None) -> Settings:
    return get_settings()
