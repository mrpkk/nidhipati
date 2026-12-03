#!/usr/bin/env python3
"""Выдача аудита после оплаты: письмо покупателю с тремя вопросами intake.

Зачем (03.12.2026): касса помечала заказ $499 «fulfilled» в ручном режиме, но покупателю
ничего не уходило — страница обещает intake-письмо, а его писал человек, если не забыл.
Если оплата придёт ночью, человек узнает утром; покупатель — никогда.

Вызывается кассой как shell-хук:
    audit_intake.py --email buyer@example.com --send --out /path/order-<id>

Печатает JSON {files, emailed} — формат ShellDelivery. Без --send только проверка.
Креды — EMAIL и MYACCOUNT_GOOGLE из ~/.env, как у mail_send.py; наружу не печатаются.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import smtplib
import ssl
import sys
from email.message import EmailMessage
from pathlib import Path

ENV = Path.home() / ".env"
SUBJECT = "Your AI Agent Risk Audit — order {order} (3 questions)"
BODY = """Hi,

Thank you — the payment for the AI Agent Risk Audit is confirmed (order {order}).

To start, three things:

1. The public MCP endpoint URL, and a read-only token if it needs one. Please do not send
   keys that can move money or change state; a read-only credential is enough.
2. Who signs the report — name and role.
3. The date you need it by.

Reply with those three. We confirm receipt the same working day and deliver the report
within five working days after that: a signed PDF and a .sig.json you can verify offline
against https://attest.rta.lat/.well-known/attest-report-key.json.

If anything about the scope is unclear, ask before sending the token.

Maksim
attest · https://attest.rta.lat/agent-audit
"""


def env() -> dict[str, str]:
    data: dict[str, str] = {}
    for line in ENV.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = re.match(r"^([A-Z0-9_]+)=(.*)$", line)
        if m:
            data[m.group(1)] = m.group(2).strip().strip('"\'')
    return data


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", required=True)
    ap.add_argument("--send", action="store_true")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    order = os.environ.get("PAY_ORDER_ID") or "unknown"
    body = BODY.format(order=order)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    letter = out.with_suffix(".txt")
    letter.write_text(f"To: {args.email}\nSubject: {SUBJECT.format(order=order)}\n\n{body}",
                      encoding="utf-8")

    emailed = False
    if args.send:
        e = env()
        user = e.get("EMAIL", "")
        pas = e.get("MYACCOUNT_GOOGLE", "").replace(" ", "")
        if not user or not pas:
            print(json.dumps({"files": [str(letter)], "emailed": False,
                              "reason": "smtp_credentials_missing"}))
            return 1
        msg = EmailMessage()
        msg["From"] = user
        msg["To"] = args.email
        msg["Subject"] = SUBJECT.format(order=order)
        msg.set_content(body, charset="utf-8")
        ctx = ssl.create_default_context()
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ctx, timeout=60) as smtp:
            smtp.login(user, pas)
            smtp.send_message(msg)
        emailed = True

    print(json.dumps({"files": [str(letter)], "emailed": emailed, "order_id": order}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
