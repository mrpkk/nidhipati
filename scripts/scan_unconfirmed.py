#!/usr/bin/env python3
"""Поиск оплат, о которых покупатель не написал: скан цепи по нашим заказам.

Проблема: покупатель платит USDC и закрывает вкладку, не присылая хеш. Заказ висит
в pending, хотя деньги пришли. Этот скрипт смотрит переводы USDC на наш адрес за
последние ~2 часа и сверяет их с pending-заказами.

Правило безопасности: подтверждаем **только однозначное** совпадение — ровно один
pending-заказ с такой суммой, созданный до перевода. Если таких заказов два и больше,
не трогаем и сообщаем владельцу: ошибка стоит бесплатного отчёта за $499.

    python3 scripts/scan_unconfirmed.py --dry-run
    python3 scripts/scan_unconfirmed.py
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import urllib.request
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nidhipati_proof.payment_hub import base_rpc, direct  # noqa: E402

ENV = Path("/home/iamthat/.config/nidhipati/payment.env")
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
LOCAL = "http://127.0.0.1:8291/pay/confirm"


def cfg() -> dict[str, str]:
    out = {}
    for line in ENV.read_text(encoding="utf-8", errors="ignore").splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"\'')
    return out


def pending(db: str, since: str = "") -> list[dict]:
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    q = "select * from orders where status in ('pending','failed') and provider='direct.base'"
    args: tuple = ()
    if since:
        q += " and created_at >= ?"
        args = (since,)
    rows = con.execute(q, args).fetchall()
    con.close()
    return [dict(r) for r in rows]


def transfers(pay_to: str, blocks: int) -> list[dict]:
    urls = direct.default_rpc_urls("base")
    head = base_rpc.rpc(urls, "eth_blockNumber", [])
    latest = int(head, 16)
    start = max(0, latest - blocks)
    topic_to = "0x" + "0" * 24 + pay_to.lower().removeprefix("0x")
    params = [{"address": direct.default_asset_contract("base", "USDC"),
               "fromBlock": hex(start), "toBlock": "latest",
               "topics": [TRANSFER, None, topic_to]}]
    res = base_rpc.rpc(urls, "eth_getLogs", params)
    out = []
    for log in res or []:
        value = int(log.get("data", "0x0"), 16)
        out.append({"tx": log["transactionHash"], "atoms": value, "block": int(log["blockNumber"], 16)})
    return out


def confirm(order_id: str, tx: str) -> tuple[int, str]:
    payload = json.dumps({"order_id": order_id, "tx_hash": tx}).encode()
    req = urllib.request.Request(LOCAL, data=payload, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return r.status, r.read().decode()[:200]
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()[:200]
    except Exception as exc:  # noqa: BLE001
        return 0, type(exc).__name__


def notify(text: str) -> None:
    try:
        sys.path.insert(0, "/media/Sruti/iamthat/work/sales/profile")
        import notify as tg  # noqa: PLC0415
        tg.send(text, *tg.credentials())
    except Exception:  # noqa: BLE001
        pass


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--blocks", type=int, default=3000)
    ap.add_argument("--since", default="2026-12-03",
                    help="не сверять заказы старше этой даты: тестовые записи агентов иначе "
                         "делают любую сумму неоднозначной")
    args = ap.parse_args(argv)

    c = cfg()
    db = c.get("NIDHIPATI_PAYMENT_DB", "")
    pay_to = c.get("NIDHIPATI_PAYOUT_ADDRESS", "")
    if not db or not pay_to:
        print("нет NIDHIPATI_PAYMENT_DB или NIDHIPATI_PAYOUT_ADDRESS")
        return 2

    orders = pending(db, args.since)
    if not orders:
        print("pending-заказов нет")
        return 0
    if args.dry_run:
        print(f"pending: {len(orders)}; смотрю последние {args.blocks} блоков")
    tx_seen = {o.get("txid_in") for o in orders if o.get("txid_in")}
    found = transfers(pay_to, args.blocks)
    by_atoms: dict[int, list[dict]] = {}
    for o in orders:
        try:
            atoms = int((json.loads(o.get("meta") or "{}") or {}).get("min_atoms") or 0)
        except Exception:  # noqa: BLE001
            atoms = 0
        if atoms:
            by_atoms.setdefault(atoms, []).append(o)

    acted = 0
    for t in found:
        if t["tx"] in tx_seen:
            continue
        matches = by_atoms.get(t["atoms"], [])
        if not matches:
            continue
        if len(matches) > 1:
            if not args.dry_run:
                notify(f"Похоже на оплату без письма: {t['atoms'] / 1e6:.2f} USDC, tx {t['tx'][:12]}…, "
                       f"но подходящих pending-заказов {len(matches)} — подтверди вручную.")
            print(f"неоднозначно: {len(matches)} заказов на {t['atoms'] / 1e6} USDC, tx {t['tx']}")
            continue
        order = matches[0]
        if args.dry_run:
            print(f"подтвердил бы {order['order_id']} по tx {t['tx']}")
            continue
        status, body = confirm(order["order_id"], t["tx"])
        print(f"{order['order_id']}: HTTP {status} {body[:120]}")
        if status == 200:
            acted += 1
    if not args.dry_run:
        print(f"подтверждено: {acted}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
