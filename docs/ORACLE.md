# Nidhipati Live Oracle (MVP v0.1)

In-the-moment verification for an AI-agent action: **mandate + limits + receipt + ledger + revocations → allow / deny / require_approval**, with a deterministic audit event and optional Ed25519 verdict signature.

This is the runtime layer of the Agent Trust Layer (Scan → Guard → Receipt → **Oracle**).

## Copy-paste check against the live endpoint

Before spending an agent's money, call the oracle with `"mode": "before_payment"`:
a valid mandate, amount and payee get `allow`; the receipt and ledger rules apply
after payment (default `"mode": "after_payment"`).

```bash
curl -s https://rta.lat/oracle/evaluate \
  -H 'Content-Type: application/json' \
  -d '{
    "mode": "before_payment",
    "agent": {"id": "agent://acme/buyer", "status": "active"},
    "action": {"type": "refund.credit", "quote_id": "quote-1",
               "payee": "0x0000000000000000000000000000000000000001", "amount": "0.05"},
    "mandate": {"hash": "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                "expires_at": "2030-01-01T00:00:00Z", "max_amount": "0.10",
                "allowed_actions": ["refund.credit"]},
    "asset": "USDC",
    "trace_id": "demo-before-payment"
  }'
```

Live response (02.01.2027):

```json
{
  "oracle_version": "oracle/0.1",
  "policy_version": "1",
  "mode": "before_payment",
  "decision": "allow",
  "reasons": [
    "amount_within_limit",
    "mandate_valid"
  ],
  "operation_id": "e57c74c053c7025de778ac928e874f112b6f19a820961f929a46d60b54c0ad39",
  "agent_id": "agent://acme/buyer",
  "action_type": "refund.credit",
  "amount": "0.05",
  "attempt_id": "",
  "asset": "USDC",
  "receipt_verified": null,
  "ledger_effects": 0,
  "verdict_digest": "17bed13822bb737792ae29cd48304f9559ce6feda3e2b7b5b26ec9521dd3a3cd",
  "audit_event": {
    "type": "nidhipati.oracle.verdict.v1",
    "time": "2027-01-02T04:14:14Z",
    "trace_id": "demo-before-payment",
    "span_id": "",
    "service.name": "nidhipati-oracle",
    "verdict.digest": "17bed13822bb737792ae29cd48304f9559ce6feda3e2b7b5b26ec9521dd3a3cd",
    "verdict.decision": "allow",
    "verdict.reasons": [
      "amount_within_limit",
      "mandate_valid"
    ],
    "operation_id": "e57c74c053c7025de778ac928e874f112b6f19a820961f929a46d60b54c0ad39",
    "agent_id": "agent://acme/buyer"
  },
  "audit_event_sha256": "bc623ac773dddd8c846e75dab8d0d053e658e16913d187b230a8d7bf5efdcb25"
}
```

Drop `"mode"` (or set `"mode": "after_payment"`) and the same request returns
`require_approval` with `receipt_missing` until a signed receipt and ledger
evidence are supplied — that is the post-payment check.

## HTTP

Live: **https://rta.lat/oracle** (card) · `POST https://rta.lat/oracle/evaluate` (systemd `nidhipati-oracle.service`, port 8292, behind rta-tunnel).

```bash
python3 -m nidhipati_proof.oracle_http --port 8292
# GET /health | GET /oracle | POST /oracle/evaluate
```

Request (`POST /oracle/evaluate`):

```json
{
  "mode": "before_payment",
  "agent": {"id": "agent://acme/buyer", "status": "active"},
  "action": {"type": "refund.credit", "quote_id": "quote-1",
             "payee": "0x000...0001", "amount": "0.05"},
  "mandate": {"hash": "sha256:...", "expires_at": "2030-01-01T00:00:00Z",
              "max_amount": "0.10", "allowed_actions": ["refund.credit"]},
  "asset": "USDC",
  "ledger_entries": [1],
  "receipts": [{"version": "pos/0.1", "...": "..."}],
  "public_key": "base64url-or-hex",
  "revocations": ["agent://...", "sha256:..."],
  "trace_id": "otel-trace-id"
}
```

Response fields: `mode`, `decision`, `reasons`, `operation_id` (binds agent, mandate hash, action type, quote_id, amount, payee and optional attempt_id), `attempt_id`, `receipt_verified`, `ledger_effects`, `verdict_digest`, `audit_event` (OTel-friendly keys `trace_id`, `span_id`, `service.name`, `verdict.digest`, `verdict.decision`, `verdict.reasons`), `audit_event_sha256`.

Rules:
- `mode`: `"before_payment"` (aliases `before-payment`, `pre_payment`, `authorize`) skips the receipt and ledger requirements; `"after_payment"` is the default.
- `deny`: invalid request, revoked/disabled agent or mandate, expired mandate, amount over limit, disallowed action/payee/asset, invalid/tampered receipt, receipt operation/amount mismatch, duplicate ledger effects or two created receipts.
- `require_approval` (after payment only): no receipt yet, or no ledger evidence.
- `allow`: valid mandate/limit (plus, in before-payment mode, nothing else; in after-payment mode, valid signed receipt if provided and a single ledger effect).

`X-Key-Path: /tmp/opencode/keys/private.pem` on POST signs the verdict (Ed25519); key path is restricted to `/tmp/opencode` or `/media/Sruti/iamthat`.
`X-Mode: compliance` with `{"events": [...]}` returns `compliance_summary` (EU AI Act Art.12/19/26 + ISO/IEC 42001 draft mapping).

### Retries and timeouts

The oracle has no `unknown` decision and keeps no state between calls. A timeout is unknown, not failure: the caller must not treat it as a failed payment and start a new attempt.

1. Before the first call, create a stable `attempt_id` for the logical payment and store it with the returned `operation_id`.
2. On timeout or retry, send the **same** `attempt_id` (same agent, mandate, quote, amount, payee) — the oracle derives the same `operation_id`.
3. Resolve settlement by querying the payment provider or by calling the oracle in `after_payment` mode with the signed receipt and ledger evidence. Until evidence exists it returns `require_approval` (`receipt_missing` / `ledger_missing`); a second ledger effect for the same `operation_id` is denied.
4. Only start a new `attempt_id` once the first attempt is proven not settled.

Single-use enforcement and the attempt store are caller-side; the oracle is stateless and checks only the data you send.

## SDK / framework hooks (thin, no dependency)

Any agent loop can call the oracle before/after a tool call:

```python
import json, urllib.request

def oracle_check(req: dict, url="http://127.0.0.1:8292/oracle/evaluate") -> dict:
    r = urllib.request.Request(url, data=json.dumps(req).encode(),
                               headers={"Content-Type": "application/json"}, method="POST")
    return json.load(urllib.request.urlopen(r, timeout=5))

verdict = oracle_check({"mode": "before_payment", **mandate, "action": action})
if verdict["decision"] != "allow":
    raise SystemExit(verdict["reasons"])   # or queue human approval
```

- **MCP proxy / Claude Code hook**: call the same JSON before `tools/call` with `"mode": "before_payment"`; block when `decision == "deny"`, require approval on `require_approval`; attach `audit_event` to the tool result.
- **OpenAI Agents SDK**: wrap the tool function — run `oracle_check` with the agent id/quote/amount before invoking the tool; append `audit_event` to the trace.
- **LangGraph**: node `oracle_gate` between planner and tool node; route `deny` to a refusal node and `require_approval` to human-in-the-loop interrupt; use `trace_id` from the graph config.
- **KARTA Guard** produces the mandate/limits; **Nidhipati Receipt** produces the signed PoS; this oracle verifies them in the moment. **attest Scan** remains the discovery/static layer.

Honest limits: PoS v0.1 stays offline (`onchain_verified=false`); oracle checks only supplied data — no network calls, no custody, no chain query; compliance mapping is a draft, not legal advice.
