#!/usr/bin/env python3
"""Сверка цен: что написано на витринах и что реально выставляет касса.

Зачем. Цена на странице и цена в кассе — два разных файла. Когда они расходятся,
покупатель платит не то, что прочитал (или упирается в «товар не найден»), и узнаёт
об этом в самый дорогой момент.

    python3 scripts/price_consistency.py            # сверить все витрины
    python3 scripts/price_consistency.py --json
    python3 scripts/price_consistency.py --write docs/PRICES.md   # таблица «источник истины»

Источник истины — `PRODUCTS` в кассе. Скрипт только читает страницы и сообщает
о расхождениях; он ничего не правит.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

LANDING = Path(os.environ.get("NIDHIPATI_LANDING_DIR",
                              "/media/Sruti/iamthat/work/sales/landing"))
#: Страницы вне nidhipati, где тоже стоят цены и ссылки на кассу. 26.11.2026: в списке был
#: только `store_page.py`, а `hub_page.py`, `tools_page.py`, `product_pages.py` и `scan.py` тоже
#: продают через кассу — их цены никто не сверял.
EXTRA_PAGES = (
    Path("/media/Sruti/iamthat/work/sales/attest/attest/store_page.py"),
    Path("/media/Sruti/iamthat/work/sales/attest/attest/hub_page.py"),
    Path("/media/Sruti/iamthat/work/sales/attest/attest/tools_page.py"),
    Path("/media/Sruti/iamthat/work/sales/attest/attest/product_pages.py"),
    Path("/media/Sruti/iamthat/work/sales/attest/attest/audit_page.py"),
    Path("/media/Sruti/iamthat/work/sales/attest/attest/scan.py"),
    Path("/media/Sruti/iamthat/work/sales/attest/attest/service.py"),
)
PRODUCT_RE = re.compile(r"product=([a-z0-9][a-z0-9-]{2,40})")
#: Ссылка вида `?product=x?ref=y` — второй «?» вместо «&». Касса получит товар «x?ref=y»
#: и ответит «неизвестный товар», а страница будет выглядеть рабочей (найдено 26.11.2026).
MALFORMED_RE = re.compile(r"[?&]product=[a-z0-9-]+\?[a-z]")
PRICE_RE = re.compile(r"\$\s?(\d{1,4})(?![\d])")
WINDOW = 260          # сколько символов вокруг ссылки считаем «ценой этой карточки»


def prices() -> dict[str, int]:
    from nidhipati_proof.payment_hub.checkout import PRODUCTS

    return {slug: int(float(spec["price_usd"])) for slug, spec in PRODUCTS.items()}


def page_files() -> list[Path]:
    files: list[Path] = []
    if LANDING.exists():
        files.extend(sorted(LANDING.glob("*/index.html")))
        # 29.11.2026: страницы вроде `0vas/vajra.html` тоже ведут в кассу, но в обход
        # `*/index.html` их цены никто не сверял.
        files.extend(sorted(LANDING.rglob("*.html")))
    files.extend(p for p in EXTRA_PAGES if p.exists())
    return files


def unreachable_products(issues: list[dict], texts: dict[str, str]) -> list[dict]:
    """Товар в кассе, на который нет ни одной ссылки — его нельзя купить.

    29.11.2026: сверка шла только в одну сторону (страница → касса). SKU, выпавший из всех
    страниц, оставался «в продаже» в каталоге и кассе, но покупатель до него не доходил.
    """
    linked = set()
    for text in texts.values():
        linked.update(PRODUCT_RE.findall(text))
    known = prices()
    from nidhipati_proof.payment_hub.checkout import PRODUCTS
    for slug in sorted(known):
        if slug in linked:
            continue
        # Снятый товар и не должен светиться: это лист ожидания, а не потерянная ссылка.
        if PRODUCTS.get(slug, {}).get("available") is False:
            issues.append({"level": "info", "slug": slug,
                           "why": "снят с продажи (лист ожидания) — ссылок на него быть не должно"})
        else:
            issues.append({"level": "warn", "slug": slug,
                           "why": f"товар в кассе ${known[slug]}, но ни одна страница на него не ссылается"})
    return issues


CASHIER = "https://nidhipati.ailegal.legal/pay/card?product="


def cashier_price_problems(known: dict[str, int] | None = None, fetch=None) -> list[dict]:
    """Каждая страница оплаты показывает ровно ту цену, что в каталоге (и якорь для founding).

    29.11.2026: сверка проверяла страницы → кассу, но не саму кассу: если шаблон оплаты начнёт
    показывать другую сумму, покупатель увидит её на последнем шаге, а отчёт останется зелёным.
    """
    import urllib.request

    known = known or prices()
    fetch = fetch or (lambda url: urllib.request.urlopen(url, timeout=20).read().decode("utf-8", "replace"))
    issues = []
    # 29.11.2026: снятый с продажи товар (available: False) живёт в каталоге с ценой, но касса
    # показывает waitlist без суммы. Аудит считал это расхождением и всегда был красным —
    # настоящая ошибка тонула в ложной.
    from nidhipati_proof.payment_hub.checkout import PRODUCTS
    unavailable = {slug for slug, meta in PRODUCTS.items() if meta.get("available") is False}
    for slug, price in sorted(known.items()):
        try:
            body = fetch(CASHIER + slug)
        except Exception as exc:  # noqa: BLE001 — сеть: честно «не проверили»
            issues.append({"level": "warn", "slug": slug, "page": CASHIER + slug,
                           "why": f"страница оплаты не открылась: {type(exc).__name__}"})
            continue
        shows_price = f"${price}" in body or f"{price} USD" in body
        if slug in unavailable:
            if shows_price:
                issues.append({"level": "error", "slug": slug, "page": CASHIER + slug,
                               "why": f"товар снят с продажи (available: False), но касса показывает ${price}"})
            elif "не продаётся" not in body.lower() and "waitlist" not in body.lower():
                issues.append({"level": "warn", "slug": slug, "page": CASHIER + slug,
                               "why": "товар снят с продажи, но страница не говорит об этом прямо"})
            continue
        if not shows_price:
            issues.append({"level": "error", "slug": slug, "page": CASHIER + slug,
                           "why": f"на странице оплаты нет цены ${price} из каталога"})
        if slug.endswith("-founding"):
            base = known.get(slug[: -len("-founding")])
            if base and f"${base}" not in body:
                issues.append({"level": "warn", "slug": slug, "page": CASHIER + slug,
                               "why": f"нет якоря: на странице оплаты не видно базовой цены ${base}"})
    return issues


def malformed_links(text: str) -> list[dict]:
    """Ссылки, где второй параметр приклеен через «?» — касса такой товар не найдёт."""
    return [{"level": "error", "why": "двойной вопросительный в ссылке кассы: "
                                      "product=…?ref=… — касса не найдёт товар",
             "snippet": m.group(0)[:80]}
            for m in MALFORMED_RE.finditer(text or "")]


def scan_text(text: str, known: dict[str, int]) -> list[dict]:
    """Найти ссылки на кассу и цену рядом с каждой. Возвращает замечания."""
    issues: list[dict] = malformed_links(text)
    for match in PRODUCT_RE.finditer(text):
        slug = match.group(1)
        window = text[max(0, match.start() - WINDOW): match.end() + WINDOW]
        found = sorted({int(m) for m in PRICE_RE.findall(window)})
        if slug not in known:
            issues.append({"level": "error", "slug": slug,
                           "why": "товара нет в кассе — кнопка приведёт к 404"})
            continue
        expected = known[slug]
        if not found:
            issues.append({"level": "warn", "slug": slug,
                           "why": f"рядом с ссылкой не нашлось цены (в кассе ${expected})"})
        elif expected not in found:
            issues.append({"level": "error", "slug": slug,
                           "why": f"на странице ${found}, в кассе ${expected}"})
        # 23.11.2026: у founding-цены должен быть виден якорь — иначе $19 выглядит
        # как обычная цена, а не как скидка с $199.
        if slug.endswith("-founding"):
            base = slug[: -len("-founding")]
            base_price = known.get(base)
            # Якорь ищем по всему документу, а не только в окне: на /scan он стоит строкой ниже,
            # и «нет якоря» было ложной тревогой (26.11.2026).
            if base_price and base_price not in found and f"${base_price}" not in text:
                issues.append({"level": "warn", "slug": slug,
                               "why": f"нет якоря: база ${base_price} не показана рядом с ${expected}"})
    return issues


def run(files: list[Path] | None = None) -> dict:
    known = prices()
    files = files if files is not None else page_files()
    report: list[dict] = []
    texts: dict[str, str] = {}
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        texts[str(path)] = text
        for issue in scan_text(text, known):
            report.append({**issue, "page": str(path)})
    for issue in unreachable_products([], texts):
        report.append({**issue, "page": "(все страницы)"})
    errors = [r for r in report if r["level"] == "error"]
    return {"pages": len(files), "issues": report, "errors": len(errors),
            "ok": not errors, "products_in_cashier": len(known)}


def write_table(path: Path, data: dict | None = None) -> Path:
    """Таблица цен из кассы — чтобы витрину правили по одному источнику."""
    known = prices() if not data else data
    lines = ["# Цены (источник: касса nidhipati)", "",
             "| Товар | Цена USD |", "|---|---|"]
    lines += [f"| `{slug}` | ${price} |" for slug, price in sorted(known.items())]
    lines += ["", "Сверка: `python3 scripts/price_consistency.py`."]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--write", default="")
    ap.add_argument("--cashier", action="store_true", help="сверить цену на страницах оплаты (сеть)")
    a = ap.parse_args()
    if a.write:
        print("записано:", write_table(Path(a.write)))
    res = run()
    if a.cashier:
        extra = cashier_price_problems()
        res["issues"].extend(extra)
        res["errors"] += sum(1 for x in extra if x["level"] == "error")
        res["ok"] = res["errors"] == 0
        print(f"страницы оплаты: {res['products_in_cashier']} · замечаний: {len(extra)}")
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print(f"страниц: {res['pages']} · товаров в кассе: {res['products_in_cashier']}")
        for issue in res["issues"]:
            mark = "✗" if issue["level"] == "error" else "?"
            print(f"  {mark} {issue['slug']}: {issue['why']} [{Path(issue['page']).name}]")
        print("итог: " + ("цены сходятся" if res["ok"] else f"расхождений: {res['errors']}"))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
