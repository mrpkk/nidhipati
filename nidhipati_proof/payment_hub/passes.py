"""30-дневные пассы: подписка без рекуррентного биллинга.

Оплата разовая, доступ — на pass_days дней. Продление тем же продуктом
добавляет дни к текущему сроку, а не сбрасывает его.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .checkout import PRODUCTS


def pass_days(product_id: str) -> int:
    item = PRODUCTS.get(product_id) or {}
    try:
        return int(item.get("pass_days") or 0)
    except (TypeError, ValueError):
        return 0


def email_of(order) -> str:
    meta = getattr(order, "meta", None) or {}
    return str(meta.get("customer_email") or "").strip()


def grant_if_pass(store, order) -> str | None:
    """Выдать пасс, если продукт — пасс. Возвращает срок или None."""
    days = pass_days(order.product_id)
    email = email_of(order)
    if not days or not email:
        return None
    try:
        return store.grant_pass(email=email, product_id=order.product_id,
                                days=days, order_id=order.order_id)
    except Exception:  # noqa: BLE001 — выдача не должна ронять подтверждение оплаты
        return None


def now_utc() -> datetime:
    return datetime.now(timezone.utc)
