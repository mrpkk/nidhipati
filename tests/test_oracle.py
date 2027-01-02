import copy
import json
import threading
import urllib.request
from datetime import datetime, timezone

from nidhipati_proof.oracle import compliance_summary, evaluate
from nidhipati_proof.oracle_http import serve
from nidhipati_proof.sign import generate_keypair, sign_document, b64url_encode

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)


def _receipt(priv=None, amount="0.05"):
    doc = {
        "version": "pos/0.1",
        "receipt_id": "pos_oracle_0001",
        "issued_at": "2026-12-28T11:00:00Z",
        "agent": {"id": "agent://oracle/demo", "operator": "did:web:example.test",
                  "key_id": "ed25519:test"},
        "mandate": {"hash": "sha256:" + "a" * 64, "policy_id": "policy://test",
                    "expires_at": "2026-12-29T00:00:00Z"},
        "action": {"type": "refund.credit", "resource": "https://api.example.test/refunds",
                   "quote_id": "quote-1"},
        "payment": {"amount": amount, "asset": "USDC", "network": "eip155:8453",
                    "payee": "0x0000000000000000000000000000000000000001",
                    "tx_hash": "0x" + "b" * 64, "settled_at": "2026-12-28T11:00:03Z"},
        "usage": {"unit": "refund", "quantity": "1", "unit_price": amount},
        "refund": {"amount": amount, "tx_hash": None},
        "verdict": {"decision": "allow", "policy_version": "1", "reasons": ["amount_within_limit"]},
        "evidence": {"artifact_hash": "sha256:" + "c" * 64, "attestation_id": "arb:test:1"},
        "signature": {"alg": "Ed25519", "key_id": "ed25519:test", "value": ""},
    }
    return sign_document(doc, priv) if priv else doc


def _request(**kw):
    req = {
        "agent": {"id": "agent://oracle/demo", "status": "active"},
        "action": {"type": "refund.credit", "quote_id": "quote-1",
                   "payee": "0x0000000000000000000000000000000000000001",
                   "amount": "0.05"},
        "mandate": {"hash": "sha256:" + "a" * 64, "expires_at": "2026-12-29T00:00:00Z",
                    "max_amount": "0.10"},
        "asset": "USDC",
        "ledger_entries": [1],
        "trace_id": "trace-1",
    }
    req.update(kw)
    return req


def test_allow_with_valid_receipt_and_mandate():
    priv, pub = generate_keypair()
    req = _request(receipts=[_receipt(priv)], public_key=b64url_encode(pub))
    out = evaluate(req, now=NOW)
    assert out["decision"] == "allow"
    assert "receipt_verified" in out["reasons"] and "single_ledger_effect" in out["reasons"]
    assert out["audit_event"]["trace_id"] == "trace-1"
    assert out["verdict_digest"] == out["audit_event"]["verdict.digest"]


def test_amount_over_limit_denied():
    req = _request(receipts=[_receipt(priv=None)], public_key="00" * 32)
    req["action"]["amount"] = "0.20"
    assert evaluate(req, now=NOW)["decision"] == "deny"
    assert "amount_over_limit" in evaluate(req, now=NOW)["reasons"]


def test_expired_mandate_and_revocation_denied():
    assert "mandate_expired" in evaluate(_request(), now=datetime(2027, 1, 1, tzinfo=timezone.utc))["reasons"]
    assert "agent_revoked" in evaluate(_request(revocations=["agent://oracle/demo"]), now=NOW)["reasons"]
    assert "mandate_revoked" in evaluate(_request(revocations=["sha256:" + "a" * 64]), now=NOW)["reasons"]


def test_duplicate_ledger_or_created_receipts_denied():
    out = evaluate(_request(ledger_entries=[1, 2]), now=NOW)
    assert out["decision"] == "deny" and "duplicate_effect" in out["reasons"]


def test_missing_receipt_requires_approval_not_allow():
    out = evaluate(_request(), now=NOW)
    assert out["decision"] == "require_approval" and "receipt_missing" in out["reasons"]


def test_tampered_receipt_denied():
    priv, pub = generate_keypair()
    rec = copy.deepcopy(_receipt(priv))
    rec["payment"]["amount"] = "0.06"
    out = evaluate(_request(receipts=[rec], public_key=b64url_encode(pub)), now=NOW)
    assert out["decision"] == "deny" and "invalid_receipt" in out["reasons"]


def test_compliance_summary_maps_eu_ai_act():
    ev = [{"verdict.decision": "allow"}, {"verdict.decision": "deny"}, {"verdict.decision": "deny"}]
    s = compliance_summary(ev)
    assert s["events"] == 3 and s["decisions"]["deny"] == 2 and "Art.12" in " ".join(s["mapping"])


def test_http_oracle_evaluate():
    httpd = serve("127.0.0.1", 0)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as r:
            assert json.load(r)["service"] == "nidhipati-oracle"
        live = _request()
        live["mandate"]["expires_at"] = "2030-01-01T00:00:00Z"  # HTTP has no fixed `now`
        req = urllib.request.Request(f"http://127.0.0.1:{port}/oracle/evaluate",
                                     data=json.dumps(live).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=5) as r:
            data = json.load(r)
        assert data["decision"] == "require_approval"
        assert data["oracle_version"] == "oracle/0.1"
    finally:
        httpd.shutdown()
        httpd.server_close()
        t.join(timeout=5)


def test_before_payment_mode_allows_without_receipt():
    """02.01.2027: pre-payment check allows on a valid mandate; receipts stay for after."""
    out = evaluate(_request(mode="before_payment"), now=NOW)
    assert out["decision"] == "allow"
    assert out["mode"] == "before_payment"
    assert "receipt_missing" not in out["reasons"]
    assert "mandate_valid" in out["reasons"] and "amount_within_limit" in out["reasons"]


def test_before_payment_still_denies_over_limit_and_bad_payee():
    req = _request(mode="before_payment")
    req["action"]["amount"] = "0.20"
    assert evaluate(req, now=NOW)["decision"] == "deny"
    req = _request(mode="before_payment")
    req["mandate"]["allowed_payees"] = ["0x0000000000000000000000000000000000000002"]
    out = evaluate(req, now=NOW)
    assert out["decision"] == "deny" and "payee_not_allowed" in out["reasons"]


def test_default_mode_is_after_payment():
    out = evaluate(_request(), now=NOW)
    assert out["mode"] == "after_payment"


def test_operation_id_binds_amount_payee_and_attempt_id():
    """02.01.2027 (Reddit): один allow не должен переиспользоваться на другой платёж/попытку."""
    from nidhipati_proof.oracle import operation_id

    base = evaluate(_request(mode="before_payment"), now=NOW)
    assert base["attempt_id"] == ""
    other_amount = _request(mode="before_payment")
    other_amount["action"]["amount"] = "0.06"
    assert evaluate(other_amount, now=NOW)["operation_id"] != base["operation_id"]
    other_payee = _request(mode="before_payment")
    other_payee["action"]["payee"] = "0x0000000000000000000000000000000000000002"
    assert evaluate(other_payee, now=NOW)["operation_id"] != base["operation_id"]
    attempt1 = _request(mode="before_payment", attempt_id="attempt-1")
    attempt2 = _request(mode="before_payment", attempt_id="attempt-2")
    out1, out2 = evaluate(attempt1, now=NOW), evaluate(attempt2, now=NOW)
    assert out1["attempt_id"] == "attempt-1" and out1["operation_id"] != out2["operation_id"]
    assert operation_id({"agent": {"id": "a"}, "mandate": {"hash": "h"},
                         "action": {"type": "t", "quote_id": "q", "amount": "1",
                                    "payee": "p", "attempt_id": "x"}}) != operation_id(
        {"agent": {"id": "a"}, "mandate": {"hash": "h"},
         "action": {"type": "t", "quote_id": "q", "amount": "1", "payee": "p"}})
