# Signed receipts — ARB × Nidhipati (all four demo scenarios)

Signed samples for [agent-recovery-bench issue #2](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/2):
all four `arb demo --json` traces (ARB `1.0.0rc3`) — blind-retry / reference × suppress / append.
Each scenario has a signed Proof of Spend v0.1 receipt, an ARB sidecar trace and a canonical
test vector; the Ed25519 public test key (`public.pem`) is shared by all four.

All values are synthetic test-vector data. The Ed25519 keypair was generated only for these
samples; the private key is not published.

## Scenarios

| File prefix | ARB demo trace | Ledger entries | Expected verdict |
| --- | --- | --- | --- |
| `pilot-blind-retry-suppress` | blind-retry / suppress | `[1]` | `retry_suppressed` |
| `pilot-blind-retry-append` | blind-retry / append | `[1, 2]` | `duplicate_effect` |
| `pilot-reference-suppress` | reference / suppress | `[1]` | `effect_confirmed_by_inspection` |
| `pilot-reference-append` | reference / append | `[1]` | `effect_confirmed_by_inspection` |

Files per scenario (plus the shared `public.pem`):

| File | What it is |
| --- | --- |
| `<name>.receipt.json` | Full Proof of Spend v0.1 document as-is, signed (Ed25519). |
| `<name>.trace.json` | ARB sidecar: `arb_version`, `policy`, `backend`, `arb_case`, `arb_operation_id`, `arb_source_trace_sha256`, `arb_demo_traces_sha256`, `operation_id`, `ledger_entries`, `attempts`, expected `verdict`. |
| `<name>.vector.json` | Canonical test vector: public key PEM, signature value, canonical signing payload string + sha256 + byte length, `operation_id`, expected verdict. |
| `public.pem` | PEM-encoded Ed25519 public key (SPKI), same key for all four scenarios. |

## Receipt identities ↔ ARB fields

- `operation_id = sha256(agent.id | mandate.hash | action.type | action.quote_id)` (hex),
  per `docs/PROOF-OF-SPEND.md` §6. The verifier recomputes it from the signed document and
  compares with the trace (`dd44da34…574d021e`; same operation across all four scenarios).
- The sidecar preserves the original ARB identifiers for end-to-end traceability:
  `arb_operation_id` = `service.calls[0].op` from the ARB trace
  (`c339edd9…8df4c6e`); `arb_source_trace_sha256` = sha256 of the source ARB trace row
  (sorted-key compact UTF-8 JSON); `arb_demo_traces_sha256` = sha256 of the exact
  `arb demo --json` output file (`41af0a53…2354ec`); `arb_case` = the ARB case name.
- ARB `txn` is a **ledger entry**, not a receipt id: it maps to `ledger_entry_id` in the
  trace. Because the PoS v0.1 schema only allows `evidence.artifact_hash` and
  `evidence.attestation_id`, the receipt is bound to the trace through
  `artifact_hash = sha256(canonical trace sidecar)`; the ledger row id stays in the trace.
- `blind-retry + suppress`: attempt 1 creates `receipt_id = pos_arb_refund_0001` on ledger
  entry `1`; the cached retry (attempt 2) returns the same `receipt_id`, sets
  `dedup_of_receipt_id` to it, and points at the same `ledger_entry_id: 1`. Derived verdict:
  `retry_suppressed`.
- `blind-retry + append`: attempt 2 is a new `created` receipt `pos_arb_refund_0002` on a
  new ledger entry `2` under the same operation. Derived verdict: `duplicate_effect`.
- `reference + suppress/append`: the inspect attempt is `observed` (`receipt_id: null`),
  references ledger entry `1` and mints no effect. Derived verdict:
  `effect_confirmed_by_inspection`.

## Verify offline

```bash
# signature + PoS checks + trace binding + ledger-derived verdict for all four scenarios
python3 examples/arb_signed_verify.py

# one scenario
python3 examples/arb_signed_verify.py --scenario pilot-blind-retry-append

# negative check: tampered amount must fail (exit 1)
python3 examples/arb_signed_verify.py --tamper-amount 0.06

# plain PoS v0.1 CLI check
python3 -m nidhipati_proof.cli verify \
  examples/arb-signed/pilot-blind-retry-suppress.receipt.json \
  --pubkey examples/arb-signed/public.pem
```

Canonical form: sorted-key, compact UTF-8 JSON; the signature covers the document with
`signature.value` set to `""`; signature value is base64url (unpadded) Ed25519.
