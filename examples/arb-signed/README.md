# Signed receipt pilot — ARB × Nidhipati (`blind-retry + suppress`)

First signed sample for [agent-recovery-bench issue #2](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/2):
the **suppress + blind-retry** demo trace (`arb demo --json`, ARB version `1.0.0rc3`), two
credited refund attempts with one ledger effect, one reused receipt.

All values are synthetic test-vector data. The Ed25519 keypair was generated only for this
sample; the private key is not published.

## Files

| File | What it is |
| --- | --- |
| `pilot-blind-retry-suppress.receipt.json` | Full Proof of Spend v0.1 document as-is, signed (Ed25519). |
| `public.pem` | PEM-encoded Ed25519 public key (SPKI). |
| `pilot-blind-retry-suppress.trace.json` | ARB sidecar: `arb_version`, `operation_id`, `ledger_entries`, `attempts`, expected `verdict`. |
| `pilot-blind-retry-suppress.vector.json` | Canonical test vector: public key PEM, signature value, canonical signing payload string + sha256 + byte length, `operation_id`, expected verdict. |

## Receipt identities ↔ ARB fields

- `operation_id = sha256(agent.id | mandate.hash | action.type | action.quote_id)` (hex),
  per `docs/PROOF-OF-SPEND.md` §6. The verifier recomputes it from the signed document and
  compares with the trace (`dd44da34…574d021e`).
- ARB `txn` is a **ledger entry**, not a receipt id: it maps to `ledger_entry_id` in the
  trace (`ledger_entries: [1]`). It repeats on a cached retry. Because the PoS v0.1 schema
  allows only `evidence.artifact_hash` and `evidence.attestation_id`, the receipt is bound
  to the trace through `artifact_hash = sha256(canonical trace)`; the row id itself stays in
  the trace sidecar.
- `receipt_id` = `pos_arb_refund_0001` is created by attempt 1 (`result: created`). The cached
  retry (attempt 2, `result: cached`) returns the same `receipt_id`, sets
  `dedup_of_receipt_id` to it, and points at the same `ledger_entry_id: 1`. Both replies say
  `credited`; only the ledger shows that the retry was suppressed.
- Derived outcome from `ledger_entries` + `attempts` alone: `retry_suppressed` (one ledger
  entry, no `observed` attempt, cached retry reuses the original receipt).

## Verify offline

```bash
# signature + PoS checks + trace binding + ledger-derived verdict
python3 examples/arb_signed_verify.py

# negative check: tampered amount must fail (exit 1)
python3 examples/arb_signed_verify.py --tamper-amount 0.06

# plain PoS v0.1 CLI check
python3 -m nidhipati_proof.cli verify \
  examples/arb-signed/pilot-blind-retry-suppress.receipt.json \
  --pubkey examples/arb-signed/public.pem
```

Canonical form: sorted-key, compact UTF-8 JSON; the signature covers the document with
`signature.value` set to `""`; signature value is base64url (unpadded) Ed25519.
