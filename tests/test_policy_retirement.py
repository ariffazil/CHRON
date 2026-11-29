"""Joint 3 — a gate that can only admit is not a gate.

Measured 2026-11-30 before this change:
  * `lesson-assumption_error-13` was written to the candidate ledger while its
    measured effect was IMPROVED; it now measures NOT_IMPROVED and nothing in the
    organ could withdraw it. One good measurement would have become permanent
    institutional policy.
  * the one admit-eligible policy (`RANGE_STALE_AT_MINT`) has no instrument that
    can answer its precondition at mint: 49 of 51 sub-predictions carry a
    `threshold`, but the falsifier gate writes `threshold: True` for boolean
    claims, so all 28 future threshold claims are non-market claims. A shape-only
    gate would refuse all 28 and still miss the real failure mode.

So joint 3 is two-way on evidence, and honest about what is not enforceable.
`policy_applied` stays False.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chron import chron_learn as cl  # noqa: E402
from chron import chron_loop_close as lc  # noqa: E402
from chron.chron_prediction import POLICY_ENFORCEMENT, _policy_state  # noqa: E402

POLICY_ROW = {
    "lesson_id": "lesson-test-range-stale",
    "error_type": "RANGE_STALE_AT_MINT",
    "recurrence": 2,
    "mean_brier": 0.4575,
    "status": "POLICY",
    "promotion_eligible": True,
    "fingerprint": "testfp01",
    "lesson": "Spot-check the live level before committing a range.",
}


@pytest.fixture()
def store(tmp_path, monkeypatch):
    lessons = tmp_path / "lessons.jsonl"
    lessons.write_text(json.dumps(POLICY_ROW) + "\n")
    monkeypatch.setattr(cl, "LESSONS_FILE", lessons)
    return lessons


def _rows(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


# ── retirement ───────────────────────────────────────────────────────────


def test_retirement_appends_superseded_row(store):
    row = cl.retire_policy(
        "lesson-test-range-stale",
        reason="Missing: measured_effect (NOT_IMPROVED)",
        evidence={"state": "NOT_IMPROVED"},
    )

    assert row and row["status"] == "SUPERSEDED"
    assert row["supersedes_status"] == "POLICY"
    assert row["retirement_reason"].startswith("Missing: measured_effect")
    assert row["fingerprint"] == POLICY_ROW["fingerprint"], "identity survives retirement"

    rows = _rows(store)
    assert len(rows) == 2, "append-only: the POLICY row survives as evidence"
    assert rows[-1]["fingerprint"] == POLICY_ROW["fingerprint"]
    assert cl.load_active_policies() == []


def test_retirement_fails_closed(store):
    assert cl.retire_policy("lesson-does-not-exist", reason="x") is None
    store.write_text(json.dumps({**POLICY_ROW, "status": "CANDIDATE"}) + "\n")
    assert cl.retire_policy("lesson-test-range-stale", reason="x") is None


def test_arrow_retires_a_policy_whose_effect_regressed(store, tmp_path, monkeypatch):
    ledger = tmp_path / "policy_candidates.jsonl"
    monkeypatch.setattr(lc, "POLICY_CANDIDATES_FILE", ledger)
    monkeypatch.setattr(lc, "_log_loop", lambda *a, **k: None)
    monkeypatch.setattr(lc, "get_candidates", lambda: [])
    monkeypatch.setattr(
        lc,
        "load_active_policies",
        lambda: [dict(POLICY_ROW)],
    )
    monkeypatch.setattr(
        lc,
        "_evaluate_promotion",
        lambda lesson: {
            "lesson_id": lesson["lesson_id"],
            "error_type": lesson["error_type"],
            "eligible": False,
            "reason": "Missing: measured_effect (NOT_IMPROVED)",
            "criteria": {"measured_effect": {"state": "NOT_IMPROVED", "met": False}},
        },
    )

    result = lc.arrow_memory_to_policy(dry_run=False)

    assert result["policy_status_retired"] == ["lesson-test-range-stale"]
    assert cl.load_lessons()[0]["status"] == "SUPERSEDED"


def test_arrow_leaves_an_eligible_policy_alone(store, tmp_path, monkeypatch):
    ledger = tmp_path / "policy_candidates.jsonl"
    monkeypatch.setattr(lc, "POLICY_CANDIDATES_FILE", ledger)
    monkeypatch.setattr(lc, "_log_loop", lambda *a, **k: None)
    monkeypatch.setattr(lc, "get_candidates", lambda: [])
    monkeypatch.setattr(lc, "load_active_policies", lambda: [dict(POLICY_ROW)])
    monkeypatch.setattr(
        lc,
        "_evaluate_promotion",
        lambda lesson: {"lesson_id": lesson["lesson_id"], "eligible": True},
    )

    result = lc.arrow_memory_to_policy(dry_run=False)

    assert result["policy_status_retired"] == []
    assert cl.load_lessons()[0]["status"] == "POLICY"


def test_dry_run_retires_nothing(store, tmp_path, monkeypatch):
    ledger = tmp_path / "policy_candidates.jsonl"
    monkeypatch.setattr(lc, "POLICY_CANDIDATES_FILE", ledger)
    monkeypatch.setattr(lc, "_log_loop", lambda *a, **k: None)
    monkeypatch.setattr(lc, "get_candidates", lambda: [])
    monkeypatch.setattr(lc, "load_active_policies", lambda: [dict(POLICY_ROW)])
    monkeypatch.setattr(
        lc, "_evaluate_promotion", lambda lesson: {"lesson_id": "x", "eligible": False}
    )

    result = lc.arrow_memory_to_policy(dry_run=True)

    assert result["policy_status_retired"] == []
    assert cl.load_lessons()[0]["status"] == "POLICY"


# ── honest enforcement status ────────────────────────────────────────────


def test_range_stale_policy_is_reported_enforced_at_mint(monkeypatch):
    # Consequence-gap closure (2026-11-30, "sah — tutup jurang consequence tu"):
    # the instrument now exists, so an admitted RANGE_STALE_AT_MINT policy is
    # ENFORCED_AT_MINT, not admission-only.
    monkeypatch.setattr(
        cl, "load_active_policies", lambda: [{"lesson_id": POLICY_ROW["lesson_id"]}]
    )
    state = _policy_state(lessons=[POLICY_ROW])

    assert state["policy_enforcement"] == [
        {
            "lesson_id": "lesson-test-range-stale",
            "error_class": "RANGE_STALE_AT_MINT",
            "status": "ENFORCED_AT_MINT",
        }
    ]
    # policy_applied stays False: enforcement is explicit at mint (the instrument
    # clamps the prediction), never a silent application to the calibration audit.
    assert state["policy_applied"] is False
    assert "registered for mint-time enforcement" in state["policy_note"]


def test_unregistered_error_class_is_named_not_assumed_enforced(monkeypatch):
    monkeypatch.setattr(
        cl, "load_active_policies", lambda: [{"lesson_id": "lesson-other"}]
    )
    state = _policy_state(
        lessons=[{"lesson_id": "lesson-other", "error_type": "SOMETHING_NEW"}]
    )

    assert state["policy_enforcement"][0]["status"] == "UNREGISTERED"
    assert "ADMISSION_ONLY" in state["policy_note"]


def test_registry_claims_no_phantom_instrument():
    """No entry may claim ENFORCED_AT_MINT without a check that exists."""
    for error_class, spec in POLICY_ENFORCEMENT.items():
        if spec.get("status") == "ENFORCED_AT_MINT":
            assert callable(spec.get("check")), (
                f"{error_class} claims enforcement with no callable check"
            )
