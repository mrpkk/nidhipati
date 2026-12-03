"""Цены на витринах и в кассе не должны расходиться.

22.11.2026: цены живут в двух файлах — PRODUCTS в кассе и текст на страницах.
Расхождение (или товар, которого касса не знает) находят уже после клика.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
_spec = importlib.util.spec_from_file_location("price_consistency",
                                               ROOT / "scripts" / "price_consistency.py")
pc = importlib.util.module_from_spec(_spec)
sys.modules["price_consistency"] = pc
_spec.loader.exec_module(pc)

KNOWN = {"karta-report": 19, "drift-kill-switch": 79, "agent-spend-audit": 199}

#: Сверка с живым лендингом возможна только там, где лежит его checkout
#: (по умолчанию — машина автора; NIDHIPATI_LANDING_DIR задаёт другой путь).
#: На чужой машине этим тестам нечего сверять — пропуск, а не падение.
requires_landing = pytest.mark.skipif(
    not pc.LANDING.exists(),
    reason="landing checkout is not present on this machine",
)


def test_matching_price_passes():
    text = '<a href="https://x/pay/card?product=karta-report">Buy report — $19</a>'
    assert pc.scan_text(text, KNOWN) == []


def test_wrong_price_is_an_error():
    text = '<a href="https://x/pay/card?product=karta-report">Buy report — $49</a>'
    issues = pc.scan_text(text, KNOWN)
    assert issues and issues[0]["level"] == "error"
    assert "49" in issues[0]["why"] and "19" in issues[0]["why"]


def test_unknown_product_is_an_error():
    text = '<a href="https://x/pay/card?product=not-a-product">$19</a>'
    issues = pc.scan_text(text, KNOWN)
    assert issues[0]["level"] == "error" and "нет в кассе" in issues[0]["why"]


def test_link_without_price_nearby_is_a_warning_not_an_error():
    text = '<a href="https://x/pay/card?product=karta-report">Buy</a>' + " " * 800
    issues = pc.scan_text(text, KNOWN)
    assert issues[0]["level"] == "warn"


def test_founding_price_and_old_price_both_visible():
    """Якорь «было $199, стало $19» — законно: сверяем новую цену."""
    text = '<s>$199</s> $19 <a href="https://x/pay/card?product=agent-spend-audit">Start</a>'
    assert pc.scan_text(text, KNOWN) == []


@requires_landing
def test_live_landing_pages_match_the_cashier():
    """Живая проверка: все кнопки оплаты ведут на товар с той же ценой."""
    res = pc.run()
    assert res["pages"] >= 10, res["pages"]
    assert res["ok"] is True, res["issues"]


def test_price_table_written_from_cashier(tmp_path):
    target = pc.write_table(tmp_path / "PRICES.md")
    text = target.read_text(encoding="utf-8")
    assert "`karta-report` | $19" in text
    assert "источник: касса" in text


def test_double_question_mark_link_is_an_error():
    """`?product=x?ref=y` — касса не найдёт товар; страница при этом выглядит рабочей."""
    text = '<a href="https://x/pay/card?product=karta-report?ref=scan-page">$19</a>'
    issues = pc.scan_text(text, KNOWN)
    assert issues and issues[0]["level"] == "error"
    assert "двойной вопросительный" in issues[0]["why"]


def test_all_price_pages_are_covered():
    """Любой модуль attest, который продаёт через кассу, обязан быть в списке сверки."""
    import re
    from pathlib import Path

    attest_dir = Path("/media/Sruti/iamthat/work/sales/attest/attest")
    covered = {p.name for p in pc.EXTRA_PAGES}
    selling = {p.name for p in attest_dir.glob("*.py") if "pay/card?product=" in p.read_text(encoding="utf-8", errors="ignore")}
    missing = selling - covered
    assert not missing, f"продают, но не сверяются: {sorted(missing)}"


def test_committed_prices_file_matches_the_cashier():
    """docs/PRICES.md — снимок кассы; если он устарел, люди видят прошлые цены."""
    import importlib.util
    from pathlib import Path

    committed = Path(__file__).resolve().parents[1] / "docs" / "PRICES.md"
    assert committed.is_file(), "нет docs/PRICES.md"
    spec = importlib.util.spec_from_file_location("price_consistency_live",
                                                  Path(__file__).resolve().parents[1] / "scripts" / "price_consistency.py")
    live = importlib.util.module_from_spec(spec)
    sys.modules["price_consistency_live"] = live
    spec.loader.exec_module(live)
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        generated = live.write_table(Path(tmp) / "PRICES.md")
        fresh = generated.read_text(encoding="utf-8")
    assert fresh == committed.read_text(encoding="utf-8"), \
        "docs/PRICES.md разошёлся с кассой — перегенерируйте: python3 scripts/price_consistency.py --write docs/PRICES.md"


@requires_landing
def test_every_cashier_product_is_offered_somewhere():
    """Товар в кассе, которого нет ни на одной странице, — это деньги, которые никто не найдёт."""
    import pathlib
    import sys as _sys

    _sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
    from nidhipati_proof.payment_hub.checkout import PRODUCTS

    blob = ""
    # 02.12.2026: landing/site — симлинк на nidhipati/docs, rglob по нему не ходит.
    # Страницы сайта лежат там, поэтому корень добавлен явно.
    for root in ("/media/Sruti/iamthat/work/sales/landing",
                 "/media/Sruti/iamthat/work/sales/nidhipati/docs",
                 "/media/Sruti/iamthat/work/sales/attest/attest"):
        for path in pathlib.Path(root).rglob("*"):
            if path.is_file() and path.suffix in (".py", ".html", ".md") and "venv" not in str(path):
                blob += path.read_text(encoding="utf-8", errors="ignore")
    missing = [key for key in PRODUCTS if key not in blob]
    assert not missing, f"в кассе есть, на страницах нет: {missing}"


def test_unreachable_product_is_reported():
    """29.11.2026: сверка шла только «страница → касса». SKU без ссылок никто не видел."""
    import price_consistency as pc

    issues = pc.unreachable_products([], {})
    slugs = {i["slug"] for i in issues}
    assert slugs, "все товары кассы должны попасть в отчёт, если страниц нет"
    # warn — потерянная ссылка; info — снятый с продажи товар (лист ожидания), это норма
    assert {i["level"] for i in issues} <= {"warn", "info"}
    assert any(i["level"] == "warn" for i in issues)


def test_wrong_price_next_to_link_is_an_error():
    import price_consistency as pc

    known = pc.prices()
    issue = pc.scan_text("href='?product=root-check'>Root Check $500</a>", known)
    assert any(i["level"] == "error" and "в кассе" in i["why"] for i in issue)


@requires_landing
def test_landing_pages_beyond_index_html_are_scanned():
    """vajra.html и root-check.html вели в кассу, но не проверялись: glob был только */index.html."""
    import price_consistency as pc

    names = {str(p) for p in pc.page_files()}
    assert any(n.endswith("0vas/root-check.html") for n in names)


def test_cashier_page_must_show_the_catalog_price():
    """29.11.2026: сверка смотрела страницы → кассу, но не саму кассу."""
    import price_consistency as pc

    known = {"a": 199, "agent-spend-audit-founding": 19, "agent-spend-audit": 199}
    pages = {
        "a": "<div>$199</div>",
        "agent-spend-audit-founding": "<div>19 USD</div><p>Same audit as the $199 one</p>",
        "agent-spend-audit": "<div>$199</div>",
    }
    issues = pc.cashier_price_problems(known, fetch=lambda url: pages[url.rsplit("=", 1)[-1]])
    assert issues == []


def test_cashier_wrong_price_is_an_error_and_missing_anchor_is_a_warning():
    import price_consistency as pc

    known = {"agent-spend-audit-founding": 19, "agent-spend-audit": 199}
    pages = {"agent-spend-audit-founding": "<div>$49</div>"}
    issues = pc.cashier_price_problems(known, fetch=lambda url: pages[url.rsplit("=", 1)[-1]])
    levels = {(i["slug"], i["level"]) for i in issues}
    assert ("agent-spend-audit-founding", "error") in levels
    assert ("agent-spend-audit-founding", "warn") in levels


def test_unavailable_product_waitlist_is_not_an_error():
    """29.11.2026: снятый товар показывается без цены — это норма, а не расхождение."""
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "pc", Path(__file__).resolve().parents[1] / "scripts" / "price_consistency.py")
    pc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pc)

    def fetch(url):
        if "channel-vault-export" in url:
            return "<h1>Channel Vault</h1><p>Не продаётся — в листе ожидания</p>"
        return "<p>199 USD</p>"

    issues = pc.cashier_price_problems(known={"channel-vault-export": 19, "agent-spend-audit": 199},
                                       fetch=fetch)
    assert [i for i in issues if i["slug"] == "channel-vault-export"] == []


def test_unavailable_product_showing_price_is_an_error():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "pc2", Path(__file__).resolve().parents[1] / "scripts" / "price_consistency.py")
    pc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pc)

    def fetch(url):
        if "channel-vault-export" in url:
            return "<p>19 USD</p><a>Оплатить</a>"
        return "<p>199 USD</p>"

    issues = pc.cashier_price_problems(known={"channel-vault-export": 19, "agent-spend-audit": 199},
                                       fetch=fetch)
    errs = [i for i in issues if i["slug"] == "channel-vault-export"]
    assert errs and errs[0]["level"] == "error"
    assert "снят с продажи" in errs[0]["why"]
