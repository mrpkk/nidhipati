#!/usr/bin/env python3
"""Offline verifier for the signed ARB interop scenarios.

Usage:
  python3 examples/arb_signed_verify.py
  python3 examples/arb_signed_verify.py --scenario pilot-blind-retry-append
  python3 examples/arb_signed_verify.py --tamper-amount 0.06   # must FAIL (exit 1)

Verifies each full PoS v0.1 document (schema + Ed25519 signature + amount/usage/refund
checks), then binds it to its ARB sidecar trace: operation_id formula, artifact_hash over
the canonical trace, receipt reuse/duplication rules, the ledger-derived verdict, and the
preserved ARB operation id + source trace hash.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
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
PUBKEY = DIR / "public.pem"
SCENARIOS = (
    "pilot-blind-retry-suppress",
    "pilot-blind-retry-append",
    "pilot-reference-suppress",
    "pilot-reference-append",
)
HEX64 = re.compile(r"^[0-9a-f]{64}$")
SHA256 = re.compile(r"^sha256:[0-9a-f]{64}$")


def operation_id(doc: dict) -> str:
    parts = [
        doc.get("agent", {}).get("id", ""),
        doc.get("mandate", {}).get("hash", ""),
        doc.get("action", {}).get("type", ""),
        doc.get("action", {}).get("quote_id", ""),
    ]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def _verify_pair(
    receipt_path: Path,
    trace_path: Path,
    pubkey_path: Path = PUBKEY,
    tamper_amount: str | None = None,
) -> list[str]:
    doc = json.loads(Path(receipt_path).read_text(encoding="utf-8"))
    trace = json.loads(Path(trace_path).read_text(encoding="utf-8"))
    if tamper_amount is not None:
        doc.setdefault("payment", {})["amount"] = tamper_amount

    problems: list[str] = []
    result = verify_document(doc, load_public_key(pubkey_path))
    problems.extend(f"document: {e}" for e in result.errors)

    op = operation_id(doc)
    op_ok = op == trace.get("operation_id")
    if not op_ok:
        problems.append(f"operation_id mismatch: receipt {op} != trace {trace.get('operation_id')}")

    expected_artifact = "sha256:" + hashlib.sha256(canonical_bytes(trace)).hexdigest()
    artifact_ok = (doc.get("evidence") or {}).get("artifact_hash") == expected_artifact
    if not artifact_ok:
        problems.append("evidence.artifact_hash does not match canonical trace")

    arb_op = trace.get("arb_operation_id")
    if not isinstance(arb_op, str) or not HEX64.match(arb_op):
        problems.append("trace missing/invalid arb_operation_id (64 lowercase hex)")
    source_hash = trace.get("arb_source_trace_sha256")
    if not isinstance(source_hash, str) or not SHA256.match(source_hash):
        problems.append("trace missing/invalid arb_source_trace_sha256")
    demo_hash = trace.get("arb_demo_traces_sha256")
    if not isinstance(demo_hash, str) or not SHA256.match(demo_hash):
        problems.append("trace missing/invalid arb_demo_traces_sha256")

    receipt_id = doc.get("receipt_id")
    attempts = trace.get("attempts") or []
    created = [a for a in attempts if a.get("result") == "created"]
    created_ids = [a.get("receipt_id") for a in created]
    if not created or created[0].get("receipt_id") != receipt_id:
        problems.append("created attempt receipt_id does not match signed receipt_id")
    if any(not rid for rid in created_ids) or len(set(created_ids)) != len(created_ids):
        problems.append("created attempts must each mint a distinct receipt_id")
    for a in attempts:
        rid = a.get("receipt_id")
        res = a.get("result")
        if rid == receipt_id and res not in ("created", "cached"):
            problems.append(
                f"attempt {a.get('attempt_id')}: signed receipt_id on a {res} attempt"
            )
        if res == "cached":
            if rid != receipt_id:
                problems.append(
                    f"attempt {a.get('attempt_id')}: cached receipt_id {rid} != signed receipt_id {receipt_id}"
                )
            if a.get("dedup_of_receipt_id") != receipt_id:
                problems.append(
                    f"attempt {a.get('attempt_id')}: cached dedup_of_receipt_id "
                    f"{a.get('dedup_of_receipt_id')} != signed receipt_id {receipt_id}"
                )

    derived = derive(trace.get("ledger_entries") or [], attempts)
    problems.extend(validate(trace, derived))
    if derived != trace.get("verdict"):
        problems.append(f"derived verdict {derived} != expected {trace.get('verdict')}")

    print(f"scenario: {trace.get('scenario')} ({Path(trace_path).name})")
    print(f"  receipt: {receipt_id}")
    print(f"  document (schema, signature, mandate, usage, refund, verdict): {'OK' if result.ok else 'FAIL'}")
    print(f"  operation_id: {op} {'OK' if op_ok else 'FAIL'}")
    print(f"  artifact_hash <-> canonical trace: {'OK' if artifact_ok else 'FAIL'}")
    print(f"  arb_operation_id: {arb_op}")
    print(f"  arb_source_trace_sha256: {source_hash}")
    print(f"  receipt reuse: {len(attempts)} attempts, ledger entries {trace.get('ledger_entries')}")
    print(f"  derived verdict: {derived} (expected {trace.get('verdict')})")
    for p in problems:
        print(f"  FAIL: {p}")
    return problems


def check(
    receipt_path: Path | str | None = None,
    trace_path: Path | str | None = None,
    pubkey_path: Path | str = PUBKEY,
    tamper_amount: str | None = None,
) -> list[str]:
    """Return a list of problems (empty list = verified OK).

    With no paths, verifies all four scenarios in examples/arb-signed/.
    """
    if receipt_path is None and trace_path is None:
        pairs = [(DIR / f"{name}.receipt.json", DIR / f"{name}.trace.json") for name in SCENARIOS]
    elif receipt_path is not None and trace_path is not None:
        pairs = [(Path(receipt_path), Path(trace_path))]
    else:
        raise ValueError("give both receipt_path and trace_path, or neither")
    problems: list[str] = []
    for rp, tp in pairs:
        problems.extend(f"{rp.name}: {p}" for p in _verify_pair(rp, tp, Path(pubkey_path), tamper_amount))
    print("RESULT: OK" if not problems else "RESULT: FAILED")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scenario", choices=SCENARIOS, help="verify one scenario (default: all four)")
    parser.add_argument("--tamper-amount", help="negative test: replace payment.amount in memory (must fail)")
    args = parser.parse_args(argv)
    if args.scenario:
        problems = check(
            DIR / f"{args.scenario}.receipt.json",
            DIR / f"{args.scenario}.trace.json",
            tamper_amount=args.tamper_amount,
        )
    else:
        problems = check(tamper_amount=args.tamper_amount)
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
