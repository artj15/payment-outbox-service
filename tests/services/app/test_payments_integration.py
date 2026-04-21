import asyncio
import json
import time
import uuid

import asyncpg
import pytest
from httpx import AsyncClient

from core.config import Settings


@pytest.mark.asyncio
async def test_health_no_auth_required(client: AsyncClient) -> None:
    request = await client.get("/api/v1/health")
    assert request.status_code == 200
    assert request.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_payments_require_api_key(client: AsyncClient) -> None:
    request = await client.post(
        "/api/v1/payments",
        json={
            "amount": "1.00",
            "currency": "RUB",
            "webhook_url": "https://example.com/hook",
        },
        headers={"Idempotency-Key": "k1"},
    )
    assert request.status_code == 401


@pytest.mark.asyncio
async def test_create_get_payment_flow(
        client: AsyncClient,
        api_headers: dict[str, str],
) -> None:
    headers = {**api_headers, "Idempotency-Key": f"idem-{uuid.uuid4()}"}
    body = {
        "amount": "99.99",
        "currency": "USD",
        "description": "integration",
        "metadata": {"k": "v"},
        "webhook_url": "https://example.com/post",
    }
    request = await client.post("/api/v1/payments", json=body, headers=headers)
    assert request.status_code == 202
    data = request.json()
    assert data["status"] == "pending"
    pid = data["payment_id"]
    assert data["created_at"]

    g = await client.get(f"/api/v1/payments/{pid}", headers=api_headers)
    assert g.status_code == 200
    detail = g.json()
    assert detail["payment_id"] == pid
    assert detail["amount"] == "99.99"
    assert detail["currency"] == "USD"
    assert detail["status"] == "pending"
    assert detail["metadata"] == {"k": "v"}


@pytest.mark.asyncio
async def test_idempotency_returns_same_payment(
        client: AsyncClient,
        api_headers: dict[str, str],
) -> None:
    key = f"idem-{uuid.uuid4()}"
    headers = {**api_headers, "Idempotency-Key": key}
    body = {
        "amount": "10.00",
        "currency": "EUR",
        "webhook_url": "https://example.com/hook",
    }
    r1 = await client.post("/api/v1/payments", json=body, headers=headers)
    r2 = await client.post("/api/v1/payments", json=body, headers=headers)
    assert r1.status_code == 202 and r2.status_code == 202
    assert r1.json()["payment_id"] == r2.json()["payment_id"]


@pytest.mark.asyncio
async def test_get_payment_404(client: AsyncClient, api_headers: dict[str, str]) -> None:
    request = await client.get(f"/api/v1/payments/{uuid.uuid4()}", headers=api_headers)
    assert request.status_code == 404


@pytest.mark.asyncio
async def test_idempotency_key_header_required(
        client: AsyncClient,
        api_headers: dict[str, str],
) -> None:
    """Без Idempotency-Key FastAPI отдаёт 422 (обязательный заголовок по ТЗ)."""
    request = await client.post(
        "/api/v1/payments",
        json={
            "amount": "1.00",
            "currency": "RUB",
            "webhook_url": "https://example.com/hook",
        },
        headers={k: v for k, v in api_headers.items() if k.lower() != "idempotency-key"},
    )
    assert request.status_code == 422


@pytest.mark.asyncio
async def test_idempotency_key_empty_returns_422(
        client: AsyncClient,
        api_headers: dict[str, str],
) -> None:
    headers = {**api_headers, "Idempotency-Key": "   "}
    request = await client.post(
        "/api/v1/payments",
        json={
            "amount": "1.00",
            "currency": "RUB",
            "webhook_url": "https://example.com/hook",
        },
        headers=headers,
    )
    assert request.status_code == 422


@pytest.mark.asyncio
async def test_create_payment_writes_outbox_row_unpublished(
        client: AsyncClient,
        api_headers: dict[str, str],
        db_connection: asyncpg.Connection,
) -> None:
    """Outbox: в одной транзакции с платежом; published_at пуст до фонового publisher."""
    headers = {**api_headers, "Idempotency-Key": f"idem-{uuid.uuid4()}"}
    request = await client.post(
        "/api/v1/payments",
        json={
            "amount": "7.00",
            "currency": "EUR",
            "webhook_url": "https://example.com/hook",
        },
        headers=headers,
    )
    assert request.status_code == 202
    pid = uuid.UUID(request.json()["payment_id"])

    row = await db_connection.fetchrow(
        "SELECT published_at, payload FROM outbox WHERE payment_id = $1",
        pid,
    )
    assert row is not None
    payload = row["payload"]
    data = json.loads(payload) if isinstance(payload, str) else payload
    assert data.get("payment_id") == str(pid)
    assert data.get("event") == "payments.new"
    assert row["published_at"] is None


@pytest.mark.asyncio
async def test_rabbitmq_publish_to_exchange_and_consume_from_queue(
        rabbit_integration,
        settings: Settings,
) -> None:
    """Фикстура публикует в exchange payments — сообщение попадает в очередь payments.new (bindings)."""
    sent = {"event": "integration.rabbit.roundtrip", "payment_id": str(uuid.uuid4())}
    await rabbit_integration.publish_json_to_payments(settings, sent)
    got = await rabbit_integration.consume_json_from_payments_new(settings, timeout=5.0)
    assert got == sent


@pytest.mark.asyncio
async def test_outbox_published_and_message_in_rabbit(
        client: AsyncClient,
        api_headers: dict[str, str],
        db_connection: asyncpg.Connection,
        settings: Settings,
        rabbit_integration,
) -> None:
    headers = {**api_headers, "Idempotency-Key": f"idem-{uuid.uuid4()}"}
    request = await client.post(
        "/api/v1/payments",
        json={
            "amount": "5.00",
            "currency": "RUB",
            "webhook_url": "https://example.com/hook",
        },
        headers=headers,
    )
    assert request.status_code == 202
    payment_id = request.json()["payment_id"]
    pid = uuid.UUID(payment_id)

    deadline = time.monotonic() + 15.0
    published = False
    while time.monotonic() < deadline:
        row = await db_connection.fetchrow(
            "SELECT published_at, payload FROM outbox WHERE payment_id = $1",
            pid,
        )
        if row is not None and row["published_at"] is not None:
            payload = row["payload"]
            if isinstance(payload, str):
                payload = json.loads(payload)
            assert payload.get("payment_id") == payment_id
            published = True
            break
        await asyncio.sleep(0.05)

    assert published, "outbox не получил published_at за отведённое время"

    body = await rabbit_integration.consume_json_from_payments_new(settings, timeout=10.0)
    assert body.get("payment_id") == payment_id
