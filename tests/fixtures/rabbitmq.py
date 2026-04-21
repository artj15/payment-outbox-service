import json
from collections.abc import AsyncIterator
from typing import Any

import aio_pika
import pytest_asyncio
from aio_pika import Message
from aio_pika.abc import AbstractChannel, AbstractConnection

from core.config import Settings


class RabbitIntegrationHelper:
    """Публикация в exchange payments; чтение из **payments.new.test** (тот же rk, consumer не забирает)."""

    def __init__(self, connection: AbstractConnection) -> None:
        self._connection = connection
        self._amqp_channel: AbstractChannel | None = None

    async def _get_channel(self) -> AbstractChannel:
        if self._amqp_channel is None or self._amqp_channel.is_closed:
            self._amqp_channel = await self._connection.channel()
        return self._amqp_channel

    async def aclose(self) -> None:
        if self._amqp_channel is not None and not self._amqp_channel.is_closed:
            await self._amqp_channel.close()
        self._amqp_channel = None

    async def publish_json_to_payments(self, settings: Settings, payload: dict[str, Any]) -> None:
        channel = await self._get_channel()
        exchange = await channel.declare_exchange(
            settings.payments_exchange,
            aio_pika.ExchangeType.DIRECT,
            durable=True,
            passive=True,
        )
        await exchange.publish(
            Message(
                body=json.dumps(payload).encode("utf-8"),
                content_type="application/json",
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            ),
            routing_key=settings.payments_routing_key,
        )

    async def consume_json_from_payments_new(
        self,
        settings: Settings,
        *,
        timeout: float = 10.0,
    ) -> dict[str, Any]:
        channel = await self._get_channel()
        queue = await channel.declare_queue(settings.payments_test_queue, passive=True)
        msg = await queue.get(fail=False, timeout=timeout)
        if msg is None:
            raise AssertionError(
                f"нет сообщения в очереди {settings.payments_test_queue} за {timeout}s",
            )
        await msg.ack()
        return json.loads(msg.body.decode("utf-8"))


@pytest_asyncio.fixture
async def rabbit_integration(settings: Settings) -> AsyncIterator[RabbitIntegrationHelper]:
    connection = await aio_pika.connect(settings.rabbit_url)
    helper = RabbitIntegrationHelper(connection)
    try:
        yield helper
    finally:
        await helper.aclose()
        await connection.close()
