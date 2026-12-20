"""INADMISSIBLE closure + live-store isolation (ZEN-REALITY-CLOSURE-20261220).

Witnessed defect: on 2026-12-13 this suite's admission-control fixtures
("test", "Consequential human outcome") were appended to the LIVE production ledger
because tests did not isolate data paths. These tests pin both halves of the fix:
tests can never write to /root/chron, and a junk record can be closed append-only
without touching calibration.
"""

from __future__ import annotations

import json

import chron_prediction as cp


def _write_pred(pid: str, claim: str = "test", **kw) -> dict:
    rec = {
        "prediction_id": pid,
        "claim": claim,
        "expected_outcome": "ok",
        "confidence": 0.6,
        "verify_at": "2026-12-20T00:00:00Z",
        "status": "ACTIVE",
        "source": "test",
        "created_at": "2026-12-12T19:18:27Z",
        **kw,
    }
    cp.PREDICTIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(cp.PREDICTIONS_FILE, "a") as f:
        f.write(json.dumps(rec) + "\n")
    return rec


def test_live_store_is_off_limits_under_pytest():
    for p in (cp.PREDICTIONS_FILE, cp.VERIFICATION_LOG):
        assert not str(p).startswith("/root/chron"), (
            f"test would write the live store: {p}"
        )


def test_canonical_verdict_recognises_inadmissible():
    assert cp._canonical_verdict({"verdict": "INADMISSIBLE"}) == cp.VERDICT_INADMISSIBLE
    assert (
        cp._canonical_verdict({"resolution_class": "INADMISSIBLE_ADMISSION"})
        == cp.VERDICT_INADMISSIBLE
    )
    assert cp._canonical_verdict({"verdict": "UNVERIFIABLE"}) == cp.VERDICT_UNVERIFIABLE
    assert cp.VERDICT_INADMISSIBLE in cp._RESOLVED
    assert cp.VERDICT_INADMISSIBLE not in cp._DECISIVE


def test_closed_inadmissible_leaves_active_but_is_unscored_and_birth_is_preserved():
    _write_pred("pred-junk-1")
    _write_pred("pred-live-2", claim="A real falsifiable claim about tomorrow's close")
    before = cp.PREDICTIONS_FILE.read_bytes()
    with open(cp.VERIFICATION_LOG, "a") as f:
        f.write(
            json.dumps(
                {
                    "verification_id": "vrf-1",
                    "prediction_id": "pred-junk-1",
                    "verdict": "INADMISSIBLE",
                    "resolution_class": "INADMISSIBLE_ADMISSION",
                    "brier_score": None,
                }
            )
            + "\n"
        )

    active = {p["prediction_id"] for p in cp.get_active()}
    assert "pred-junk-1" not in active, "closed-at-admission must leave the active set"
    assert "pred-live-2" in active, "closure of one record must not touch its neighbour"
    assert "pred-junk-1" in cp.resolved_ids()
    assert "pred-junk-1" not in cp.decided_ids(), (
        "INADMISSIBLE is unscored — never a Brier input"
    )
    assert cp.PREDICTIONS_FILE.read_bytes() == before, (
        "birth record must be preserved byte-for-byte"
    )


def test_admission_stamps_trivial_and_test_mints_without_dropping_them():
    ok, missing = cp._admissibility(
        {"claim": "test", "confidence": 0.6, "verify_at": "x", "source": "test"}
    )
    assert ok is False
    assert "trivial_claim" in missing and "test_source" in missing

    ok2, missing2 = cp._admissibility(
        {
            "claim": "Brent closes above 75 USD on Friday",
            "confidence": 0.6,
            "verify_at": "x",
            "falsifier": "closes at or below 75",
            "verifier_method": "BNM reference",
            "source": "chron_events",
        }
    )
    assert ok2 is True, missing2


def test_mcp_tool_closes_idempotently_and_requires_evidence(monkeypatch):
    import chron.chron_episode as ce
    import chron.server as srv

    monkeypatch.setattr(ce, "predict_from_prediction", lambda pred: None)

    class _Store:
        def __init__(self):
            self.rows = []

        def append(self, ep):
            self.rows.append(ep)

    store = _Store()
    monkeypatch.setattr(srv, "get_store", lambda: store)
    tool = getattr(srv.chron_close_inadmissible, "fn", srv.chron_close_inadmissible)
    _write_pred("pred-junk-3")
    why = "test fixture leaked into the live ledger"

    r0 = tool("pred-junk-3", why, "")
    assert r0["_is_error"] and r0["error_code"] == "EVIDENCE_REQUIRED"

    r1 = tool("pred-junk-3", why, "tests/test_admission_control_human_witness.py")
    assert r1["status"] == "INADMISSIBLE" and r1["still_active"] is False

    r2 = tool("pred-junk-3", why, "same-ref")
    assert r2["status"] == "ALREADY_CLOSED", "closure must be idempotent"

    r3 = tool("pred-missing", why, "ref")
    assert r3["_is_error"] and r3["error_code"] == "PREDICTION_NOT_FOUND"

    latest = cp.load_verifications()["pred-junk-3"]
    assert latest["verdict"] == "INADMISSIBLE" and latest["brier_score"] is None
    assert latest["resolution_class"] == "INADMISSIBLE_ADMISSION"
