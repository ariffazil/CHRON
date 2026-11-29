"""Close the uptake timeout hole: the step is bounded BELOW its systemd unit.

Measured 2026-11-30: chron-loop-closer.service allows the whole loop 180 s, while
lesson_uptake's `--timeout` defaults to 300 s and applies per command inside a
loop over every binding. One slow acceptance command could therefore outlive the
unit, and systemd's kill is not best-effort — it takes the closer down and loses
every later arrow, while the step itself is written to degrade to a WARNING.

These tests pin the bound three ways: the arithmetic, the source that must carry
it, and a real slow consumer that must be cut off and recorded.
"""

from __future__ import annotations

import inspect
import re
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import chron  # noqa: E402
from chron import chron_loop_close as lc  # noqa: E402

UNIT = Path("/etc/systemd/system/chron-loop-closer.service")


def _unit_timeout_s() -> int | None:
    if not UNIT.exists():
        return None
    m = re.search(r"^TimeoutStartSec\s*=\s*(\d+)\s*(min|s)?", UNIT.read_text(), re.M)
    if not m:
        return None
    value, unit = int(m.group(1)), (m.group(2) or "s")
    return value * 60 if unit == "min" else value


# ── 1. the arithmetic ────────────────────────────────────────────────────


def test_budget_leaves_headroom_under_the_unit():
    assert lc.UPTAKE_STEP_BUDGET_S < lc.LOOP_UNIT_TIMEOUT_S
    assert lc.LOOP_UNIT_TIMEOUT_S - lc.UPTAKE_STEP_BUDGET_S >= 60, "other arrows need room"


def test_constant_matches_the_live_unit_or_skip():
    live = _unit_timeout_s()
    if live is None:
        pytest.skip("unit file not readable; constant checked against itself only")
    assert live == lc.LOOP_UNIT_TIMEOUT_S, (
        f"unit TimeoutStartSec is {live}s but LOOP_UNIT_TIMEOUT_S says "
        f"{lc.LOOP_UNIT_TIMEOUT_S}s — the budget headroom is no longer real"
    )
    assert lc.UPTAKE_STEP_BUDGET_S < live


@pytest.mark.parametrize(
    "bindings,expected",
    [(1, 90), (3, 30), (9, 10), (30, 10)],
)
def test_per_command_timeout_fits_budget(bindings, expected):
    assert lc._uptake_per_command_timeout(bindings) == expected


def test_floor_case_is_covered_by_the_hard_ceiling():
    """More bindings than the floor allows is fine — the subprocess bound holds."""
    many = 100
    per = lc._uptake_per_command_timeout(many)
    assert per == lc.UPTAKE_MIN_PER_COMMAND_S
    assert many * per > lc.UPTAKE_STEP_BUDGET_S, "this is the case the ceiling exists for"


# ── 2. the source must carry the bound ───────────────────────────────────


def test_step_source_passes_a_bounded_timeout():
    src = inspect.getsource(lc._run_lesson_uptake)
    assert '"--timeout"' in src, "the consumer must not fall back to its 300 s default"
    assert "timeout=UPTAKE_STEP_BUDGET_S" in src, "the whole step needs its own ceiling"


def test_step_source_no_longer_calls_main_in_process():
    src = inspect.getsource(lc._run_lesson_uptake)
    assert "uptake.main(" not in src, (
        "an in-process call cannot be bounded below the unit"
    )


# ── 3. execute the hole: a slow consumer must be cut off and recorded ────


def _fake_consumer(tmp_path: Path, sleep_s: float):
    script = tmp_path / "slow_consumer.py"
    script.write_text(f"import time\ntime.sleep({sleep_s})\n")
    bindings = tmp_path / "bindings.jsonl"
    bindings.write_text("{}\n")
    executions = tmp_path / "executions.jsonl"
    executions.write_text("")
    return SimpleNamespace(
        __file__=str(script),
        DEFAULT_BINDINGS=bindings,
        DEFAULT_EXECUTIONS=executions,
        _read_jsonl=lambda p: [l for l in Path(p).read_text().splitlines() if l.strip()],
    )


def test_slow_consumer_is_cut_off_and_recorded(tmp_path, monkeypatch):
    fake = _fake_consumer(tmp_path, sleep_s=5)
    monkeypatch.setattr(chron, "lesson_uptake", fake, raising=False)
    monkeypatch.setattr(lc, "UPTAKE_STEP_BUDGET_S", 1)

    started = time.monotonic()
    out = lc._run_lesson_uptake()
    elapsed = time.monotonic() - started

    assert out["timed_out"] is True
    assert out["exit_code"] == 124
    assert out["step_budget_s"] == 1
    assert elapsed < 4, f"the ceiling did not hold: {elapsed:.1f}s for a 5s consumer"


def test_fast_consumer_is_not_marked_timed_out(tmp_path, monkeypatch):
    fake = _fake_consumer(tmp_path, sleep_s=0)
    monkeypatch.setattr(chron, "lesson_uptake", fake, raising=False)

    out = lc._run_lesson_uptake()

    assert out["timed_out"] is False
    assert out["exit_code"] == 0
    assert out["bindings"] == 1
