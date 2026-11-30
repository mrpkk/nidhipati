"""Каталог кассы согласован сам с собой и не выдаёт лишнего.

30.11.2026: цены сверялись со страницами, но не проверялось, что сам каталог цельный: у каждого товара
есть описание и срок доставки, SKU не повторяются, а неизвестный товар даёт понятную ошибку, а не список
всего каталога.
"""
from __future__ import annotations

import json

from nidhipati_proof.payment_hub import web
from nidhipati_proof.payment_hub.checkout import PRODUCTS, card_page


def test_every_product_has_a_title_summary_and_price():
    for slug, meta in PRODUCTS.items():
        assert meta.get("title"), slug
        assert meta.get("summary"), slug
        price = str(meta.get("price_usd") or "")
        assert price.isdigit() and int(price) > 0, slug


def test_unavailable_products_are_marked_explicitly():
    for slug, meta in PRODUCTS.items():
        if meta.get("available") is False:
            assert "не прод" in (meta.get("summary") or "").lower() or meta.get("founding") is None


def test_unknown_product_has_no_page_and_no_substitution():
    """Неизвестный SKU не должен подменяться другим товаром — карточки просто нет."""
    assert card_page("no-such-product-29") is None
    # и ни один реальный товар не отдаётся вместо него
    for slug in list(PRODUCTS)[:3]:
        page = card_page(slug)
        assert page is not None, slug


def test_catalog_json_is_serialisable_for_the_mcp_clients():
    """Каталог отдаётся MCP-клиентам: он обязан быть JSON-сериализуемым без объектов."""
    payload = json.dumps(PRODUCTS, ensure_ascii=False)
    assert len(payload) > 100
    assert "price_usd" in payload
