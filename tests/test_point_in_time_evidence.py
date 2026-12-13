"""Regression test — point-in-time price evidence (2026-12-14).

WHY: verify_due.py used to drop the observation timestamp that WEALTH already
returns, so a price fetched during verification could be scored against a
resolution window that had already closed (measured 2026-12-13 on
pred-a1210fe9e53c: canonical evidence 2026-09-24T06:30+08 for a "23 Sept" claim,
plus a later attempt row scoring it from a 13-days-later live price).

The module under test is loaded by PATH so this same file can be run against the
pre-patch bytes to prove it fails before the change and passes after:

    CHRON_VERIFY_DUE_PATH=/tmp/verify_due_prepatch.py python3 -m pytest tests/test_point_in_time_evidence.py
    python3 -m pytest tests/test_point_in_time_evidence.py
"""
import importlib.util
import json
import os

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGET = os.environ.get("CHRON_VERIFY_DUE_PATH", os.path.join(REPO, "verify_due.py"))


def load_module(path=TARGET):
    spec = importlib.util.spec_from_file_location("verify_due_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def wealth_result(price, observed_at, symbol="XBRENT", staleness="LIVE"):
    """A WEALTH capital_market shaped MCP result (content[0].text = JSON string)."""
    payload = {
        "result": {
            "snapshot": {
                "ticker": {"symbol": symbol, "price": price, "timestamp": observed_at},
            }
        },
        "_freshness": {"staleness_class": staleness, "cache_age_seconds": 0},
    }
    return {"result": {"content": [{"type": "text", "text": json.dumps(payload)}]}}


PRED = {"prediction_id": "pred-test-pite", "verify_at": "2026-09-23T23:59:59+08:00",
        "threshold_low": 65, "threshold_high": 75}


def test_extractor_keeps_the_observation_timestamp():
    mod = load_module()
    ev = mod.extract_price_evidence_from_wealth(
        wealth_result(98.30, "2026-09-24T06:30:43+08:00"))
    assert ev is not None
    assert ev["price"] == 98.30
    assert ev["observed_at"] == "2026-09-24T06:30:43+08:00"
    assert ev["instrument"] == "XBRENT"
    assert ev["evidence_class"] == "LIVE_FETCH"


def test_window_is_derived_from_verify_at():
    mod = load_module()
    start, end = mod._resolution_window(PRED)
    assert str(start).startswith("2026-09-23 23:59:59")
    assert (end - start).total_seconds() == 24 * 3600


def test_window_is_none_without_a_due_moment():
    mod = load_module()
    assert mod._resolution_window({"prediction_id": "x"}) is None


def test_observation_inside_window_binds():
    mod = load_module()
    assert mod._observed_in_window("2026-09-24T06:30:43+08:00", mod._resolution_window(PRED)) is True


def test_observation_thirteen_days_later_is_refused():
    mod = load_module()
    assert mod._observed_in_window("2026-10-06T08:57:20+08:00", mod._resolution_window(PRED)) is False


def test_missing_observation_or_window_is_refused():
    mod = load_module()
    assert mod._observed_in_window(None, mod._resolution_window(PRED)) is False
    assert mod._observed_in_window("2026-09-24T06:30:43+08:00", None) is False


def test_brent_scores_only_when_bound(monkeypatch):
    mod = load_module()
    monkeypatch.setattr(mod, "wealth_call", lambda tool, args: wealth_result(98.30, "2026-09-24T06:30:43+08:00"))
    correct, observed = mod.verify_brent_range(PRED)
    assert correct is False                      # 98.30 outside 65-75
    assert "observed_at=2026-09-24T06:30:43+08:00" in observed
    assert "evidence_class=LIVE_FETCH" in observed
    assert mod.LAST_EVIDENCE[PRED["prediction_id"]]["observed_at"] == "2026-09-24T06:30:43+08:00"


def test_brent_refuses_to_score_a_late_price(monkeypatch):
    """The reproduced defect: a price fetched 13 days after the window must not score."""
    mod = load_module()
    monkeypatch.setattr(mod, "wealth_call", lambda tool, args: wealth_result(100.54, "2026-10-06T08:57:20+08:00"))
    correct, observed = mod.verify_brent_range(PRED)
    assert correct is None                       # no verdict, no score written
    assert "point_in_time_unbound" in observed
    assert PRED["prediction_id"] not in mod.LAST_EVIDENCE


def test_ron95_refuses_when_no_window_declared(monkeypatch):
    mod = load_module()
    monkeypatch.setattr(mod, "wealth_call", lambda tool, args: wealth_result(2.05, "2026-09-23T22:31:40+08:00", symbol="RON95"))
    correct, observed = mod.verify_ron95_price({"prediction_id": "pred-no-window", "threshold": 2.05})
    assert correct is None
    assert "point_in_time_unbound" in observed
