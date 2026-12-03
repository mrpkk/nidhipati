"""Каждый товар каталога открывается на оплату и показывает свою цену.

03.12.2026: `price_consistency` сверяет цены со страниц, но не гарантирует, что каждая SKU из каталога
открывается. Мёртвый товар в кассе — это «клиент пришёл по ссылке и получил 500», а не «цена разошлась».
Тест берёт весь каталог `PRODUCTS` и проверяет живые страницы оплаты.
"""
from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

BASE = "https://nidhipati.ailegal.legal"


def _products() -> dict[str, dict]:
    from nidhipati_proof.payment_hub.checkout import PRODUCTS

    return PRODUCTS


def _page(slug: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(f"{BASE}/pay/card?product={slug}", timeout=25) as resp:
            return resp.status, resp.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except Exception as exc:  # noqa: BLE001 — прод недоступен: не выдаём зелёный
        pytest.skip(f"прод недоступен: {type(exc).__name__}")


def test_all_catalog_products_open():
    products = _products()
    broken = []
    for slug in products:
        code, _ = _page(slug)
        if code != 200:
            broken.append(f"{slug} → {code}")
    assert not broken, "мёртвые товары в кассе: " + "; ".join(broken)


def test_available_products_show_price_and_unavailable_do_not_sell():
    """03.12.2026: `channel-vault-export` помечен `available: false`, и это правильно — страница не продаёт.

    Правило: доступный товар обязан показать свою цену; недоступный — не должен притворяться продажей.
    """
    products = _products()
    missing, fake_sale = [], []
    for slug, info in products.items():
        price = str(info.get("price_usd") or "").strip()
        if not price:
            continue
        _, html = _page(slug)
        shows = f"${price}" in html or f"{price} USD" in html
        if info.get("available") is False:
            if shows:
                fake_sale.append(f"{slug} (${price}) — товар снят, а цена показана")
            continue
        if not shows:
            missing.append(f"{slug} (${price})")
    assert not missing, "цена не найдена на странице: " + "; ".join(missing)
    assert not fake_sale, "снятые товары показывают цену: " + "; ".join(fake_sale)
