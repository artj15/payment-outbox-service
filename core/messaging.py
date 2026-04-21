from faststream.rabbit import ExchangeType, RabbitExchange, RabbitQueue

from core.config import get_settings


def payments_exchange() -> RabbitExchange:
    """Топология объявляется в RabbitMQ из rabbitmq/definitions.json (declare=False)."""
    settings = get_settings()
    return RabbitExchange(
        settings.payments_exchange,
        type=ExchangeType.DIRECT,
        durable=True,
        declare=False,
    )


def payments_new_queue() -> RabbitQueue:
    settings = get_settings()
    return RabbitQueue(
        settings.payments_routing_key,
        durable=True,
        declare=False,
    )


def payments_dlq_queue() -> RabbitQueue:
    settings = get_settings()
    return RabbitQueue(
        settings.payments_dlq_queue,
        durable=True,
        declare=False,
    )
