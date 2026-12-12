"""Regression test for CHRON Admission Control: audience='arif' requires explicit human_witness_approved."""

from __future__ import annotations

import pytest
import chron_prediction as cp


@pytest.fixture(autouse=True)
def _isolate_chron_paths(tmp_path, monkeypatch) -> None:
    """Keep test writes off /root/chron/data so CI runners and live store stay clean."""
    monkeypatch.setattr(cp, "PREDICTIONS_FILE", tmp_path / "predictions.jsonl")
    monkeypatch.setattr(cp, "CALIBRATION_FILE", tmp_path / "calibration.json")


def test_audience_arif_without_explicit_approval_flips_to_unbound() -> None:
    pred = cp.create_prediction(
        claim="Automated probe check",
        expected_outcome="ok",
        confidence=0.6,
        horizon="7d",
        verify_at="2026-12-20T00:00:00Z",
        source="test",
        audience="arif",
    )
    assert pred["status"] == "UNBOUND"
    assert pred["binding"] == "NO_MACHINE_PROBE"


def test_audience_arif_with_explicit_approval_stays_active_human_witness() -> None:
    pred = cp.create_prediction(
        claim="Consequential human outcome",
        expected_outcome="confirmed",
        confidence=0.6,
        horizon="7d",
        verify_at="2026-12-20T00:00:00Z",
        source="test",
        audience="arif",
        human_witness_approved=True,
    )
    assert pred["status"] == "ACTIVE"
    assert pred["binding"] == "HUMAN_WITNESS"
