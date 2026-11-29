"""Event ownership crosses the intake door and reaches the prediction.

Measured defect (2026-11-30): `chron_create_event` took no author, so 0 of 202
events carried one; `generate_from_chron_events` therefore stamped every
prediction with the module path, per-actor calibration held only UNATTRIBUTED
rows, and the BL12 routing penalty could never fire (routable_actors=0).

These tests exercise both ends of that edge, plus the fail-closed rule that
keeps an audience token from being mistaken for an author.
"""

from __future__ import annotations

import inspect
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:  # package layout (server.py imports `chron.*`)
    from chron.chron_prediction import (
        _event_author,
        generate_from_chron_events,
        resolve_caller_actor,
    )
    from chron import server as chron_server
except ImportError:  # pragma: no cover - flat layout
    from chron_prediction import _event_author, generate_from_chron_events, resolve_caller_actor
    import server as chron_server

MODULE_PATH = "chron_prediction.generate_from_chron_events"


def _store(tmp_path: Path) -> Path:
    p = tmp_path / "chron_events.json"
    p.write_text(json.dumps({"events": []}))
    return p


def _create(monkeypatch, store: Path, **overrides):
    monkeypatch.setattr(chron_server, "CHRON_EVENTS_STORE", store)
    kwargs = dict(
        event_id="test-owner-1",
        title="Ownership crosses the intake door",
        target_date="2026-12-15",
        kind="OBSERVATION",
        confidence="CONFIRMED",  # non-forecast: no falsifier gate involved
    )
    kwargs.update(overrides)
    return chron_server.chron_create_event(**kwargs)


def _written(store: Path) -> dict:
    return json.loads(store.read_text())["events"][0]


# ── End 1: intake ────────────────────────────────────────────────────────


def test_intake_stamps_the_resolved_lane_root(tmp_path, monkeypatch):
    store = _store(tmp_path)
    out = _create(monkeypatch, store, actor="333-agi/FI-003")

    assert out["created"] is True
    assert out["created_by"] == "333-agi"
    ev = _written(store)
    assert ev["created_by"] == "333-agi", "sub-vehicle must roll up to its lane root"
    assert ev["requested_actor"] == "333-agi/FI-003"


def test_intake_never_invents_an_identity(tmp_path, monkeypatch):
    store = _store(tmp_path)
    out = _create(monkeypatch, store, actor="arif")

    assert out["created_by"] is None
    ev = _written(store)
    assert "created_by" not in ev, "'arif' is an audience scope, not an author"
    assert ev["requested_actor"] == "arif", "the raw request must survive"


def test_intake_without_actor_is_byte_compatible(tmp_path, monkeypatch):
    store = _store(tmp_path)
    out = _create(monkeypatch, store)

    assert out["created_by"] is None
    ev = _written(store)
    assert "created_by" not in ev
    assert "requested_actor" not in ev


# ── End 2: prediction mint inherits the author ───────────────────────────


@pytest.mark.parametrize(
    "event,actor,expected",
    [
        ({"created_by": "333-agi"}, None, "333-agi"),
        ({"created_by": "333-agi/dynamic-gate"}, None, "333-agi"),
        ({"created_by": "kimi-code/FI-008"}, None, "kimi-code"),
        ({"created_by": "333-agi"}, "hermes-asi", "hermes-asi"),  # explicit pass actor wins
        ({"created_by": "arif"}, None, MODULE_PATH),  # audience token is not authorship
        ({"created_by": "someone-unregistered"}, None, MODULE_PATH),
        ({}, None, MODULE_PATH),
    ],
)
def test_event_author_precedence(event, actor, expected):
    assert _event_author(event, actor) == expected


def test_resolver_is_fail_closed():
    assert resolve_caller_actor("") is None
    assert resolve_caller_actor(None) is None
    assert resolve_caller_actor("both") is None
    assert resolve_caller_actor("333-agi/anything") == "333-agi"


def test_generator_uses_the_event_author_at_both_emission_sites():
    """Pins the wiring: a silent revert to the module-path-only stamp fails here."""
    src = inspect.getsource(generate_from_chron_events)
    assert src.count("created_by=_event_author(event, actor)") == 2
    assert "resolve_caller_actor(actor)" not in src, "the event hop is bypassed"
