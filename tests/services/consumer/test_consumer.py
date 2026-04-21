"""Consumer: webhook через monkeypatch (httpx.AsyncClient), DLQ при ошибках."""

from __future__ import annotations

import uuid
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.config import Settings
from db.database import get_session_factory
from db.models.payment import Payment
from models.enums import PaymentStatus


async def _noop_sleep(_delay: float = 0) -> None:
    return None


async def _insert_pending_payment() -> uuid.UUID:
    factory = get_session_factory()
    async with factory() as session:
        async with session.begin():
            p = Payment(
                amount=Decimal("3.00"),
                currency="RUB",
                description="t",
                extra={"x": 1},
                status=PaymentStatus.pending,
                idempotency_key=f"cons-{uuid.uuid4()}",
                webhook_url="https://example.com/webhook",
            )
            session.add(p)
            await session.flush()
            return p.id


def _fake_httpx_client(inner: MagicMock) -> MagicMock:
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=inner)
    ctx.__aexit__ = AsyncMock(return_value=None)
    return ctx


@pytest.mark.asyncio
async def test_process_payment_failed_status_and_webhook_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    """10% ветка шлюза: failed + webhook (подмена httpx.AsyncClient)."""
    from worker import consumer as wc

    inner = MagicMock()
    inner.post = AsyncMock(return_value=MagicMock(is_success=True))
    ctx = _fake_httpx_client(inner)

    monkeypatch.setattr(wc.httpx, "AsyncClient", lambda *a, **k: ctx)
    monkeypatch.setattr(wc.random, "random", lambda: 0.95)
    monkeypatch.setattr(wc.asyncio, "sleep", _noop_sleep)

    pid = await _insert_pending_payment()
    await wc._process_payment_message_body(
        {"payment_id": str(pid)},
        simulate=False,
    )

    factory = get_session_factory()
    async with factory() as session:
        p2 = await session.get(Payment, pid)
        assert p2 is not None
        assert p2.status == PaymentStatus.failed
        assert p2.processed_at is not None
    inner.post.assert_awaited_once()


@pytest.mark.asyncio
async def test_process_payment_updates_db_and_webhook_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    from worker import consumer as wc

    inner = MagicMock()
    inner.post = AsyncMock(
        side_effect=[
            MagicMock(is_success=False),
            MagicMock(is_success=False),
            MagicMock(is_success=True),
        ],
    )
    ctx = _fake_httpx_client(inner)

    monkeypatch.setattr(wc.httpx, "AsyncClient", lambda *a, **k: ctx)
    monkeypatch.setattr(wc.random, "random", lambda: 0.05)
    monkeypatch.setattr(wc.asyncio, "sleep", _noop_sleep)

    pid = await _insert_pending_payment()
    await wc._process_payment_message_body(
        {"payment_id": str(pid)},
        simulate=False,
    )

    factory = get_session_factory()
    async with factory() as session:
        p2 = await session.get(Payment, pid)
        assert p2 is not None
        assert p2.status == PaymentStatus.succeeded
        assert p2.processed_at is not None
    assert inner.post.await_count == 3


@pytest.mark.asyncio
async def test_process_payment_skips_non_pending(monkeypatch: pytest.MonkeyPatch) -> None:
    from worker import consumer as wc

    send = AsyncMock()
    monkeypatch.setattr(wc, "_send_webhook", send)

    factory = get_session_factory()
    async with factory() as session:
        async with session.begin():
            p = Payment(
                amount=Decimal("1.00"),
                currency="USD",
                description=None,
                extra=None,
                status=PaymentStatus.succeeded,
                idempotency_key=f"skip-{uuid.uuid4()}",
                webhook_url="https://example.com/h",
            )
            session.add(p)
            await session.flush()
            pid = p.id

    await wc._process_payment_message_body(
        {"payment_id": str(pid)},
        simulate=False,
    )
    send.assert_not_awaited()


@pytest.mark.asyncio
async def test_dlq_after_three_processing_failures(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
) -> None:
    from worker import consumer as wc

    mock_broker = MagicMock()
    mock_broker.publish = AsyncMock()
    monkeypatch.setattr(wc, "broker", mock_broker)
    monkeypatch.setattr(
        wc,
        "_process_payment_message_body",
        AsyncMock(side_effect=RuntimeError("db")),
    )
    monkeypatch.setattr(wc.asyncio, "sleep", _noop_sleep)

    await wc._process_with_retries({"payment_id": str(uuid.uuid4())})

    mock_broker.publish.assert_awaited_once()
    _args, kwargs = mock_broker.publish.await_args
    assert kwargs.get("routing_key") == settings.payments_dlq_queue
    body = _args[0]
    assert "original" in body and "error" in body
