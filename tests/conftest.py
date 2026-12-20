"""Pytest path isolation so tests always import the checkout under test."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

CHRON_ROOT = Path(__file__).resolve().parent.parent

if str(CHRON_ROOT) not in sys.path:
    sys.path.insert(0, str(CHRON_ROOT))
if str(CHRON_ROOT.parent) not in sys.path:
    sys.path.insert(1, str(CHRON_ROOT.parent))

if "chron" not in sys.modules:
    spec = importlib.util.spec_from_file_location(
        "chron",
        str(CHRON_ROOT / "__init__.py"),
        submodule_search_locations=[str(CHRON_ROOT)],
    )
    if spec and spec.loader:
        mod = importlib.util.module_from_spec(spec)
        sys.modules["chron"] = mod
        spec.loader.exec_module(mod)


# ── ZEN-REALITY-CLOSURE-20261220: live-store isolation ──────────────────────────
# Witnessed: on 2026-12-13 the admission-control fixtures ("test", "Consequential
# human outcome") were appended to the LIVE /root/chron/data/predictions.jsonl when
# this suite ran on the deployed host — five junk predictions in the production ledger.
# Under pytest the live store is now off-limits: CHRON_STORE_DIR is set before any
# chron import, and every path constant is redirected to a tmp dir before each test.
# Set CHRON_ALLOW_LIVE_STORE=1 only for an intentional, operator-run data repair.
import os as _os
import tempfile as _tempfile

if not _os.environ.get("CHRON_ALLOW_LIVE_STORE"):
    _os.environ["CHRON_STORE_DIR"] = _tempfile.mkdtemp(prefix="chron-test-store-")

_PATH_CONSTANTS = {
    "PREDICTIONS_FILE": "predictions.jsonl",
    "VERIFICATION_LOG": "verification_log.jsonl",
    "ATTEMPTS_LOG": "verification_attempts.jsonl",
    "CALIBRATION_FILE": "calibration.json",
    "CHRON_EVENTS": "chron_events.json",
}
_PATH_MODULES = (
    "chron_prediction",
    "chron.chron_prediction",
    "chron_verify",
    "chron.chron_verify",
    "chron_attention_debt",
    "chron.chron_attention_debt",
    "chron_ledger_integrity",
    "chron.chron_ledger_integrity",
    "server",
    "chron.server",
    "chron_learn",
    "chron.chron_learn",
    "chron_briefing",
    "chron.chron_briefing",
    "chron_gut_override",
    "chron.chron_gut_override",
    "chron_cron_verify",
    "chron.chron_cron_verify",
    "verify_due",
    "chron.verify_due",
    "chron_early_falsifier_scan",
    "chron.chron_early_falsifier_scan",
    "chron_timing_audit",
    "chron.chron_timing_audit",
)


import pytest as _pytest  # noqa: E402


@_pytest.fixture(autouse=True)
def _isolate_live_store(tmp_path, monkeypatch):
    if _os.environ.get("CHRON_ALLOW_LIVE_STORE"):
        yield
        return
    store = tmp_path / "chron-store"
    for name in _PATH_MODULES:
        mod = sys.modules.get(name)
        if mod is None:
            continue
        for const, fname in _PATH_CONSTANTS.items():
            if hasattr(mod, const):
                monkeypatch.setattr(mod, const, store / fname)
    yield
