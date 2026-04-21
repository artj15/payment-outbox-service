import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import Settings, get_settings
from core.datetime_utils import utcnow
from core.messaging import payments_exchange
from db.database import get_session_factory
from db.models.outbox import Outbox

logger = logging.getLogger(__name__)


async def publish_pending_outbox_rows(
        session: AsyncSession,
        settings: Settings,
        broker,
) -> int:
    stmt = (
        select(Outbox)
        .where(Outbox.published_at.is_(None))
        .order_by(Outbox.created_at)
        .limit(50)
        .with_for_update(skip_locked=True)
    )
    result = await session.execute(stmt)
    rows = list(result.scalars().all())
    if not rows:
        return 0

    for row in rows:
        await broker.publish(
            row.payload,
            routing_key=settings.payments_routing_key,
            exchange=payments_exchange(),
            persist=True,
        )
        row.published_at = utcnow()
        logger.info("Published outbox row %s for payment %s", row.id, row.payment_id)

    return len(rows)


async def outbox_publisher_loop(broker) -> None:
    settings = get_settings()
    factory = get_session_factory()
    while True:
        try:
            async with factory() as session:
                async with session.begin():
                    await publish_pending_outbox_rows(session, settings, broker)
        except Exception:
            logger.exception("Outbox publisher iteration failed")
        await asyncio.sleep(settings.outbox_poll_interval_sec)
