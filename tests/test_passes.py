"""30-дневные пассы: выдача, продление, срок, отказ не-пассу."""
from __future__ import annotations

import pytest

from nidhipati_proof.payment_hub import checkout, passes
from nidhipati_proof.payment_hub.store import PaymentStore as Store


@pytest.fixture()
def store(tmp_path):
    return Store(tmp_path / "pay.db")


def test_pass_products_have_days():
    for key in ("ailegal-solo-30d", "aibiz-pro-30d", "airealty-agency-30d"):
        assert checkout.PRODUCTS[key]["pass_days"] == 30


def test_grant_and_active(store):
    exp = store.grant_pass(email="a@b.c", product_id="aibiz-pro-30d", days=30, order_id="o1")
    assert exp
    active = store.active_passes("a@b.c")
    assert [a["product_id"] for a in active] == ["aibiz-pro-30d"]


def test_extension_adds_days(store):
    first = store.grant_pass(email="a@b.c", product_id="aibiz-pro-30d", days=30, order_id="o1")
    second = store.grant_pass(email="a@b.c", product_id="aibiz-pro-30d", days=30, order_id="o2")
    assert second > first  # продление не сбрасывает, а добавляет


def test_expired_not_active(store):
    store.grant_pass(email="a@b.c", product_id="aibiz-pro-30d", days=30, order_id="o1")
    with store._conn:  # искусственно просрочим
        store._conn.execute("UPDATE passes SET expires_at='2000-01-01T00:00:00+00:00'")
    assert store.active_passes("a@b.c") == []


def test_non_pass_product_no_grant(store):
    class Order:
        order_id = "o3"
        product_id = "agent-spend-audit"
        meta = {"customer_email": "a@b.c"}
    assert passes.grant_if_pass(store, Order()) is None
    assert store.active_passes("a@b.c") == []


def test_pass_needs_email(store):
    class Order:
        order_id = "o4"
        product_id = "aibiz-pro-30d"
        meta = {}
    assert passes.grant_if_pass(store, Order()) is None
