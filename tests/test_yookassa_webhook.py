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


def _post(monkeypatch, body: bytes | None = None, secret: str | None = "s3", fetcher=None):
    body = body or _body()
    monkeypatch.setenv("YOOKASSA_SHOP_ID", "shop-1")
    if secret is None:
        monkeypatch.delenv("YOOKASSA_SECRET", raising=False)
        monkeypatch.delenv("YOOKASSA_SECRET_KEY", raising=False)
        monkeypatch.delenv("YOOKASSA_SHOP_ID", raising=False)
    else:
        monkeypatch.setenv("YOOKASSA_SECRET", secret)
    if fetcher is None:
        fetcher = lambda url, auth: (200, '{"status": "succeeded"}')  # noqa: E731
    return web.handle_pay_request("POST", "/pay/yookassa/webhook",
                                  {"content-type": "application/json"}, body,
                                  fetcher=fetcher)


def test_without_secret_it_says_not_configured(monkeypatch):
    status, body, _ = _post(monkeypatch, secret=None)
    assert status == 503 and body["error"] == "yookassa_not_configured"


def test_succeeded_event_is_accepted(monkeypatch):
    status, body, _ = _post(monkeypatch, body=_body())
    assert status == 200 and body["event"] == "payment.succeeded"


def test_repeat_is_idempotent(monkeypatch):
    monkeypatch.setenv("YOOKASSA_SECRET", "s3")
    monkeypatch.setenv("YOOKASSA_SHOP_ID", "shop-1")
    body = _body()
    ok = lambda url, auth: (200, '{"status": "succeeded"}')  # noqa: E731
    first = web.handle_pay_request("POST", "/pay/yookassa/webhook", {}, body, fetcher=ok)
    second = web.handle_pay_request("POST", "/pay/yookassa/webhook", {}, body, fetcher=ok)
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


def test_unverified_payment_is_not_counted(monkeypatch):
    """ЮKassa не подписывает уведомления: без подтверждения статуса оплату не засчитываем."""
    status, body, _ = _post(monkeypatch, fetcher=lambda url, auth: (200, '{"status": "pending"}'))
    assert status == 502 and body["code"] == "PAYMENT_NOT_VERIFIED"
    assert "pending" in body["detail"]


def test_api_unreachable_is_not_a_payment(monkeypatch):
    status, body, _ = _post(monkeypatch, fetcher=lambda url, auth: (0, ""))
    assert status == 502 and body["code"] == "PAYMENT_NOT_VERIFIED"


def test_fake_payment_id_from_api_is_not_counted(monkeypatch):
    status, body, _ = _post(monkeypatch, fetcher=lambda url, auth: (404, ""))
    assert status == 502 and "api_status:404" in body["detail"]


def test_verified_payment_is_accepted(monkeypatch):
    status, body, _ = _post(monkeypatch, body=_body(),
                            fetcher=lambda url, auth: (200, '{"status": "succeeded"}'))
    assert status == 200 and body["event"] == "payment.succeeded"
