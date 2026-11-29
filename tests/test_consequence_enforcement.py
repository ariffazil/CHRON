"""Consequence-gap closure: mint-time enforcement of an admitted policy.

Order: "sah — tutup jurang consequence tu" (2026-11-30). Before this, an admitted
POLICY was annotation only (policy_applied=False) and no decision consumed it.
These tests exercise the hole itself: an admitted RANGE_STALE_AT_MINT policy must
clamp an un-spot-checked market range at mint, must NOT refuse boolean claims
(the false-gate trap), and must do nothing without an admitted policy.
"""
import pytest

from chron import chron_prediction as cp
from chron import chron_learn as cl


ADMITTED = [{"lesson_id": "lesson-range_stale_at_mint-2",
             "status": "POLICY", "error_type": "RANGE_STALE_AT_MINT"}]


def _pred(claim, confidence=0.9, snap=None):
    return {"claim": claim, "expected_outcome": "", "confidence": confidence,
            "evidence_snapshot": snap or []}


def test_admitted_policy_clamps_stale_market_range(monkeypatch):
    monkeypatch.setattr(cl, "load_active_policies", lambda: ADMITTED)
    p = _pred("Brent crude between 65 and 75 USD")
    fired = cp._enforce_range_stale_at_mint(p)
    assert fired is True
    assert p["confidence"] == cp.RANGE_STALE_ENFORCEMENT_CEILING
    assert p["policy_enforced"] == ["RANGE_STALE_AT_MINT"]
    assert p["_range_policy_clamped"] is True


def test_boolean_claim_not_refused(monkeypatch):
    # The false-gate trap: a shape-only gate would refuse the 28 future boolean
    # threshold claims. The subject classifier must exclude them.
    monkeypatch.setattr(cl, "load_active_policies", lambda: ADMITTED)
    p = _pred("LHDN will not extend the SVDP deadline above 2027")
    fired = cp._enforce_range_stale_at_mint(p)
    assert fired is False
    assert p["confidence"] == 0.9
    assert "policy_enforced" not in p


def test_market_range_with_mint_evidence_not_clamped(monkeypatch):
    # Spot-check satisfied: a MARKET_PROBE snapshot means the range was checked.
    monkeypatch.setattr(cl, "load_active_policies", lambda: ADMITTED)
    p = _pred("Brent crude between 65 and 75 USD",
              snap=[{"evidence_class": "MARKET_PROBE", "level": 98.3}])
    fired = cp._enforce_range_stale_at_mint(p)
    assert fired is False
    assert p["confidence"] == 0.9


def test_no_admitted_policy_no_enforcement(monkeypatch):
    # The invariant: a CANDIDATE lesson (not admitted) never enforces.
    monkeypatch.setattr(cl, "load_active_policies", lambda: [])
    p = _pred("Brent crude between 65 and 75 USD")
    fired = cp._enforce_range_stale_at_mint(p)
    assert fired is False
    assert p["confidence"] == 0.9
    assert "policy_enforced" not in p


def test_create_prediction_applies_enforcement_at_birth(monkeypatch):
    captured = {}
    monkeypatch.setattr(cl, "load_active_policies", lambda: ADMITTED)
    monkeypatch.setattr(cp, "save_prediction", lambda pred: captured.update(pred))
    monkeypatch.setattr(cp, "_emit_ariflow_predict", lambda pred: None)
    import chron.chron_episode as ce
    monkeypatch.setattr(ce, "predict_from_prediction", lambda pred: None)
    cp.create_prediction(
        claim="Brent crude between 65 and 75 USD",
        expected_outcome="Brent settles in range",
        confidence=0.9,
        verify_at="2026-12-31T00:00:00Z",
    )
    assert captured["confidence"] == cp.RANGE_STALE_ENFORCEMENT_CEILING
    assert captured["policy_enforced"] == ["RANGE_STALE_AT_MINT"]


def test_registry_marks_enforced_at_mint():
    assert cp.POLICY_ENFORCEMENT["RANGE_STALE_AT_MINT"]["status"] == "ENFORCED_AT_MINT"
    assert cp.POLICY_ENFORCEMENT["RANGE_STALE_AT_MINT"]["instrument"] == "_enforce_range_stale_at_mint"
