#!/usr/bin/env python3
"""Offline verifier for the signed ARB interop pilot (blind-retry + suppress).

Usage:
  python3 examples/arb_signed_verify.py
  python3 examples/arb_signed_verify.py --tamper-amount 0.06   # must FAIL (exit 1)

Verifies the full PoS v0.1 document (schema + Ed25519 signature + amount/usage/refund
checks), then binds it to the ARB trace: operation_id formula, artifact_hash over the
canonical trace, receipt reuse on the cached retry, and the ledger-derived verdict.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from arb_interop_verify import derive, validate  # noqa: E402
from nidhipati_proof.canonical import canonical_bytes  # noqa: E402
from nidhipati_proof.sign import load_public_key  # noqa: E402
from nidhipati_proof.verify import verify_document  # noqa: E402

DIR = Path(__file__).with_name("arb-signed")
DEFAULT_RECEIPT = DIR / "pilot-blind-retry-suppress.receipt.json"
DEFAULT_TRACE = DIR / "pilot-blind-retry-suppress.trace.json"
DEFAULT_PUBKEY = DIR / "public.pem"


def operation_id(doc: dict) -> str:
    parts = [
        doc.get("agent", {}).get("id", ""),
        doc.get("mandate", {}).get("hash", ""),
        doc.get("action", {}).get("type", ""),
        doc.get("action", {}).get("quote_id", ""),
    ]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def check(
    receipt_path: Path | str = DEFAULT_RECEIPT,
    trace_path: Path | str = DEFAULT_TRACE,
    pubkey_path: Path | str = DEFAULT_PUBKEY,
    tamper_amount: str | None = None,
) -> list[str]:
    """Return a list of problems (empty list = verified OK)."""
    doc = json.loads(Path(receipt_path).read_text(encoding="utf-8"))
    trace = json.loads(Path(trace_path).read_text(encoding="utf-8"))
    if tamper_amount is not None:
        doc.setdefault("payment", {})["amount"] = tamper_amount

    problems: list[str] = []
    result = verify_document(doc, load_public_key(pubkey_path))
    problems.extend(f"document: {e}" for e in result.errors)

    op = operation_id(doc)
    if op != trace.get("operation_id"):
        problems.append(f"operation_id mismatch: receipt {op} != trace {trace.get('operation_id')}")

    expected_artifact = "sha256:" + hashlib.sha256(canonical_bytes(trace)).hexdigest()
    if (doc.get("evidence") or {}).get("artifact_hash") != expected_artifact:
        problems.append("evidence.artifact_hash does not match canonical trace")

    receipt_id = doc.get("receipt_id")
    attempts = trace.get("attempts") or []
    created = [a for a in attempts if a.get("result") == "created"]
    if not created or created[0].get("receipt_id") != receipt_id:
        problems.append("created attempt receipt_id does not match signed receipt_id")
    for a in attempts:
        if a.get("receipt_id") != receipt_id:
            problems.append(f"attempt {a.get('attempt_id')}: receipt_id {a.get('receipt_id')} != signed receipt_id {receipt_id}")

    derived = derive(trace.get("ledger_entries") or [], attempts)
    problems.extend(validate(trace, derived))
    if derived != trace.get("verdict"):
        problems.append(f"derived verdict {derived} != expected {trace.get('verdict')}")

    print(f"receipt: {receipt_id}")
    print(f"  document (schema, signature, mandate, usage, refund, verdict): {'OK' if result.ok else 'FAIL'}")
    print(f"  operation_id: {op} {'OK' if op == trace.get('operation_id') else 'FAIL'}")
    print(f"  artifact_hash <-> canonical trace: {'OK' if (doc.get('evidence') or {}).get('artifact_hash') == expected_artifact else 'FAIL'}")
    print(f"  receipt reuse: {len(attempts)} attempts, ledger entries {trace.get('ledger_entries')}")
    print(f"  derived verdict: {derived} (expected {trace.get('verdict')})")
    for p in problems:
        print(f"  FAIL: {p}")
    print("RESULT: OK" if not problems else "RESULT: FAILED")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tamper-amount", help="negative test: replace payment.amount in memory (must fail)")
    args = parser.parse_args(argv)
    return 0 if not check(tamper_amount=args.tamper_amount) else 1


if __name__ == "__main__":
    raise SystemExit(main())
