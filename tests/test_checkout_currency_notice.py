"""Страница оплаты говорит, в какой валюте списание — и кто ставит курс.

30.11.2026: страница показывала «19 USD» и «расчёт приходит нам в USDC», но не говорила, что карта
в другой валюте будет списана по курсу банка. Для покупателя с рублёвой картой это выглядит как
ошибка или наценка — повод для возврата, а не для оплаты.
"""
from __future__ import annotations

import re

from nidhipati_proof.payment_hub.checkout import PRODUCTS, card_page


def _page(slug: str = "sheet-doctor") -> str:
    page = card_page(slug)
    assert page is not None, slug
    return page[0]


def test_page_names_the_invoice_currency():
    html = _page()
    assert "invoiced in <b>USD</b>" in html


def test_page_says_the_bank_sets_the_rate():
    html = _page()
    text = re.sub(r"\s+", " ", html)
    assert "your bank" in text and "rate" in text
    assert "we do not set or add that rate" in text


def test_refunds_are_described_with_the_same_conversion():
    html = re.sub(r"\s+", " ", _page())
    assert "same holds for refunds" in html
    assert "converted back by the bank" in html


def test_price_on_the_page_matches_the_catalog():
    for slug, meta in PRODUCTS.items():
        if meta.get("available") is False:
            continue
        assert f"{meta['price_usd']} USD" in _page(slug), slug


def test_direct_usdc_rail_is_named_honestly(monkeypatch):
    """02.01.2027 (Adam): the page said "pay by card" while the only rail is USDC on Base."""
    monkeypatch.delenv("NIDHIPATI_PAYMENT_RAIL", raising=False)
    html = _page("agent-spend-audit-founding")
    assert "Pay 19 USDC on Base" in html
    assert "by card" not in html.lower()
    assert "USDC on Base" in html
