import uuid
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.config import Settings
from db.database import get_session_factory
from db.models.outbox import Outbox
from db.models.payment import Payment
from models.enums import PaymentStatus
from services.outbox_publisher import publish_pending_outbox_rows


@pytest.mark.asyncio
async def test_publish_pending_outbox_publishes_via_mock_broker(
        settings: Settings) -> None:
    mock_broker = MagicMock()
    mock_broker.publish = AsyncMock()

    factory = get_session_factory()
    async with factory() as session:
        async with session.begin():
            p = Payment(
                amount=Decimal("1.00"),
                currency="RUB",
                description=None,
                extra=None,
                status=PaymentStatus.pending,
                idempotency_key=f"outbox-{uuid.uuid4()}",
                webhook_url="https://example.com/hook",
            )
            session.add(p)
            await session.flush()
            ob = Outbox(
                payment_id=p.id,
                payload={"event": "payments.new", "payment_id": str(p.id)},
            )
            session.add(ob)
            await session.flush()
            n = await publish_pending_outbox_rows(session, settings, mock_broker)
            assert n == 1
            assert ob.published_at is not None

    mock_broker.publish.assert_awaited_once()
    _args, kwargs = mock_broker.publish.await_args
    assert kwargs.get("routing_key") == settings.payments_routing_key
    assert kwargs.get("exchange") is not None
    assert kwargs.get("persist") is True


@pytest.mark.asyncio
async def test_publish_pending_outbox_no_rows(settings: Settings) -> None:
    mock_broker = MagicMock()
    mock_broker.publish = AsyncMock()

    factory = get_session_factory()
    async with factory() as session:
        async with session.begin():
            n = await publish_pending_outbox_rows(session, settings, mock_broker)
            assert n == 0

    mock_broker.publish.assert_not_called()
