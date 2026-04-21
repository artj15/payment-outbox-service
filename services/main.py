import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from api.v1.router import api_router
from core.config import get_settings
from db.database import get_engine
from services.outbox_publisher import outbox_publisher_loop

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(main_app: FastAPI):
    get_engine()

    from faststream.rabbit import RabbitBroker

    settings = get_settings()
    broker = RabbitBroker(settings.rabbit_url)
    await broker.start()

    task = asyncio.create_task(outbox_publisher_loop(broker))
    main_app.state.rabbit_broker = broker
    main_app.state.outbox_task = task

    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        await broker.stop()


def create_app() -> FastAPI:
    app = FastAPI(title="Payments processing service", lifespan=lifespan)

    app.include_router(api_router, prefix="/api/v1")
    return app
