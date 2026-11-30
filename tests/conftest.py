"""Изоляция тестов от боевых файлов.

21.11.2026: `/pay/funnel` показывал товары `p` и `not-a-product` с 18 «заказами» —
это писали тесты. Владелец читает эту сводку как факт, поэтому тест не должен
видеть боевой `~/.config/nidhipati/funnel.json`.
"""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def funnel_in_tmp(tmp_path, monkeypatch):
    from nidhipati_proof.payment_hub import checkout

    monkeypatch.setattr(checkout, "FUNNEL_PATH", tmp_path / "funnel.json")
    yield

@pytest.fixture(autouse=True)
def _no_outgoing_mail(monkeypatch):
    """Тесты не должны отправлять настоящую почту: _send — заглушка (30.11.2026).

    Тестовые заказы c-1/c-2 вызывают _handle_confirm, а тот зовёт notify_owner и
    send_intake. Без этой заглушки при настроенном SMTP письма уходят владельцу и
    на buyer@example.com каждый прогон — в ящике были сотни bounce-ов.
    """
    from nidhipati_proof.payment_hub import intake
    sent: list[tuple] = []

    def _fake_send(to, subject, body, *a, **k):
        sent.append((to, subject))
        return ""

    monkeypatch.setattr(intake, "_send", _fake_send)
    return sent
