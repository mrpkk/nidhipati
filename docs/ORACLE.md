# Nidhipati Live Oracle (MVP v0.1)

In-the-moment verification for an AI-agent action: **mandate + limits + receipt + ledger + revocations → allow / deny / require_approval**, with a deterministic audit event and optional Ed25519 verdict signature.

This is the runtime layer of the Agent Trust Layer (Scan → Guard → Receipt → **Oracle**).

## HTTP

Live: **https://rta.lat/oracle** (card) · `POST https://rta.lat/oracle/evaluate` (systemd `nidhipati-oracle.service`, port 8292, behind rta-tunnel).

```bash
python3 -m nidhipati_proof.oracle_http --port 8292
# GET /health | GET /oracle | POST /oracle/evaluate
```

Request (`POST /oracle/evaluate`):

```json
{
  "agent": {"id": "agent://acme/buyer", "status": "active"},
  "action": {"type": "refund.credit", "quote_id": "quote-1",
             "payee": "0x000...0001", "amount": "0.05"},
  "mandate": {"hash": "sha256:...", "expires_at": "2026-12-29T00:00:00Z",
              "max_amount": "0.10", "allowed_actions": ["refund.credit"]},
  "asset": "USDC",
  "ledger_entries": [1],
  "receipts": [{"version": "pos/0.1", "...": "..."}],
  "public_key": "base64url-or-hex",
  "revocations": ["agent://...", "sha256:..."],
  "trace_id": "otel-trace-id"
}
```

Response fields: `decision`, `reasons`, `operation_id`, `receipt_verified`, `ledger_effects`, `verdict_digest`, `audit_event` (OTel-friendly keys `trace_id`, `span_id`, `service.name`, `verdict.digest`, `verdict.decision`, `verdict.reasons`), `audit_event_sha256`.

Rules:
- `deny`: invalid request, revoked/disabled agent or mandate, expired mandate, amount over limit, disallowed action/payee/asset, invalid/tampered receipt, receipt operation/amount mismatch, duplicate ledger effects or two created receipts.
- `require_approval`: no receipt yet, or no ledger evidence.
- `allow`: valid mandate/limit + valid signed receipt (if provided) + single ledger effect.

`X-Key-Path: /tmp/opencode/keys/private.pem` on POST signs the verdict (Ed25519); key path is restricted to `/tmp/opencode` or `/media/Sruti/iamthat`.
`X-Mode: compliance` with `{"events": [...]}` returns `compliance_summary` (EU AI Act Art.12/19/26 + ISO/IEC 42001 draft mapping).

## SDK / framework hooks (thin, no dependency)

Any agent loop can call the oracle before/after a tool call:

```python
import json, urllib.request

def oracle_check(req: dict, url="http://127.0.0.1:8292/oracle/evaluate") -> dict:
    r = urllib.request.Request(url, data=json.dumps(req).encode(),
                               headers={"Content-Type": "application/json"}, method="POST")
    return json.load(urllib.request.urlopen(r, timeout=5))

verdict = oracle_check({...mandate, action, receipts, ledger_entries...})
if verdict["decision"] != "allow":
    raise SystemExit(verdict["reasons"])   # or queue human approval
```

- **MCP proxy / Claude Code hook**: call the same JSON before `tools/call`; block when `decision == "deny"`, require approval on `require_approval`; attach `audit_event` to the tool result.
- **OpenAI Agents SDK**: wrap the tool function — run `oracle_check` with the agent id/quote/amount before invoking the tool; append `audit_event` to the trace.
- **LangGraph**: node `oracle_gate` between planner and tool node; route `deny` to a refusal node and `require_approval` to human-in-the-loop interrupt; use `trace_id` from the graph config.
- **KARTA Guard** produces the mandate/limits; **Nidhipati Receipt** produces the signed PoS; this oracle verifies them in the moment. **attest Scan** remains the discovery/static layer.

Honest limits: PoS v0.1 stays offline (`onchain_verified=false`); oracle checks only supplied data — no network calls, no custody, no chain query; compliance mapping is a draft, not legal advice.
