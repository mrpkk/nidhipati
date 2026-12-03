#!/usr/bin/env python3
"""Подтверждение оплаты по письму покупателя: письмо → сверка в сети → выдача.

Зачем: страница оплаты даёт адрес USDC и просит прислать хеш транзакции с номером
заказа. Пока это делалось руками — заказ ждал, пока кто-то прочитает почту.
Скрипт сам находит такие письма, **проверяет перевод в сети** (не доверяет письму)
и подтверждает заказ через тот же /pay/confirm, что и человек.

    python3 confirm_by_email.py --dry-run   # показать, что нашёл
    python3 confirm_by_email.py             # подтвердить найденное

Безопасность: письмо только указывает, какой заказ и какой хеш смотреть. Сумма,
адрес и подтверждения проверяются в цепи; поддельный хеш получит 402 от кассы.
"""
from __future__ import annotations

import argparse
import email
import imaplib
import json
import re
import sys
import urllib.request
from email.header import decode_header
from email.utils import parseaddr
from pathlib import Path

ENV = Path.home() / ".env"


def notify(text: str) -> None:
    """Оплата $499 не должна ждать, пока кто-то откроет журнал."""
    try:
        import sys as _sys
        _sys.path.insert(0, "/media/Sruti/iamthat/work/sales/profile")
        import notify as tg  # noqa: PLC0415
        tg.send(text, *tg.credentials())
    except Exception:  # noqa: BLE001
        pass
STATE = Path("/tmp/opencode/confirm_by_email.seen")
LOCAL = "http://127.0.0.1:8291/pay/confirm"
ORDER_RE = re.compile(r"card-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
TX_RE = re.compile(r"0x[0-9a-f]{64}", re.I)


def env() -> dict[str, str]:
    data = {}
    for line in ENV.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = re.match(r"^([A-Z0-9_]+)=(.*)$", line)
        if m:
            data[m.group(1)] = m.group(2).strip().strip('"\'')
    return data


def decode(value: str) -> str:
    return "".join(t.decode(e or "utf-8", "replace") if isinstance(t, bytes) else t
                   for t, e in decode_header(value or ""))


def body_of(msg) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                return part.get_payload(decode=True).decode("utf-8", "replace")
        return ""
    return msg.get_payload(decode=True).decode("utf-8", "replace") if msg.get_payload(decode=True) else ""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    cfg = env()
    seen = set(STATE.read_text(encoding="utf-8").split()) if STATE.exists() else set()
    box = imaplib.IMAP4_SSL("imap.gmail.com")
    box.login(cfg["EMAIL"], cfg["MYACCOUNT_GOOGLE"])
    box.select("INBOX")
    typ, data = box.uid("search", None, '(X-GM-RAW "subject:Payment newer_than:14d")')
    ids = data[0].split() if typ == "OK" and data and data[0] else []
    found = []
    for uid in ids[-20:]:
        key = uid.decode()
        if key in seen:
            continue
        typ, raw = box.uid("fetch", uid, "(RFC822)")
        if typ != "OK" or not raw or not isinstance(raw[0], tuple):
            continue
        msg = email.message_from_bytes(raw[0][1])
        sender = parseaddr(decode(msg.get("From", "")))[1]
        if sender == cfg.get("EMAIL"):
            continue  # наши собственные письма
        text = decode(msg.get("Subject", "")) + "\n" + body_of(msg)
        orders = ORDER_RE.findall(text)
        txs = TX_RE.findall(text)
        if not orders or not txs:
            continue
        found.append({"uid": key, "order_id": orders[0], "tx_hash": txs[0], "from": sender})
    box.logout()

    if not found:
        print("новых писем с оплатой нет")
        return 0

    for item in found:
        if args.dry_run:
            print("нашёл:", item)
            continue
        payload = json.dumps({"order_id": item["order_id"], "tx_hash": item["tx_hash"]}).encode()
        req = urllib.request.Request(LOCAL, data=payload, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                result = json.loads(r.read().decode() or "{}")
            print(f"{item['order_id']}: HTTP {r.status} {json.dumps(result, ensure_ascii=False)[:160]}")
            if result.get("ok") and not args.dry_run:
                notify(f"Оплата подтверждена: {item['order_id']} — {result.get('amount_usdc', '?')} USDC, "
                       f"{item.get('product_id', '')}. Intake-письмо покупателю ушло автоматически.")
        except urllib.error.HTTPError as exc:
            print(f"{item['order_id']}: HTTP {exc.code} {exc.read().decode()[:160]}")
        except Exception as exc:  # noqa: BLE001
            print(f"{item['order_id']}: {type(exc).__name__}")
            continue
        seen.add(item["uid"])
    if not args.dry_run:
        STATE.write_text("\n".join(sorted(seen)) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
