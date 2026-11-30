"""Окно возврата из публичной политики проверяется кодом, а не только написано на сайте.

30.11.2026: `docs/REFUND.md` обещает «попросить возврат в течение 14 дней», а ручка `/pay/refund`
срок не проверяла — возврат через год прошёл бы так же, как на третий день.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from nidhipati_proof.payment_hub import web
from nidhipati_proof.payment_hub.store import OrderRecord, PaymentStore


@pytest.fixture()
def store(tmp_path, monkeypatch):
    st = PaymentStore(tmp_path / "pay.db")
    monkeypatch.setattr(web, "get_store", lambda: st)
    monkeypatch.setenv("NIDHIPATI_ADMIN_TOKEN", "adm")
    return st


def _order(store, age_days: int) -> str:
    created = (datetime.now(timezone.utc) - timedelta(days=age_days)).isoformat(timespec="seconds")
    store.upsert_order(OrderRecord(order_id=f"ORD-{age_days}", product_id="sheet-doctor",
                                   amount_fiat="19.00", currency="USD", status="paid",
                                   provider="robokassa"))
    # created_at проставляем напрямую: для теста важен возраст заказа
    conn = store._conn  # noqa: SLF001 — тест проверяет окно, а не инкапсуляцию
    conn.execute("UPDATE orders SET created_at=? WHERE order_id=?", (created, f"ORD-{age_days}"))
    conn.commit()
    return f"ORD-{age_days}"


def _refund(order_id: str):
    return web.handle_pay_request(
        "POST", "/pay/refund", {"X-Nidhipati-Admin": "adm"},
        __import__("json").dumps({"order_id": order_id, "reason": "не доставлено",
                                  "tx_hash": "0x" + "a" * 64}).encode())


def test_fresh_order_can_be_refunded(store):
    status, body, _ = _refund(_order(store, 3))
    assert status == 200, body


def test_order_older_than_window_is_refused(store):
    status, body, _ = _refund(_order(store, 30))
    assert status == 409
    assert body["code"] == "REFUND_WINDOW_EXPIRED"
    assert body["age_days"] >= 30 and body["window_days"] == 14
    assert "решает человек" in body["hint"]


def test_window_matches_the_public_policy():
    from pathlib import Path

    text = (Path(__file__).resolve().parents[1] / "docs" / "REFUND.md").read_text(encoding="utf-8")
    assert f"{web.REFUND_WINDOW_DAYS} дней" in text
