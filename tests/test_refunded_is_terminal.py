"""Возвращённый заказ нельзя «оплатить» повторно — иначе запись о возврате стирается.

30.11.2026: `refunded` был обычным статусом, и повторное уведомление провайдера
(`payment.succeeded`, `Result URL`) переводило заказ обратно в `paid`. Провайдеры повторяют
уведомления штатно, поэтому возврат мог исчезнуть сам: деньги покупателю вернули, а база
и отчёт снова считали заказ оплаченным.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ADMIN = {"X-Nidhipati-Admin": "s3cret-admin"}


@pytest.fixture()
def api(tmp_path, monkeypatch):
    from nidhipati_proof.payment_hub import web as payweb

    monkeypatch.setenv("NIDHIPATI_PAYMENT_DB", str(tmp_path / "pay.db"))
    monkeypatch.setenv("NIDHIPATI_PAYOUT_ADDRESS", "0x" + "ab" * 20)
    monkeypatch.setenv("NIDHIPATI_ADMIN_TOKEN", "s3cret-admin")
    monkeypatch.setenv("YOOKASSA_SHOP_ID", "shop-1")
    monkeypatch.setenv("YOOKASSA_SECRET", "test-secret")
    payweb._STORE = None  # type: ignore[attr-defined]

    def call(method: str, url: str, payload: dict | None = None, headers: dict | None = None):
        body = json.dumps(payload).encode() if payload is not None else None
        base = {"Content-Type": "application/json", **(headers or {})}
        return payweb.handle_pay_request(method, url, base, body)

    code, order, _ = call("POST", "/pay/create", {
        "order_id": "ord-term", "amount_fiat": "19", "currency": "USD",
        "product_id": "crypto-mcp-month", "customer_email": "buyer@example.com"})
    assert code == 200, order
    payweb.get_store().update_status("ord-term", "paid")
    return payweb, call


def _refund(call):
    code, body, _ = call("POST", "/pay/refund",
                         {"order_id": "ord-term", "reason": "не доставлено за 5 дней",
                          "tx_hash": "0x" + "cd" * 32}, ADMIN)
    assert code == 200, body
    return body


def test_refund_response_and_store_both_say_refunded(api):
    payweb, call = api
    body = _refund(call)
    assert body["order"]["status"] == "refunded"
    order = payweb.get_store().get_order("ord-term")
    assert order.status == "refunded"
    assert (order.meta or {}).get("refund_tx_hash") == "0x" + "cd" * 32


def test_repeated_yookassa_notification_cannot_undo_a_refund(api, monkeypatch):
    payweb, call = api
    _refund(call)
    monkeypatch.setattr(payweb, "_yookassa_verify", lambda *a, **k: (True, ""))
    payload = {"event": "payment.succeeded",
               "object": {"id": "pay-1", "status": "succeeded",
                          "metadata": {"order_id": "ord-term"},
                          "amount": {"value": "19.00", "currency": "USD"}}}
    code, body, _ = payweb._handle_yookassa("webhook", "POST",
                                            json.dumps(payload).encode(), {})
    assert code == 200, body
    assert body.get("status_kept") == "refunded"
    assert payweb.get_store().get_order("ord-term").status == "refunded"


def test_mark_paid_only_moves_forward(api):
    """pending → paid, paid → paid, refunded → refunded (и Robokassa, и ЮKassa зовут одно место)."""
    payweb, _ = api
    store = payweb.get_store()
    assert payweb._mark_paid(store, "ord-term") == "paid"
    call_store = store
    payweb._handle_refund({"order_id": "ord-term", "reason": "x", "tx_hash": "0x" + "ef" * 32})
    assert call_store.get_order("ord-term").status == "refunded"
    assert payweb._mark_paid(call_store, "ord-term") == "refunded"
    assert payweb._mark_paid(call_store, "no-such-order") == "unknown"


def test_runbook_documents_the_terminal_rule():
    """Правило закреплено не только кодом: в REFUND.md есть раздел и таблица, иначе оно забывается."""
    from nidhipati_proof.payment_hub import web as payweb

    doc = (ROOT / "docs" / "REFUND.md").read_text(encoding="utf-8")
    assert "конечный" in doc and "refunded" in doc
    assert "status_kept" in doc
    assert "refunded" in payweb.TERMINAL_FOR_PAYMENT
    for word in ("ЮKassa", "Robokassa", "второй раз"):
        assert word in doc, word
