"""Nidhipati Live Oracle — in-the-moment verdict for an AI-agent action.

Input: mandate, action, optional signed PoS receipt(s), ledger entries, revocations.
Output: allow / deny / require_approval with reasons, operation_id, a signed-or-hashed
audit event (OpenTelemetry-friendly fields), and optional Ed25519 verdict signature.

Pure deterministic function: no network, no file system, no custody.
"""
from __future__ import annotations

import copy
import hashlib
import json
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from .canonical import canonical_bytes, canonical_text
from .sign import b64url_encode, sign_document, verify_signature
from .verify import verify_document

ORACLE_VERSION = "oracle/0.1"


def _dec(v: Any) -> Decimal | None:
    try:
        return Decimal(str(v))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _parse_time(v: Any) -> datetime | None:
    if not isinstance(v, str) or not v:
        return None
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d


def _hex_sha(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def operation_id(doc: dict[str, Any]) -> str:
    """Id of one exact attempt: agent, mandate, action type, quote, amount, payee, attempt_id.

    Раньше не включал сумму/получателя/attempt_id — одно и то же allow могло относиться
    к двум разным платежам. 02.01.2027: привязка усилена (ответ на вопрос с Reddit);
    attempt_id (если передан) делает разрешение одноразовым на уровне вызывающего.
    """
    agent = doc.get("agent") or {}
    mandate = doc.get("mandate") or {}
    action = doc.get("action") or {}
    payment = doc.get("payment") or {}
    amount = action.get("amount")
    if amount is None:
        amount = payment.get("amount", "")
    payee = action.get("payee")
    if payee in (None, ""):
        payee = payment.get("payee", "")
    attempt_id = action.get("attempt_id") or doc.get("attempt_id") or ""
    parts = [
        agent.get("id", ""),
        mandate.get("hash", ""),
        action.get("type", ""),
        action.get("quote_id", ""),
        "" if amount is None else str(amount),
        str(payee or ""),
        str(attempt_id or ""),
    ]
    return hashlib.sha256("|".join(map(str, parts)).encode("utf-8")).hexdigest()


def evaluate(request: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    """Evaluate one action request.

    Required shape:
      {"agent": {"id": "..."}, "action": {"type": "...", "quote_id": "...",
       "payee": "0x...", "amount": "0.05"}, "mandate": {"hash": "...",
       "expires_at": "ISO", "max_amount": "0.10"}, "asset": "USDC"}
    Optional: receipts [PoS], public_key (hex/b64url), ledger_entries [..],
    revocations [agent_id or mandate.hash], trace_id, policy_version.
    """
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    req = copy.deepcopy(request) if isinstance(request, dict) else {}
    reasons: list[str] = []
    decision = "allow"

    def deny(reason: str) -> None:
        nonlocal decision
        decision = "deny"
        if reason not in reasons:
            reasons.append(reason)

    def need_approval(reason: str) -> None:
        nonlocal decision
        if decision == "allow":
            decision = "require_approval"
        if reason not in reasons:
            reasons.append(reason)

    agent = req.get("agent") if isinstance(req.get("agent"), dict) else {}
    action = req.get("action") if isinstance(req.get("action"), dict) else {}
    mandate = req.get("mandate") if isinstance(req.get("mandate"), dict) else {}
    # 02.01.2027: before-payment check returns allow on a valid mandate/amount/payee
    # without a receipt; receipt/ledger rules stay for after_payment (default).
    mode_raw = str(req.get("mode") or req.get("phase") or "after_payment").strip().lower()
    before_payment = mode_raw in ("before_payment", "before-payment", "pre_payment", "authorize")
    mode = "before_payment" if before_payment else "after_payment"
    agent_id = str(agent.get("id") or "")
    mandate_hash = str(mandate.get("hash") or "")
    action_type = str(action.get("type") or "")
    quote_id = str(action.get("quote_id") or "")
    payee = str(action.get("payee") or "")
    amount = _dec(action.get("amount"))
    if not (agent_id and mandate_hash and action_type and quote_id and payee and amount is not None):
        deny("invalid_request")
    elif amount is not None and amount <= 0:
        deny("amount_must_be_positive")

    # identity / mandate lifecycle
    revocations = set(map(str, req.get("revocations") or []))
    if agent_id and agent_id in revocations:
        deny("agent_revoked")
    if mandate_hash and mandate_hash in revocations:
        deny("mandate_revoked")
    if str(agent.get("status", "active")).lower() in ("revoked", "disabled", "suspended"):
        deny("agent_status_" + str(agent.get("status")).lower())
    if str(mandate.get("status", "active")).lower() in ("revoked", "disabled"):
        deny("mandate_status_" + str(mandate.get("status")).lower())
    expires = _parse_time(mandate.get("expires_at"))
    if not expires or expires <= now:
        deny("mandate_expired")
    max_amount = _dec(mandate.get("max_amount")) if mandate.get("max_amount") is not None else None
    if max_amount is not None and amount is not None and amount > max_amount:
        deny("amount_over_limit")
    allowed_actions = mandate.get("allowed_actions")
    if isinstance(allowed_actions, list) and allowed_actions and action_type not in allowed_actions:
        deny("action_not_allowed")
    allowed_payees = mandate.get("allowed_payees")
    if isinstance(allowed_payees, list) and allowed_payees and payee not in allowed_payees:
        deny("payee_not_allowed")
    allowed_assets = req.get("allowed_assets")
    asset = req.get("asset") or (req.get("payment") or {}).get("asset")
    if isinstance(allowed_assets, list) and allowed_assets and asset and asset not in allowed_assets:
        deny("asset_not_allowed")

    # optional signed receipt verification
    receipts = req.get("receipts") or []
    if not isinstance(receipts, list):
        receipts = []
    pubkey = req.get("public_key")
    receipt_ok = None
    if receipts:
        receipt_ok = True
        if not pubkey:
            receipt_ok = False
            deny("public_key_required")
        else:
            for rec in receipts:
                res = verify_document(rec, pubkey, now=now)
                if not res.ok:
                    receipt_ok = False
                    deny("invalid_receipt")
                    break
                if operation_id(rec) != operation_id({
                    "agent": {"id": agent_id},
                    "mandate": {"hash": mandate_hash},
                    "action": {"type": action_type, "quote_id": quote_id,
                               "amount": action.get("amount"), "payee": payee,
                               "attempt_id": req.get("attempt_id") or action.get("attempt_id") or ""},
                }):
                    receipt_ok = False
                    deny("receipt_operation_mismatch")
                    break
                rec_amount = _dec((rec.get("payment") or {}).get("amount"))
                if rec_amount is not None and amount is not None and rec_amount != amount:
                    receipt_ok = False
                    deny("receipt_amount_mismatch")
                    break
    elif not before_payment:
        need_approval("receipt_missing")

    ledger = req.get("ledger_entries") or []
    distinct_ledger = {x for x in ledger if x is not None}
    if len(distinct_ledger) > 1:
        deny("duplicate_effect")
    attempts = req.get("attempts") or []
    created_receipts = [a.get("receipt_id") for a in attempts if isinstance(a, dict)
                        and a.get("result") == "created" and a.get("receipt_id")]
    if len(set(created_receipts)) > 1:
        deny("duplicate_effect")
    if not distinct_ledger and not receipts and not before_payment:
        need_approval("no_ledger_evidence")

    if decision == "allow":
        reasons.extend(["mandate_valid", "amount_within_limit"])
        if receipt_ok:
            reasons.append("receipt_verified")
        if len(distinct_ledger) == 1:
            reasons.append("single_ledger_effect")

    attempt_id = str(action.get("attempt_id") or req.get("attempt_id") or "")
    op = operation_id({"agent": {"id": agent_id}, "mandate": {"hash": mandate_hash},
                       "action": {"type": action_type, "quote_id": quote_id,
                                  "amount": action.get("amount"), "payee": payee,
                                  "attempt_id": attempt_id}})
    verdict_body = {
        "oracle_version": ORACLE_VERSION,
        "policy_version": str(req.get("policy_version") or "1"),
        "mode": mode,
        "decision": decision,
        "reasons": sorted(dict.fromkeys(reasons)),
        "operation_id": op,
        "agent_id": agent_id,
        "action_type": action_type,
        "amount": str(action.get("amount") if action.get("amount") is not None else ""),
        "attempt_id": attempt_id,
        "asset": asset,
        "receipt_verified": receipt_ok,
        "ledger_effects": len(distinct_ledger),
    }
    verdict_digest = _hex_sha(verdict_body)
    event = {
        "type": "nidhipati.oracle.verdict.v1",
        "time": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "trace_id": req.get("trace_id") or "",
        "span_id": req.get("span_id") or "",
        "service.name": "nidhipati-oracle",
        "verdict.digest": verdict_digest,
        "verdict.decision": decision,
        "verdict.reasons": verdict_body["reasons"],
        "operation_id": op,
        "agent_id": agent_id,
    }
    out = dict(verdict_body)
    out["verdict_digest"] = verdict_digest
    out["audit_event"] = event
    out["audit_event_sha256"] = _hex_sha(event)

    private_key = req.get("_private_key")
    if private_key:
        signed = sign_document({"verdict": verdict_body, "digest": verdict_digest,
                                "signature": {"alg": "Ed25519", "key_id": "ed25519:oracle",
                                              "value": ""}}, private_key)
        out["signature"] = signed["signature"]
        out["signed_payload_digest"] = _hex_sha(verdict_body)
    return out


def compliance_summary(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Compact audit summary for EU AI Act Art.12/19/26 & ISO 42001 evidence packs."""
    decisions: dict[str, int] = {}
    for e in events:
        d = str((e or {}).get("verdict.decision") or (e or {}).get("decision") or "unknown")
        decisions[d] = decisions.get(d, 0) + 1
    return {
        "standard": "EU AI Act Art.12/19/26 + ISO/IEC 42001 audit-trail mapping (draft)",
        "events": len(events),
        "decisions": decisions,
        "total_deny": decisions.get("deny", 0),
        "total_require_approval": decisions.get("require_approval", 0),
        "mapping": {
            "Art.12 record-keeping": "audit_event + canonical JSONL log (>=6 months retention)",
            "Art.19 automatically generated logs": "oracle audit_event with trace_id/span_id and digest",
            "Art.26 deployer monitoring": "deny/require_approval counters and signed verdicts",
            "ISO 42001": "policy_version, decision, reasons, operation_id per event",
        },
    }
