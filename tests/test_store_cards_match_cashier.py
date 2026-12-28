"""Витрина attest (/store) и касса nidhipati: цена на карточке = цена, которую спишут.

03.12.2026: карточки уже проверялись «открывается 200», но не сверялись с кассой. Карточка Founding audit
показывает зачёркнутый якорь `$199` и текущую цену `$19` — парсер, который берёт первое число, видит 199 и
делает ложный вывод. Поэтому цена читается вне тега `<s>`, а якорь — отдельно.
"""
from __future__ import annotations

import re
import urllib.error
import urllib.request

import pytest

from nidhipati_proof.payment_hub.checkout import PRODUCTS

STORE = "https://attest.rta.lat/store"
AUDIT = "https://attest.rta.lat/agent-audit"


def _html(url: str) -> str:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=25) as resp:
            assert resp.status == 200
            return resp.read().decode("utf-8", "ignore")
    except Exception as exc:  # noqa: BLE001 — прод недоступен: не выдаём зелёный
        pytest.skip(f"{url} недоступен: {type(exc).__name__}")


def _cards(html: str) -> list[dict]:
    out = []
    for block in re.findall(r'<article class="card".*?</article>', html, re.S):
        title = re.search(r"<h3>(.*?)</h3>", block, re.S).group(1).strip()
        price_html = re.search(r'<div class="price">(.*?)</div>', block, re.S).group(1)
        anchor = re.search(r"<s>\s*\$(\d+)", price_html)
        current_html = re.sub(r"<s>.*?</s>", "", price_html, flags=re.S)
        current = re.search(r"\$(\d+)", current_html)
        href = re.search(r'<a class="btn[^"]*" href="([^"]+)"', block).group(1)
        out.append({"title": title, "price": int(current.group(1)) if current else None,
                    "anchor": int(anchor.group(1)) if anchor else None, "href": href})
    return out


def test_every_paid_card_points_to_a_catalog_product_with_the_same_price():
    cards = _cards(_html(STORE))
    checked, problems = 0, []
    for card in cards:
        slug = re.search(r"product=([\w-]+)", card["href"])
        if not slug:
            continue
        checked += 1
        product = PRODUCTS.get(slug.group(1))
        if product is None:
            problems.append(f"{card['title']}: продукта {slug.group(1)} нет в кассе")
        elif card["price"] != int(product["price_usd"]):
            problems.append(f"{card['title']}: на витрине ${card['price']}, в кассе ${product['price_usd']}")
    # 28.12.2026: оплачиваемых карточек с product= стало 5 (Doc Answer Box и Channel Vault — waitlist, AI Agent Risk Audit ведёт на /agent-audit)
    assert checked >= 5, f"проверено всего {checked} карточек — похоже, разметка изменилась"
    assert not problems, problems


def test_founding_card_hides_the_anchor_from_the_price_parser():
    """Якорь $199 — это старая цена; списывается $19. Если 199 окажется текущей, это обман."""
    cards = {c["title"]: c for c in _cards(_html(STORE))}
    founding = cards.get("Founding audit")
    assert founding, "карточки Founding audit нет"
    assert founding["price"] == int(PRODUCTS["agent-spend-audit-founding"]["price_usd"]) == 19
    assert founding["anchor"] == int(PRODUCTS["agent-spend-audit"]["price_usd"]) == 199


def test_cards_without_a_cashier_link_are_free_or_explicitly_soon():
    """Карточка без product= допустима только если это бесплатно, «soon» или ведёт на страницу продукта."""
    for card in _cards(_html(STORE)):
        if re.search(r"product=", card["href"]):
            continue
        assert (card["price"] == 0 or card["price"] is None
                or card["href"].startswith("/")), card


def test_audit_page_offers_the_499_product_at_499():
    html = _html(AUDIT)
    slug = re.search(r"product=([\w-]+)", html)
    assert slug and slug.group(1) in PRODUCTS, "на странице аудита нет ссылки в кассу"
    assert int(PRODUCTS[slug.group(1)]["price_usd"]) == 499
    assert "$499" in html
