"""Tests for the lesson_uptake → loop-closer wiring (2026-11-30).

Ratified: "sah — wire lesson_uptake into loop closer". The acceptance-test
consumer existed but was unscheduled; it now joins the existing 07:15 closer.
These tests pin: measured delta, dry-run skip, fail-soft (warning not error),
and the preserved contract (TEST RESULT only, human_acceptance null, no lesson
mutation).
"""
from chron import chron_loop_close as lc
from chron import lesson_uptake as uptake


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


def test_run_lesson_uptake_measures_delta(tmp_path, monkeypatch):
    ex = tmp_path / "exec.jsonl"
    uptake._append_jsonl(ex, _row(True))  # one pre-existing witness row
    monkeypatch.setattr(uptake, "DEFAULT_EXECUTIONS", ex)

    def fake_main(argv):
        assert argv == ["run"]
        uptake._append_jsonl(ex, _row(True))
        return 0

    monkeypatch.setattr(uptake, "main", fake_main)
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
    monkeypatch.setattr(uptake, "DEFAULT_EXECUTIONS", ex)

    def fake_main(argv):
        uptake._append_jsonl(ex, _row(False))
        return 0  # cmd_run returns OK even when a test fails; the fail is data

    monkeypatch.setattr(uptake, "main", fake_main)
    out = lc._run_lesson_uptake()
    assert out["executions_new"] == 1
    assert out["tests_passed"] == 0
    assert out["tests_failed"] == 1


def test_run_lesson_uptake_no_bindings(tmp_path, monkeypatch):
    ex = tmp_path / "exec.jsonl"
    monkeypatch.setattr(uptake, "DEFAULT_EXECUTIONS", ex)
    monkeypatch.setattr(uptake, "main", lambda argv: 0)
    out = lc._run_lesson_uptake()
    assert out["executions_new"] == 0
    assert out["tests_passed"] == 0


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
