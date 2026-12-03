"""Возврат обязан попасть в доказательство, а не только в статус.

03.12.2026: `build_payment_evidence` не включал возврат вовсе: клиент видел `status: refunded`, но доказать,
что деньги ушли, мог только скриншотом. Теперь хеш перевода (USDC) или ссылка провайдера (карта) входят в
подписанное доказательство и меняют его хеш.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from nidhipati_proof.payment_hub.receipt import build_payment_evidence  # noqa: E402
from nidhipati_proof.payment_hub.store import OrderRecord  # noqa: E402


def _order(**meta) -> OrderRecord:
    order = OrderRecord(order_id="o-1", product_id="sheet-doctor", amount_fiat=19.0,
                        currency="USD", status="refunded", provider="paygate")
    order.meta = meta
    return order


def test_usdc_refund_evidence_carries_the_hash():
    ev = build_payment_evidence(order=_order(refund_tx_hash="0x" + "ab" * 32,
                                             refund_reason="не доставлено"))
    assert ev["refund"]["status"] == "refunded" and ev["refund"]["rail"] == "usdc"
    assert ev["refund"]["refund_tx_hash"].startswith("0x")


def test_card_refund_evidence_carries_the_provider_reference():
    ev = build_payment_evidence(order=_order(refund_ref="paygate-rf-9", refund_reason="запрос клиента"))
    assert ev["refund"]["rail"] == "card" and ev["refund"]["refund_ref"] == "paygate-rf-9"


def test_no_refund_means_no_block():
    assert build_payment_evidence(order=_order())["refund"] is None


def test_refund_changes_the_evidence_hash():
    plain = build_payment_evidence(order=_order())["evidence_hash"]
    refunded = build_payment_evidence(order=_order(refund_tx_hash="0x" + "cd" * 32))["evidence_hash"]
    assert plain != refunded, "хеш не изменился — возврат не входит в доказательство"


def test_http_order_page_shows_refund_evidence(tmp_path, monkeypatch):
    """Сквозная проверка: после возврата GET /pay/order/<id> отдаёт доказательство с хешем."""
    from nidhipati_proof.payment_hub import web

    monkeypatch.setenv("NIDHIPATI_PAYMENT_DB", str(tmp_path / "pay.db"))
    monkeypatch.setenv("NIDHIPATI_ADMIN_TOKEN", "adm")
    monkeypatch.setenv("NIDHIPATI_PAYOUT_ADDRESS", "0x" + "ab" * 20)
    web._STORE = None  # type: ignore[attr-defined]
    admin = {"X-Nidhipati-Admin": "adm", "Content-Type": "application/json"}

    def call(method, url, payload=None, headers=None):
        body = json.dumps(payload).encode() if payload is not None else None
        return web.handle_pay_request(method, url, {**admin, **(headers or {})}, body)

    code, order, _ = call("POST", "/pay/create", {
        "order_id": "ord-ev", "amount_fiat": "19", "currency": "USD",
        "product_id": "sheet-doctor", "customer_email": "buyer@example.com"})
    assert code == 200, order
    web.get_store().update_status("ord-ev", "paid")
    code, body, _ = call("POST", "/pay/refund",
                         {"order_id": "ord-ev", "reason": "не доставлено",
                          "tx_hash": "0x" + "ef" * 32})
    assert code == 200 and body["order"]["status"] == "refunded"
    code, page, _ = web.handle_pay_request("GET", "/pay/order/ord-ev", {"Content-Type": "application/json"}, None)
    assert code == 200
    assert page["evidence"]["refund"]["refund_tx_hash"] == "0x" + "ef" * 32


def test_runbook_names_the_evidence_block():
    """Если runbook не сказал, что возврат есть в доказательстве, поддержка будет отправлять скриншоты."""
    text = (ROOT / "docs" / "REFUND.md").read_text(encoding="utf-8")
    assert "evidence.refund" in text and "evidence_hash" in text
