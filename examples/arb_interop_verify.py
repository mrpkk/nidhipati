#!/usr/bin/env python3
"""Derive ARB interop verdicts from ledger entries and compare with the expected outcome.

Usage: python3 examples/arb_interop_verify.py [path/to/arb-interop.example.json]

The verdict is derived from ledger entries + attempts only (it does not trust the
`verdict` field); rules follow docs/PROOF-OF-SPEND.md §6:
  - more than one ledger entry under one operation_id -> duplicate_effect
  - one ledger entry and an `observed` attempt (inspection) -> effect_confirmed_by_inspection
  - one ledger entry, no inspection -> retry_suppressed
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

DEFAULT = Path(__file__).with_name("arb-interop.example.json")


def derive(trace: dict) -> str:
    ledger = trace.get("ledger_entries") or []
    attempts = trace.get("attempts") or []
    observed = any(a.get("result") == "observed" for a in attempts)
    if len(ledger) > 1:
        return "duplicate_effect"
    if observed:
        return "effect_confirmed_by_inspection"
    return "retry_suppressed"


def invariants(trace: dict, verdict: str) -> list[str]:
    """Return failed invariants for the derived verdict (empty list = ok)."""
    errs: list[str] = []
    attempts = trace.get("attempts") or []
    ledger = trace.get("ledger_entries") or []
    receipts = [a.get("receipt_id") for a in attempts]
    if verdict == "duplicate_effect":
        distinct = {r for r in receipts if r is not None}
        if len(distinct) < 2:
            errs.append("duplicate_effect needs >=2 distinct receipt_id")
        if len(ledger) < 2:
            errs.append("duplicate_effect needs >=2 ledger entries")
    elif verdict == "retry_suppressed":
        shared = {r for r in receipts if r is not None}
        if len(shared) != 1:
            errs.append("retry_suppressed expects one shared receipt_id across attempts")
        cached = [a for a in attempts if a.get("result") == "cached"]
        if not cached:
            errs.append("retry_suppressed expects a cached attempt")
        for a in cached:
            if a.get("dedup_of_receipt_id") is None:
                errs.append("cached attempt must point dedup_of_receipt_id at the original receipt")
    elif verdict == "effect_confirmed_by_inspection":
        for a in attempts:
            if a.get("result") == "observed" and a.get("receipt_id") is not None:
                errs.append("observed attempt must not mint a new receipt_id")
    return errs


def main(argv: list[str]) -> int:
    path = Path(argv[1]) if len(argv) > 1 else DEFAULT
    data = json.loads(path.read_text(encoding="utf-8"))
    ok = True
    print(f"{'trace':32} {'expected':30} {'derived':30} result")
    for t in data.get("traces", []):
        derived = derive(t)
        expected = t.get("verdict")
        errs = invariants(t, derived)
        match = derived == expected and not errs
        ok = ok and match
        print(f"{t.get('trace',''):32} {str(expected):30} {derived:30} {'OK' if match else 'FAIL ' + '; '.join(errs)}")
    print("OK" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
