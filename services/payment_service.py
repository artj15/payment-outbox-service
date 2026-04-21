import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models.outbox import Outbox
from db.models.payment import Payment
from models.enums import PaymentStatus
from schemas.payment import PaymentCreateRequest


async def get_payment_by_id(session: AsyncSession, payment_id: uuid.UUID) -> Payment | None:
    result = await session.execute(select(Payment).where(Payment.id == payment_id))
    return result.scalar_one_or_none()


async def get_payment_by_idempotency_key(
        session: AsyncSession,
        idempotency_key: str,
) -> Payment | None:
    result = await session.execute(
        select(Payment).where(Payment.idempotency_key == idempotency_key),
    )
    return result.scalar_one_or_none()


async def create_payment(
        session: AsyncSession,
        idempotency_key: str,
        body: PaymentCreateRequest,
) -> Payment:
    existing = await get_payment_by_idempotency_key(session, idempotency_key)
    if existing:
        return existing

    payment = Payment(
        amount=body.amount,
        currency=body.currency.value,
        description=body.description,
        extra=body.metadata,
        status=PaymentStatus.pending,
        idempotency_key=idempotency_key,
        webhook_url=str(body.webhook_url),
    )
    session.add(payment)
    await session.flush()

    outbox = Outbox(
        payment_id=payment.id,
        payload={
            "event": "payments.new",
            "payment_id": str(payment.id),
        },
    )
    session.add(outbox)
    await session.flush()
    return payment
