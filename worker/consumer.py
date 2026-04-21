import asyncio
import logging
import random
import uuid

import httpx
from faststream import FastStream
from faststream.rabbit import RabbitBroker
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.datetime_utils import utcnow
from core.messaging import payments_exchange, payments_new_queue
from db.database import get_session_factory
from db.models.payment import Payment
from models.enums import PaymentStatus

logger = logging.getLogger(__name__)

broker = RabbitBroker(get_settings().rabbit_url)
app = FastStream(broker)


async def _send_webhook(payment: Payment, status: PaymentStatus) -> None:
    payload = {
        "payment_id": str(payment.id),
        "status": status.value,
        "amount": str(payment.amount),
        "currency": payment.currency,
        "description": payment.description,
        "metadata": payment.extra,
        "processed_at": payment.processed_at.isoformat() if payment.processed_at else None,
    }
    delays_sec = (1, 2)
    async with httpx.AsyncClient(timeout=30.0) as client:
        for attempt in range(3):
            if attempt > 0:
                await asyncio.sleep(delays_sec[attempt - 1])
            try:
                response = await client.post(payment.webhook_url, json=payload)
                if response.is_success:
                    logger.info("Webhook delivered for payment %s", payment.id)
                    return
                logger.warning(
                    "Webhook non-success %s for payment %s",
                    response.status_code,
                    payment.id,
                )
            except httpx.HTTPError:
                logger.warning("Webhook HTTP error for payment %s", payment.id, exc_info=True)
    logger.error("Webhook failed after retries for payment %s webhook_url %s", payment.id, payment.webhook_url)


async def _load_payment(session: AsyncSession, payment_id: uuid.UUID) -> Payment | None:
    result = await session.execute(select(Payment).where(Payment.id == payment_id))
    return result.scalar_one_or_none()


async def _process_payment_message_body(msg: dict, *, simulate: bool) -> None:
    raw_id = msg.get("payment_id")
    if not raw_id:
        logger.error("Invalid message without payment_id: %s", msg)
        return
    payment_id = uuid.UUID(str(raw_id))

    if simulate:
        await asyncio.sleep(random.uniform(2.0, 5.0))
    terminal_status = PaymentStatus.succeeded if random.random() < 0.9 else PaymentStatus.failed

    factory = get_session_factory()
    async with factory() as session:
        async with session.begin():
            payment = await session.get(Payment, payment_id, with_for_update=True)
            if payment is None:
                logger.error("Payment %s not found", payment_id)
                return
            if payment.status != PaymentStatus.pending:
                logger.info("Skip already processed payment %s", payment_id)
                return
            payment.status = terminal_status
            payment.processed_at = utcnow()

    async with factory() as read_session:
        payment = await _load_payment(read_session, payment_id)
        if payment is None:
            return
        await _send_webhook(payment, terminal_status)


async def _process_with_retries(msg: dict) -> None:
    last_error: Exception | None = None
    for attempt in range(3):
        if attempt > 0:
            await asyncio.sleep(2 ** (attempt - 1))
        try:
            await _process_payment_message_body(msg, simulate=attempt == 0)
            return
        except Exception as exc:
            last_error = exc
            logger.exception("Payment processing attempt %s failed", attempt + 1)

    settings = get_settings()
    dlq_body = {
        "original": msg,
        "error": repr(last_error) if last_error else "unknown",
    }
    await broker.publish(dlq_body, routing_key=settings.payments_dlq_queue, persist=True)
    logger.error("Message sent to DLQ after retries: %s", dlq_body)


@broker.subscriber(
    payments_new_queue(),
    payments_exchange(),
)
async def handle_payment_event(msg: dict) -> None:
    await _process_with_retries(msg)
