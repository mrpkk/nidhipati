"""Смоук цен: логика сверки каталога и страницы (без сети — подменяем fetcher)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import smoke_prices  # noqa: E402

from nidhipati_proof.payment_hub.checkout import PRODUCTS  # noqa: E402


def test_all_prices_match_when_pages_render_catalog():
    def fake(url: str):
        pid = url.split("product=")[1]
        return 200, f"<p>{PRODUCTS[pid]['price_usd']} USD</p>"

    assert smoke_prices.check("https://x", fake) == []


def test_mismatch_is_reported():
    def fake(url: str):
        return 200, "<p>1 USD</p>"

    problems = smoke_prices.check("https://x", fake)
    assert len(problems) == len(PRODUCTS)
    assert "на странице нет" in problems[0]


def test_http_error_is_reported():
    # 02.12.2026: проверка не должна зависеть от порядка товаров в каталоге —
    # после добавления пассов «первый» товар перестал быть agent-spend-audit.
    problems = smoke_prices.check("https://x", lambda url: (500, ""))
    assert len(problems) == len(PRODUCTS)
    assert all("HTTP 500" in p for p in problems)
    assert any(p.startswith("agent-spend-audit") for p in problems)


def test_founding_price_is_cheaper_than_full():
    """Якорь: founding $19 против обычных $199 — иначе «скидка» не скидка."""
    assert int(PRODUCTS["agent-spend-audit-founding"]["price_usd"]) < int(PRODUCTS["agent-spend-audit"]["price_usd"])
    assert "first 10" in PRODUCTS["agent-spend-audit-founding"]["title"]


def test_store_prices_match_catalog():
    def fake(url, timeout=25):
        return 200, ('<a href="https://x/pay/card?product=site-guard-year">$49</a>'
                     '<a href="https://x/pay/card?product=sheet-doctor">$19</a>')

    assert smoke_prices.check_store("https://x", fake) == []


def test_store_with_wrong_price_is_reported():
    def fake(url, timeout=25):
        return 200, '<a href="https://x/pay/card?product=sheet-doctor">$49</a>'

    problems = smoke_prices.check_store("https://x", fake)
    assert any("sheet-doctor" in p for p in problems)


def test_store_absence_of_product_is_not_an_error():
    def fake(url, timeout=25):
        return 200, "<p>только бесплатный скан</p>"

    assert smoke_prices.check_store("https://x", fake) == []
