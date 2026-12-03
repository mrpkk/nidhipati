"""Значения `revoke` в коде обязаны быть объяснены в runbook.

03.12.2026: runbook перечисляет четыре исхода отзыва доступа (`revoked`, `manual_revocation_required`,
`hook_has_no_revoke`, `revoke_error:<тип>`). Клиент и оператор читают именно runbook; если код добавит пятое
значение, человек увидит незнакомое слово в ответе и в очереди отзывов.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HUB = ROOT / "nidhipati_proof" / "payment_hub"
# 03.12.2026: `revoke_error` формируется в web.py, а значения состояний — в fulfillment.py; ищем по всему пакету.
CODE = "\n".join(p.read_text(encoding="utf-8") for p in sorted(HUB.glob("*.py")))
DOC = (ROOT / "docs" / "REFUND.md").read_text(encoding="utf-8")


def _notes_in_code() -> set[str]:
    return set(re.findall(r"\"(revoked|manual_revocation_required|hook_has_no_revoke)\"", CODE))


def test_every_note_from_code_is_explained_in_the_runbook():
    notes = _notes_in_code()
    assert notes, "в коде не нашлось значений revoke — тест перестал проверять"
    missing = [n for n in sorted(notes) if n not in DOC]
    assert not missing, f"в runbook нет объяснения: {missing}"


def test_revoke_error_prefix_is_documented():
    assert "revoke_error" in CODE, "код больше не формирует revoke_error"
    assert "revoke_error" in DOC, "runbook не объясняет revoke_error"


def test_queue_script_is_named_in_the_runbook():
    assert "refund_revoke_queue.py" in DOC
    assert (ROOT / "scripts" / "refund_revoke_queue.py").exists()
