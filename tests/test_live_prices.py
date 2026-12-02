"""Живые страницы оплаты: цена и якорь совпадают с каталогом.

03.12.2026: `scripts/price_consistency.py` проверял локальные файлы и живую кассу, но в наборе тестов живой
проверки не было — расхождение «на странице одно, в кассе другое» могло прожить до ручного запуска скрипта.
Тест пропускается, если прод недоступен: врать «зелёным» при офлайн-разработке нельзя.
"""
from __future__ import annotations

import re
import urllib.request

import pytest

BASE = "https://nidhipati.ailegal.legal"
FOUNDING = "agent-spend-audit-founding"
BASE_PRODUCT = "agent-spend-audit"


def _catalog() -> dict[str, dict]:
    from nidhipati_proof.payment_hub.checkout import PRODUCTS

    return PRODUCTS


def _shows(html: str, price: str) -> bool:
    """Страница пишет цену как «$199» или «199 USD» — проверяем оба написания, а не одно."""
    return f"${price}" in html or f"{price} USD" in html or f"{price}&nbsp;USD" in html


def _page(product: str) -> str:
    try:
        with urllib.request.urlopen(f"{BASE}/pay/card?product={product}", timeout=25) as resp:
            assert resp.status == 200
            return resp.read().decode("utf-8", "ignore")
    except Exception as exc:  # noqa: BLE001 — прод недоступен: не выдаём зелёный
        pytest.skip(f"прод недоступен: {type(exc).__name__}")


def test_founding_page_shows_founding_price_and_anchor():
    products = _catalog()
    founding = products[FOUNDING]["price_usd"]
    anchor = products[BASE_PRODUCT]["price_usd"]
    html = _page(FOUNDING)
    assert _shows(html, founding), f"нет founding-цены {founding}"
    assert _shows(html, anchor), f"нет якоря {anchor} — скидка выглядит как обычная цена"


def test_base_page_price_matches_catalog():
    products = _catalog()
    price = products[BASE_PRODUCT]["price_usd"]
    html = _page(BASE_PRODUCT)
    assert _shows(html, price), f"на странице нет цены {price} из каталога"


def test_no_price_is_higher_than_catalog():
    """Ни одна цена на странице не должна быть больше каталога: завышение в кассе — возврат и спор."""
    products = _catalog()
    html = _page(BASE_PRODUCT)
    shown = {int(m) for m in re.findall(r"\$?(\d{2,4})(?: USD|</)", html)}
    if not shown:
        pytest.skip("на странице нет цен в разметке — проверять нечего")
    limit = int(products[BASE_PRODUCT]["price_usd"])
    assert max(shown) <= limit, f"на странице цена больше каталога: {sorted(shown)}"
