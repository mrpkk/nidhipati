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
from nidhipati_proof.canonical import canonical_text  # noqa: E402


def test_signed_pilot_verifies():
    assert arb_signed_verify.check() == []


def test_tampered_amount_fails_signature():
    problems = arb_signed_verify.check(tamper_amount="0.06")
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


def test_vector_matches_signed_receipt():
    receipt = json.loads((SIGNED / "pilot-blind-retry-suppress.receipt.json").read_text(encoding="utf-8"))
    vector = json.loads((SIGNED / "pilot-blind-retry-suppress.vector.json").read_text(encoding="utf-8"))
    payload_doc = copy.deepcopy(receipt)
    payload_doc["signature"]["value"] = ""
    payload = canonical_text(payload_doc)
    assert vector["signing_payload_canonical"] == payload
    assert vector["signing_payload_sha256"] == hashlib.sha256(payload.encode("utf-8")).hexdigest()
    assert vector["signature_value"] == receipt["signature"]["value"]
    assert vector["public_key_pem"] == (SIGNED / "public.pem").read_text(encoding="utf-8")


def test_cli_exit_codes():
    script = str(EXAMPLES / "arb_signed_verify.py")
    ok = subprocess.run([sys.executable, script], cwd=ROOT, capture_output=True, text=True)
    assert ok.returncode == 0 and "RESULT: OK" in ok.stdout
    bad = subprocess.run([sys.executable, script, "--tamper-amount", "0.06"], cwd=ROOT, capture_output=True, text=True)
    assert bad.returncode == 1 and "RESULT: FAILED" in bad.stdout
