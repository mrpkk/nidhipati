"""Возврат по шагам: незаплаченный, без причины, без доказательства, успех, повтор.

03.12.2026: успех и терминальность проверялись, а отказы `not_paid`, `reason_required` и
`evidence_required` — нет. Это те вопросы, которые всплывают в споре: «почему не вернули».
"""
from __future__ import annotations

import json

import pytest

ADMIN = {"X-Nidhipati-Admin": "s3cret-admin"}


@pytest.fixture()
def api(tmp_path, monkeypatch):
    from nidhipati_proof.payment_hub import web as payweb

    monkeypatch.setenv("NIDHIPATI_PAYMENT_DB", str(tmp_path / "pay.db"))
    monkeypatch.setenv("NIDHIPATI_PAYOUT_ADDRESS", "0x" + "ab" * 20)
    monkeypatch.setenv("NIDHIPATI_ADMIN_TOKEN", "s3cret-admin")
    payweb._STORE = None  # type: ignore[attr-defined]

    def call(method: str, url: str, payload: dict | None = None, headers: dict | None = None):
        body = json.dumps(payload).encode() if payload is not None else None
        base = {"Content-Type": "application/json", **(headers or {})}
        return payweb.handle_pay_request(method, url, base, body)

    def make(order_id: str, status: str = "awaiting_payment") -> None:
        code, order, _ = call("POST", "/pay/create", {
            "order_id": order_id, "amount_fiat": "19", "currency": "USD",
            "product_id": "crypto-mcp-month", "customer_email": "buyer@example.com"})
        assert code == 200, order
        if status != "awaiting_payment":
            payweb.get_store().update_status(order_id, status)

    return payweb, call, make


def test_unpaid_order_is_refused_with_not_paid(api):
    _, call, make = api
    make("ord-unpaid")
    code, body, _ = call("POST", "/pay/refund",
                      {"order_id": "ord-unpaid", "reason": "клиент передумал",
                       "refund_ref": "rf-1"}, ADMIN)
    assert code == 409 and body.get("error") == "not_paid", body


def test_reason_is_required(api):
    _, call, make = api
    make("ord-noreason", "paid")
    code, body, _ = call("POST", "/pay/refund",
                      {"order_id": "ord-noreason", "refund_ref": "rf-2"}, ADMIN)
    assert code == 400 and body.get("error") == "reason_required", body


def test_evidence_is_required_for_both_rails(api):
    _, call, make = api
    make("ord-noevidence", "paid")
    code, body, _ = call("POST", "/pay/refund",
                      {"order_id": "ord-noevidence", "reason": "просрочка 5 дней"}, ADMIN)
    assert code == 400 and body.get("error") == "evidence_required", body


def test_card_refund_records_provider_reference(api):
    _, call, make = api
    make("ord-card", "paid")
    code, body, _ = call("POST", "/pay/refund",
                      {"order_id": "ord-card", "reason": "просрочка 5 дней",
                       "refund_ref": "paygate-rf-77"}, ADMIN)
    assert code == 200 and body["order"]["status"] == "refunded", body
    assert body["order"]["meta"].get("refund_ref") == "paygate-rf-77"


def test_usdc_refund_records_tx_hash_and_stays_refunded(api):
    _, call, make = api
    make("ord-usdc", "paid")
    code, body, _ = call("POST", "/pay/refund",
                      {"order_id": "ord-usdc", "reason": "просрочка 5 дней",
                       "tx_hash": "0x" + "cd" * 32}, ADMIN)
    assert code == 200 and body["order"]["meta"].get("refund_tx_hash") == "0x" + "cd" * 32
    again = call("POST", "/pay/refund",
                 {"order_id": "ord-usdc", "reason": "повтор", "tx_hash": "0x" + "cd" * 32}, ADMIN)
    assert again[0] == 200 and again[1].get("duplicate") is True
    assert again[1]["order"]["status"] == "refunded"
