from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from core.config import get_settings


class _DbRuntime:
    engine: AsyncEngine | None = None
    session_factory: async_sessionmaker[AsyncSession] | None = None


_runtime = _DbRuntime()


def reset_db_runtime() -> None:
    """Сброс кэша движка и фабрики сессий (например, между pytest-тестами)."""
    _runtime.engine = None
    _runtime.session_factory = None


def get_engine() -> AsyncEngine:
    if _runtime.engine is None:
        _runtime.engine = create_async_engine(
            get_settings().database_url,
            echo=False,
            pool_size=10,
            max_overflow=20,
        )
    return _runtime.engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    if _runtime.session_factory is None:
        _runtime.session_factory = async_sessionmaker(
            get_engine(),
            expire_on_commit=False,
            autoflush=False,
        )
    return _runtime.session_factory


async def get_db_session() -> AsyncIterator[AsyncSession]:
    async with get_session_factory()() as session:
        yield session
