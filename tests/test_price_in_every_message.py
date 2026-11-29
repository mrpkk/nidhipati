"""Цена в каталоге = цена в письме = цена на странице. Ни одно сообщение не называет другую сумму.

30.11.2026: проверялись страница и касса, но письмо подтверждения — нет. Клиент, заплативший $19 и
получивший письмо «$199», считает это ошибкой (или наценкой) — и это повод для возврата.
"""
from __future__ import annotations

import re

from nidhipati_proof.payment_hub.checkout import PRODUCTS, card_page


def test_every_email_subject_names_the_catalog_price():
    for slug, meta in PRODUCTS.items():
        subject = meta.get("email_subject") or ""
        if not subject:
            continue
        numbers = set(re.findall(r"\$(\d+)", subject))
        assert numbers == {str(meta["price_usd"])}, f"{slug}: письмо «{subject}» против цены {meta['price_usd']}"


def test_card_page_names_the_same_price_as_the_catalog():
    for slug, meta in PRODUCTS.items():
        if meta.get("available") is False:
            continue
        page = card_page(slug)
        assert page is not None, slug
        assert f"{meta['price_usd']} USD" in page[0], slug


def test_founding_and_full_prices_never_appear_as_one():
    """У founding-товара в письме — только $19; у полного — только $199."""
    founding = PRODUCTS["agent-spend-audit-founding"]
    full = PRODUCTS["agent-spend-audit"]
    assert "$19" in founding["email_subject"] and "$199" not in founding["email_subject"]
    assert "$199" in full["email_subject"] and "$19" not in full["email_subject"].replace("$199", "")
