"""Приём уведомлений ЮKassa: без секрета — честное «не настроено», с секретом — идемпотентно.

30.11.2026: у Robokassa приём был, у ЮKassa — ни строчки, хотя рекомендуем именно её.
"""
from __future__ import annotations

import json
import uuid

from nidhipati_proof.payment_hub import web


def _body(payment_id: str | None = None) -> bytes:
    """Уникальный payment_id: событие пишется в настоящий store, и повторный прогон его видит."""
    return json.dumps({"type": "notification", "event": "payment.succeeded",
                       "object": {"id": payment_id or f"pay_{uuid.uuid4().hex[:10]}",
                                  "status": "succeeded",
                                  "amount": {"value": "19.00", "currency": "USD"},
                                  "metadata": {"order_id": "ORD-1"}}}).encode()


BODY = _body("pay_123")


def _post(monkeypatch, body: bytes | None = None, secret: str | None = "s3"):
    body = body or _body()
    if secret is None:
        monkeypatch.delenv("YOOKASSA_SECRET", raising=False)
        monkeypatch.delenv("YOOKASSA_SECRET_KEY", raising=False)
    else:
        monkeypatch.setenv("YOOKASSA_SECRET", secret)
    return web.handle_pay_request("POST", "/pay/yookassa/webhook",
                                  {"content-type": "application/json"}, body)


def test_without_secret_it_says_not_configured(monkeypatch):
    status, body, _ = _post(monkeypatch, secret=None)
    assert status == 503 and body["error"] == "yookassa_not_configured"


def test_succeeded_event_is_accepted(monkeypatch):
    status, body, _ = _post(monkeypatch, body=_body())
    assert status == 200 and body["event"] == "payment.succeeded"


def test_repeat_is_idempotent(monkeypatch):
    monkeypatch.setenv("YOOKASSA_SECRET", "s3")
    body = _body()
    first = web.handle_pay_request("POST", "/pay/yookassa/webhook", {}, body)
    second = web.handle_pay_request("POST", "/pay/yookassa/webhook", {}, body)
    assert first[1]["first_time"] is True
    assert second[1]["first_time"] is False, "повтор не должен создавать второе событие"


def test_unknown_event_is_acknowledged_not_retried(monkeypatch):
    monkeypatch.setenv("YOOKASSA_SECRET", "s3")
    body = json.dumps({"event": "refund.succeeded", "object": {"id": "rf_1"}}).encode()
    status, payload, _ = web.handle_pay_request("POST", "/pay/yookassa/webhook", {}, body)
    assert status == 200 and payload["ignored"] == "refund.succeeded"


def test_missing_payment_id_is_400(monkeypatch):
    monkeypatch.setenv("YOOKASSA_SECRET", "s3")
    status, body, _ = web.handle_pay_request("POST", "/pay/yookassa/webhook", {},
                                             json.dumps({"event": "payment.succeeded"}).encode())
    assert status == 400 and body["error"] == "missing_payment_id"


def test_get_is_rejected(monkeypatch):
    monkeypatch.setenv("YOOKASSA_SECRET", "s3")
    status, body, _ = web.handle_pay_request("GET", "/pay/yookassa/webhook", {}, None)
    assert status == 405
