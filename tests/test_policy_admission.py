"""Joint 2 — a promoted lesson must actually LAND as an admitted policy.

Measured before this change (2026-11-30):
  * the promotion gate worked — a dry run promoted `lesson-range_stale_at_mint-2`
    on recurrence 2 with measured effect IMPROVED — but the arrow wrote only to
    policy_candidates.jsonl, which had no reader anywhere in the organ;
  * nothing ever wrote `status: "POLICY"`, so load_active_policies() was
    structurally dead and its docstring justified the emptiness with criterion 3,
    dropped on 2026-09-21.

These tests pin the repair, and pin that admission never masquerades as
enforcement: `policy_applied` must stay False.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chron import chron_learn as cl  # noqa: E402
from chron import chron_loop_close as lc  # noqa: E402
from chron.chron_prediction import _policy_state, policy_gate_note  # noqa: E402

CANDIDATE = {
    "lesson_id": "lesson-test-range-stale",
    "error_type": "RANGE_STALE_AT_MINT",
    "recurrence": 2,
    "mean_brier": 0.4575,
    "status": "CANDIDATE",
    "promotion_eligible": True,
    "fingerprint": "testfp01",
    "lesson": "Spot-check the live level before committing a range.",
}


@pytest.fixture()
def store(tmp_path, monkeypatch):
    lessons = tmp_path / "lessons.jsonl"
    lessons.write_text(json.dumps(CANDIDATE) + "\n")
    monkeypatch.setattr(cl, "LESSONS_FILE", lessons)
    return lessons


def _rows(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def test_admission_appends_policy_row_and_keeps_the_fingerprint(store):
    row = cl.promote_lesson(
        CANDIDATE["lesson_id"],
        candidate_id="polcand-lesson-test-range-stale",
        criteria={"recurrence": {"value": 2, "met": True}},
        promoted_by="chron-loop-closer",
        admission_evidence={"state": "IMPROVED"},
    )

    assert row and row["status"] == "POLICY"
    assert row["supersedes_status"] == "CANDIDATE"
    assert row["promoted_by"] == "chron-loop-closer"
    assert row["policy_candidate_id"] == "polcand-lesson-test-range-stale"

    rows = _rows(store)
    assert len(rows) == 2, "append-only: the CANDIDATE row survives as evidence"
    assert rows[-1]["fingerprint"] == CANDIDATE["fingerprint"], (
        "fingerprint must survive, or extract_lessons could resurrect it"
    )


def test_effective_store_shows_one_lesson_at_policy(store):
    cl.promote_lesson(
        CANDIDATE["lesson_id"],
        candidate_id="polcand-x",
        criteria={},
        promoted_by="chron-loop-closer",
    )
    effective = cl.load_lessons()
    assert len(effective) == 1
    assert effective[0]["status"] == "POLICY"
    assert [l["lesson_id"] for l in cl.load_active_policies()] == [CANDIDATE["lesson_id"]]


def test_admission_is_idempotent_and_fails_closed(store):
    args = dict(candidate_id="polcand-x", criteria={}, promoted_by="chron-loop-closer")
    assert cl.promote_lesson(CANDIDATE["lesson_id"], **args) is not None
    assert cl.promote_lesson(CANDIDATE["lesson_id"], **args) is None, "already POLICY"
    assert cl.promote_lesson("lesson-does-not-exist", **args) is None

    # A blind lesson names no cause, so there is nothing to admit.
    store.write_text(
        json.dumps({**CANDIDATE, "lesson_id": "lesson-blind", "error_type": "UNKNOWN"}) + "\n"
    )
    assert cl.promote_lesson("lesson-blind", **args) is None


def test_arrow_lands_both_the_proposal_and_the_admission(store, tmp_path, monkeypatch):
    ledger = tmp_path / "policy_candidates.jsonl"
    monkeypatch.setattr(lc, "POLICY_CANDIDATES_FILE", ledger)
    monkeypatch.setattr(lc, "_log_loop", lambda *a, **k: None)
    monkeypatch.setattr(lc, "get_candidates", lambda: [dict(CANDIDATE)])
    monkeypatch.setattr(
        lc,
        "_evaluate_promotion",
        lambda lesson: {
            "lesson_id": lesson["lesson_id"],
            "error_type": lesson["error_type"],
            "recurrence": lesson["recurrence"],
            "eligible": True,
            "reason": "Meets all criteria",
            "criteria": {"measured_effect": {"state": "IMPROVED", "met": True}},
        },
    )

    result = lc.arrow_memory_to_policy(dry_run=False)

    assert result["policy_candidates_written"] == 1
    assert result["policy_status_admitted"] == [CANDIDATE["lesson_id"]]
    assert len(_rows(ledger)) == 1, "the proposal ledger still receives its row"
    assert cl.load_lessons()[0]["status"] == "POLICY"


def test_dry_run_writes_neither_artifact(store, tmp_path, monkeypatch):
    ledger = tmp_path / "policy_candidates.jsonl"
    monkeypatch.setattr(lc, "POLICY_CANDIDATES_FILE", ledger)
    monkeypatch.setattr(lc, "_log_loop", lambda *a, **k: None)
    monkeypatch.setattr(lc, "get_candidates", lambda: [dict(CANDIDATE)])
    monkeypatch.setattr(
        lc,
        "_evaluate_promotion",
        lambda lesson: {
            "lesson_id": lesson["lesson_id"],
            "error_type": lesson["error_type"],
            "recurrence": lesson["recurrence"],
            "eligible": True,
            "criteria": {"measured_effect": {"state": "IMPROVED", "met": True}},
        },
    )

    result = lc.arrow_memory_to_policy(dry_run=True)

    assert result["policy_status_admitted"] == []
    assert not ledger.exists()
    assert cl.load_lessons()[0]["status"] == "CANDIDATE"


def test_policy_state_records_admission_without_claiming_application(monkeypatch):
    monkeypatch.setattr(
        cl, "load_active_policies", lambda: [{"lesson_id": "lesson-test-range-stale"}]
    )
    state = _policy_state(
        lessons=[
            {
                "lesson_id": "lesson-test-range-stale",
                "error_type": "RANGE_STALE_AT_MINT",
            }
        ]
    )

    assert state["policy_active_ids"] == ["lesson-test-range-stale"]
    # Admission is not SILENT enforcement. The instrument enforces explicitly at
    # mint (consequence-gap closure 2026-11-30), so the audit guard stays False.
    assert state["policy_applied"] is False, "admission is not silent enforcement"
    assert "ADMITTED to POLICY" in state["policy_note"]
    assert "registered for mint-time enforcement" in state["policy_note"], "instrument registered, said plainly"
    assert lc.CRITERION_3_DROPPED in state["policy_note"], "dropped criterion still named"


def test_note_is_unchanged_when_nothing_is_admitted():
    note = policy_gate_note([])
    assert "ADMITTED" not in note
    assert lc.CRITERION_3_DROPPED in note
    assert "no lesson is applied as policy" in note
