#!/usr/bin/env python3
"""Derive ARB interop verdicts from ledger entries and compare with the expected outcome.

Usage: python3 examples/arb_interop_verify.py [path/to/arb-interop.example.json]

Rules follow docs/PROOF-OF-SPEND.md §6 — the verdict is derived from ledger entries
and attempts only (the `verdict` field is not trusted):
  - distinct ledger entries > 1            -> duplicate_effect
  - 1 ledger entry + an `observed` attempt -> effect_confirmed_by_inspection
  - 1 ledger entry                          -> retry_suppressed
  - empty ledger                            -> invalid_empty_ledger (always a failure)

Validation: ledger must be non-empty and unique; every attempt's ledger_entry_id must
exist in ledger_entries and the set of referenced entries must equal the ledger; a
cached retry must set dedup_of_receipt_id to the original (created) receipt_id; an
`observed` attempt must not mint a new receipt.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

DEFAULT = Path(__file__).with_name("arb-interop.example.json")


def derive(ledger: list, attempts: list) -> str:
    distinct = {x for x in ledger if x is not None}
    if len(distinct) > 1:
        return "duplicate_effect"
    if not distinct:
        return "invalid_empty_ledger"
    if any(a.get("result") == "observed" for a in attempts):
        return "effect_confirmed_by_inspection"
    return "retry_suppressed"


def validate(trace: dict, verdict: str) -> list[str]:
    """Return failed invariants for the derived verdict (empty list = ok)."""
    errs: list[str] = []
    ledger = trace.get("ledger_entries") or []
    attempts = trace.get("attempts") or []
    dledger = {x for x in ledger if x is not None}
    if not ledger or not dledger:
        errs.append("empty ledger: ledger_entries must be non-empty")
        return errs
    if len(dledger) != len(ledger):
        errs.append("duplicate ids in ledger_entries")
    referenced = {a.get("ledger_entry_id") for a in attempts if a.get("ledger_entry_id") is not None}
    if referenced != dledger:
        errs.append(f"attempts reference {sorted(referenced)} but ledger is {sorted(dledger)}")
    if not attempts:
        errs.append("no attempts")
        return errs
    created = [a for a in attempts if a.get("result") == "created" and a.get("receipt_id") is not None]
    orig_receipt = created[0]["receipt_id"] if created else None
    for a in attempts:
        aid = a.get("attempt_id")
        le = a.get("ledger_entry_id")
        if le is None:
            errs.append(f"attempt {aid}: missing ledger_entry_id")
        elif le not in dledger:
            errs.append(f"attempt {aid}: ledger_entry_id {le} not in ledger_entries")
        if a.get("result") == "cached":
            if orig_receipt is None:
                errs.append(f"attempt {aid}: cached without an original created receipt")
            else:
                if a.get("receipt_id") != orig_receipt:
                    errs.append(f"attempt {aid}: cached receipt_id {a.get('receipt_id')} != original receipt_id {orig_receipt}")
                if a.get("dedup_of_receipt_id") != orig_receipt:
                    errs.append(f"attempt {aid}: dedup_of_receipt_id {a.get('dedup_of_receipt_id')} != original receipt_id {orig_receipt}")
        elif a.get("dedup_of_receipt_id") is not None:
            errs.append(f"attempt {aid}: dedup_of_receipt_id is only valid on a cached retry")
        if a.get("result") == "observed" and a.get("receipt_id") is not None:
            errs.append(f"attempt {aid}: observed attempt must not mint a new receipt_id")
    if verdict == "duplicate_effect":
        if len(dledger) < 2:
            errs.append("duplicate_effect needs >=2 distinct ledger entries")
        if len({a.get("receipt_id") for a in attempts if a.get("receipt_id") is not None}) < 2:
            errs.append("duplicate_effect needs >=2 distinct receipt_id values")
    if verdict == "retry_suppressed":
        if all(a.get("result") == "observed" for a in attempts):
            errs.append("retry_suppressed cannot be derived from observed attempts")
        if not any(a.get("result") == "cached" for a in attempts):
            errs.append("retry_suppressed expects a cached attempt")
        if orig_receipt is None:
            errs.append("retry_suppressed expects the original created receipt")
    if verdict == "effect_confirmed_by_inspection" and not any(a.get("result") == "observed" for a in attempts):
        errs.append("effect_confirmed_by_inspection expects an observed attempt")
    return errs


def main(argv: list[str]) -> int:
    path = Path(argv[1]) if len(argv) > 1 else DEFAULT
    data = json.loads(path.read_text(encoding="utf-8"))
    traces = data.get("traces") or []
    if not traces:
        print("FAIL: empty traces array — nothing verified")
        return 1
    ok = True
    print(f"{'trace':32} {'expected':30} {'derived':30} result")
    for t in traces:
        derived = derive(t.get("ledger_entries") or [], t.get("attempts") or [])
        expected = t.get("verdict")
        errs = validate(t, derived)
        match = derived == expected and not errs
        ok = ok and match
        print(f"{t.get('trace',''):32} {str(expected):30} {derived:30} {'OK' if match else 'FAIL ' + '; '.join(errs)}")
    print("OK" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
