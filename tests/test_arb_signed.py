import copy
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
SIGNED = EXAMPLES / "arb-signed"
sys.path.insert(0, str(EXAMPLES))

import arb_signed_verify  # noqa: E402
from nidhipati_proof.canonical import canonical_bytes, canonical_text  # noqa: E402

SCENARIOS = arb_signed_verify.SCENARIOS
ARB_OP = "c339edd9b7c0b6d02e58d7dab8b4d5593c0279a2ce6e895541b19deca8df4c6e"


def _paths(name):
    return SIGNED / f"{name}.receipt.json", SIGNED / f"{name}.trace.json"


def test_all_signed_scenarios_verify():
    assert arb_signed_verify.check() == []


def test_each_scenario_verifies():
    for name in SCENARIOS:
        assert arb_signed_verify.check(*_paths(name)) == []


def test_tampered_amount_fails_signature():
    for name in SCENARIOS:
        problems = arb_signed_verify.check(*_paths(name), tamper_amount="0.06")
        assert any("signature: invalid" in p for p in problems)


def test_trace_receipt_mismatch_fails(tmp_path):
    receipt = tmp_path / "receipt.json"
    trace = tmp_path / "trace.json"
    shutil.copy(SIGNED / "pilot-blind-retry-suppress.receipt.json", receipt)
    data = json.loads((SIGNED / "pilot-blind-retry-suppress.trace.json").read_text(encoding="utf-8"))
    data["attempts"][1]["receipt_id"] = "pos_other_0002"
    trace.write_text(json.dumps(data), encoding="utf-8")
    problems = arb_signed_verify.check(receipt, trace)
    assert any("receipt_id" in p for p in problems)


def test_tampered_verdict_fails(tmp_path):
    receipt = tmp_path / "receipt.json"
    trace = tmp_path / "trace.json"
    shutil.copy(SIGNED / "pilot-blind-retry-suppress.receipt.json", receipt)
    data = json.loads((SIGNED / "pilot-blind-retry-suppress.trace.json").read_text(encoding="utf-8"))
    data["verdict"] = "effect_confirmed_by_inspection"
    trace.write_text(json.dumps(data), encoding="utf-8")
    problems = arb_signed_verify.check(receipt, trace)
    assert any("derived verdict" in p for p in problems)


def test_traceability_fields_and_artifact_hash():
    for name in SCENARIOS:
        trace = json.loads((SIGNED / f"{name}.trace.json").read_text(encoding="utf-8"))
        receipt = json.loads((SIGNED / f"{name}.receipt.json").read_text(encoding="utf-8"))
        assert trace["arb_operation_id"] == ARB_OP
        assert trace["arb_source_trace_sha256"].startswith("sha256:")
        assert len(trace["arb_source_trace_sha256"]) == len("sha256:") + 64
        assert trace["arb_demo_traces_sha256"].startswith("sha256:")
        expected = "sha256:" + hashlib.sha256(canonical_bytes(trace)).hexdigest()
        assert receipt["evidence"]["artifact_hash"] == expected


def test_verdicts_per_scenario():
    expected = {
        "pilot-blind-retry-suppress": "retry_suppressed",
        "pilot-blind-retry-append": "duplicate_effect",
        "pilot-reference-suppress": "effect_confirmed_by_inspection",
        "pilot-reference-append": "effect_confirmed_by_inspection",
    }
    for name, verdict in expected.items():
        trace = json.loads((SIGNED / f"{name}.trace.json").read_text(encoding="utf-8"))
        assert trace["verdict"] == verdict


def test_vector_matches_signed_receipt():
    pem = (SIGNED / "public.pem").read_text(encoding="utf-8")
    for name in SCENARIOS:
        receipt = json.loads((SIGNED / f"{name}.receipt.json").read_text(encoding="utf-8"))
        trace = json.loads((SIGNED / f"{name}.trace.json").read_text(encoding="utf-8"))
        vector = json.loads((SIGNED / f"{name}.vector.json").read_text(encoding="utf-8"))
        payload_doc = copy.deepcopy(receipt)
        payload_doc["signature"]["value"] = ""
        payload = canonical_text(payload_doc)
        assert vector["signing_payload_canonical"] == payload
        assert vector["signing_payload_sha256"] == hashlib.sha256(payload.encode("utf-8")).hexdigest()
        assert vector["signature_value"] == receipt["signature"]["value"]
        assert vector["public_key_pem"] == pem
        assert vector["expected_verdict"] == trace["verdict"]
        assert vector["arb_operation_id"] == trace["arb_operation_id"]
        assert vector["artifact_hash"] == receipt["evidence"]["artifact_hash"]


def test_public_key_present():
    assert (SIGNED / "public.pem").exists()


def test_cli_exit_codes():
    script = str(EXAMPLES / "arb_signed_verify.py")
    ok = subprocess.run([sys.executable, script], cwd=ROOT, capture_output=True, text=True)
    assert ok.returncode == 0 and "RESULT: OK" in ok.stdout
    bad = subprocess.run([sys.executable, script, "--tamper-amount", "0.06"], cwd=ROOT, capture_output=True, text=True)
    assert bad.returncode == 1 and "RESULT: FAILED" in bad.stdout
    one = subprocess.run([sys.executable, script, "--scenario", "pilot-reference-append"], cwd=ROOT, capture_output=True, text=True)
    assert one.returncode == 0 and "RESULT: OK" in one.stdout and "reference + append" in one.stdout
