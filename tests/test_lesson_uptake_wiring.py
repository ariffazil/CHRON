"""Tests for the lesson_uptake → loop-closer wiring (2026-11-30).

Ratified: "sah — wire lesson_uptake into loop closer". The acceptance-test
consumer existed but was unscheduled; it now joins the existing 07:15 closer.
These tests pin: measured delta, dry-run skip, fail-soft (warning not error),
and the preserved contract (TEST RESULT only, human_acceptance null, no lesson
mutation).

AMENDED 2026-11-30 (timeout fix): the step now runs the consumer as a bounded
subprocess instead of calling `uptake.main()` in-process, because an in-process
call cannot be cut off below the systemd unit's 180 s. The three delta tests
below previously pinned that mechanism by monkeypatching `uptake.main`; they now
pin the same CONTRACT through a fake consumer script. What is asserted —
delta measured from the registry, passes and failures counted from the rows —
is unchanged.
"""
import json
from pathlib import Path
from types import SimpleNamespace

import chron
from chron import chron_loop_close as lc
from chron import lesson_uptake as uptake

_FAKE_CONSUMER = """
import json, os
path = os.environ["FAKE_EXEC"]
row = json.loads(os.environ["FAKE_ROW"])
with open(path, "a") as f:
    f.write(json.dumps(row) + "\\n")
"""


def _row(success=True):
    return {
        "execution_id": "exec-test",
        "command_success": success,
        "governance_verdict": "TEST_PASSED_AWAITING_HUMAN"
        if success
        else "TEST_FAILED_REVIEW",
        "human_acceptance": None,
        "lesson_mutated": False,
    }


def _install_fake_consumer(tmp_path, exec_path, monkeypatch, success=True, body=None):
    """Point the step at a script that behaves like the consumer's child."""
    script = tmp_path / "fake_consumer.py"
    script.write_text(body if body is not None else _FAKE_CONSUMER)
    bindings = tmp_path / "bindings.jsonl"
    bindings.write_text("{}\n" if body is None else "")
    fake = SimpleNamespace(
        __file__=str(script),
        DEFAULT_BINDINGS=bindings,
        DEFAULT_EXECUTIONS=exec_path,
        _read_jsonl=lambda p: (
            [json.loads(l) for l in Path(p).read_text().splitlines() if l.strip()]
            if Path(p).exists()
            else []
        ),
    )
    monkeypatch.setattr(chron, "lesson_uptake", fake, raising=False)
    monkeypatch.setenv("FAKE_EXEC", str(exec_path))
    monkeypatch.setenv("FAKE_ROW", json.dumps(_row(success)))
    return fake


def test_run_lesson_uptake_measures_delta(tmp_path, monkeypatch):
    ex = tmp_path / "exec.jsonl"
    uptake._append_jsonl(ex, _row(True))  # one pre-existing witness row
    _install_fake_consumer(tmp_path, ex, monkeypatch, success=True)

    out = lc._run_lesson_uptake()
    assert out["executions_before"] == 1
    assert out["executions_after"] == 2
    assert out["executions_new"] == 1
    assert out["tests_passed"] == 1
    assert out["tests_failed"] == 0
    assert out["exit_code"] == 0
    # contract: a TEST RESULT, never acceptance, never a lesson mutation
    assert out["human_acceptance"] is None
    assert out["lesson_mutated"] is False


def test_run_lesson_uptake_counts_failed_test(tmp_path, monkeypatch):
    ex = tmp_path / "exec.jsonl"
    _install_fake_consumer(tmp_path, ex, monkeypatch, success=False)

    out = lc._run_lesson_uptake()
    assert out["executions_new"] == 1
    assert out["tests_passed"] == 0
    assert out["tests_failed"] == 1


def test_run_lesson_uptake_no_bindings(tmp_path, monkeypatch):
    ex = tmp_path / "exec.jsonl"
    # a consumer with nothing bound prints and appends nothing
    _install_fake_consumer(tmp_path, ex, monkeypatch, body="raise SystemExit(0)\n")

    out = lc._run_lesson_uptake()
    assert out["executions_new"] == 0
    assert out["tests_passed"] == 0
    assert out["bindings"] == 0


def test_lesson_uptake_step_dry_run_skips(monkeypatch):
    called = []
    monkeypatch.setattr(uptake, "main", lambda argv: called.append(argv) or 0)
    out = lc._lesson_uptake_step(True)
    assert out["status"] == "SKIPPED_DRY_RUN"
    assert called == []  # a dry pass must not run the consumer


def test_lesson_uptake_step_fail_soft_is_warning_not_error(monkeypatch):
    lc.WARNINGS.clear()

    def boom():
        raise RuntimeError("uptake blew up")

    monkeypatch.setattr(lc, "_run_lesson_uptake", boom)
    out = lc._lesson_uptake_step(False)
    assert out["status"] == "ERROR"
    assert "uptake blew up" in out["error"]
    assert any(w["step"] == "lesson_uptake" for w in lc.WARNINGS)


def test_lesson_uptake_step_success_returns_result(monkeypatch):
    sentinel = {"arrow": "x", "executions_new": 3}
    monkeypatch.setattr(lc, "_run_lesson_uptake", lambda: sentinel)
    out = lc._lesson_uptake_step(False)
    assert out is sentinel
