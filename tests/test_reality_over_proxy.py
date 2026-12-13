"""Tests for MISSION: REALITY OVER PROXY (isolated worktree repair proposal).

Covers all 6 mission invariants:
  1. Separation of execution, technical, consequence, learning, human value
  2. Fail-closed gates on stale, insufficient, duplicate, single-source, or bad-level data
  3. Recovery-aware trend classification (e.g. [1.0, 0.75, 1.0] != down)
  4. Partitioning receipts into 5 mutually exclusive classes without new aggregate score
  5. Zero eligible observations never counted as PASS or IMPROVED
  6. Preserving original historical timestamps and append-only receipts
"""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

import types

WORKTREE = Path(__file__).resolve().parent.parent


def _load_worktree_module(mod_name: str, file_name: str):
    spec = importlib.util.spec_from_file_location(mod_name, WORKTREE / file_name)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


if "chron" not in sys.modules:
    pkg = types.ModuleType("chron")
    pkg.__path__ = [str(WORKTREE)]
    sys.modules["chron"] = pkg

if str(WORKTREE) not in sys.path:
    sys.path.insert(0, str(WORKTREE))

cpr = _load_worktree_module("wt_chron_proxy_reality", "chron_proxy_reality.py")
lu = _load_worktree_module("wt_lesson_uptake", "lesson_uptake.py")
lc = _load_worktree_module("wt_chron_loop_close", "chron_loop_close.py")


# ── Requirement 3: Trend classification with explicit recovery ───────────────


def test_trend_recovery_v_shape_not_classified_down():
    assert cpr._compute_trend([1.0, 0.75, 1.0], window=5) == "flat"
    assert cpr._compute_trend([0.4, 0.2, 0.8], window=5) == "up"
    assert cpr._compute_trend([1.0, 0.7, 0.4], window=5) == "down"
    assert cpr._compute_trend([1.0], window=5) == "insufficient"


# ── Requirements 2 & 6: Read purity, timestamps, anti-false-HEALTHY gates ────


@pytest.fixture()
def pr_store(tmp_path: Path, monkeypatch):
    pairs_file = tmp_path / "proxy_reality_pairs.json"
    obs_file = tmp_path / "proxy_reality_observations.jsonl"
    monkeypatch.setattr(cpr, "DATA_DIR", tmp_path)
    monkeypatch.setattr(cpr, "PAIRS_FILE", pairs_file)
    monkeypatch.setattr(cpr, "OBSERVATIONS_FILE", obs_file)
    pairs = {
        "pr-test-pair": {
            "pair_id": "pr-test-pair",
            "organ": "TEST",
            "proxy_name": "p_metric",
            "reality_name": "r_metric",
            "divergence_threshold": 0.3,
            "last_correlation_state": "UNKNOWN",
        }
    }
    pairs_file.write_text(json.dumps(pairs, indent=2))
    obs_file.write_text("")
    return pairs_file, obs_file


def _seed_pair_obs(pr_store, rows: list[dict], pair_id: str = "pr-test-pair"):
    _, obs_file = pr_store
    lines = []
    for idx, r in enumerate(rows):
        lines.append(
            json.dumps(
                {
                    "observation_id": f"obs-{idx}",
                    "pair_id": pair_id,
                    "metric_type": r["metric_type"],
                    "value": float(r["value"]),
                    "unit": r.get("unit", "fraction"),
                    "source": r.get("source", "src_a" if r["metric_type"] == "proxy" else "src_b"),
                    "evidence_ref": r.get("evidence_ref", f"ref-{idx}"),
                    "observed_at": r["observed_at"],
                }
            )
        )
    obs_file.write_text("\n".join(lines) + "\n")


def test_observe_preserves_historical_timestamp_and_read_is_pure(pr_store):
    pairs_file, obs_file = pr_store
    hist = "2026-10-01T12:00:00Z"
    cpr.observe("pr-test-pair", "proxy", 0.9, unit="ratio", source="s1", observed_at=hist)
    rec = json.loads(obs_file.read_text().splitlines()[-1])
    assert rec["observed_at"] == hist

    before_bytes = pairs_file.read_bytes()
    out = cpr.compute_all()
    assert out["unknown"] == 1
    assert pairs_file.read_bytes() == before_bytes, "compute_all() default must be read-only"


def test_rejects_stale_unattributed_same_source_incompatible_and_low_level(pr_store):
    now = datetime(2026, 12, 14, 7, 0, tzinfo=timezone.utc)

    # 1. Stable low reality (0.3913) with flat high proxy (1.3964) != HEALTHY -> GAMING (proxy divergence, not intent)
    _seed_pair_obs(
        pr_store,
        [
            {"metric_type": "proxy", "value": 1.40, "unit": "fq_quotient", "observed_at": "2026-12-13T12:00:00Z"},
            {"metric_type": "proxy", "value": 1.3964, "unit": "fq_quotient", "observed_at": "2026-12-14T00:00:00Z"},
            {"metric_type": "reality", "value": 0.3913, "unit": "healthy_actor_fraction", "observed_at": "2026-12-13T12:00:00Z"},
            {"metric_type": "reality", "value": 0.3913, "unit": "healthy_actor_fraction", "observed_at": "2026-12-14T00:00:00Z"},
        ],
    )
    res_low = cpr.compute_correlation("pr-test-pair", now_utc=now)
    assert res_low["correlation_state"] == "GAMING"
    assert res_low["intent_inferred"] is False
    assert res_low["classification_note"] == "proxy_divergence_not_deliberate_intent"
    assert "REALITY_BELOW_ADEQUACY_FLOOR" in res_low["diagnostic_dimensions"]["blockers"]

    # 1b. Unconfigured domain floor (e.g. lower-is-better brier_score=0.22) must NOT trigger 0.50 floor
    _seed_pair_obs(
        pr_store,
        [
            {"metric_type": "proxy", "value": 0.25, "unit": "brier_score", "observed_at": "2026-12-13T12:00:00Z"},
            {"metric_type": "proxy", "value": 0.22, "unit": "brier_score", "observed_at": "2026-12-14T00:00:00Z"},
            {"metric_type": "reality", "value": 0.24, "unit": "brier_score", "observed_at": "2026-12-13T12:00:00Z"},
            {"metric_type": "reality", "value": 0.22, "unit": "brier_score", "observed_at": "2026-12-14T00:00:00Z"},
        ],
    )
    res_brier = cpr.compute_correlation("pr-test-pair", now_utc=now)
    assert res_brier["diagnostic_dimensions"]["absolute_adequacy"]["status"] == "DOMAIN_FLOOR_UNCONFIGURED"
    assert res_brier["correlation_state"] == "HEALTHY"

    # 2. Same source (not independent) + acceptable values -> capped UNKNOWN, never HEALTHY
    _seed_pair_obs(
        pr_store,
        [
            {"metric_type": "proxy", "value": 0.8, "source": "same_feeder", "observed_at": "2026-12-13T12:00:00Z"},
            {"metric_type": "proxy", "value": 0.85, "source": "same_feeder", "observed_at": "2026-12-14T00:00:00Z"},
            {"metric_type": "reality", "value": 0.8, "source": "same_feeder", "observed_at": "2026-12-13T12:00:00Z"},
            {"metric_type": "reality", "value": 0.85, "source": "same_feeder", "observed_at": "2026-12-14T00:00:00Z"},
        ],
    )
    res_same = cpr.compute_correlation("pr-test-pair", now_utc=now)
    assert res_same["correlation_state"] == "UNKNOWN"
    assert "SAME_SOURCE_NOT_INDEPENDENT" in res_same["diagnostic_dimensions"]["blockers"]

    # 3. Stale (>168h) -> UNKNOWN
    _seed_pair_obs(
        pr_store,
        [
            {"metric_type": "proxy", "value": 0.9, "observed_at": "2026-11-01T00:00:00Z"},
            {"metric_type": "proxy", "value": 0.95, "observed_at": "2026-11-02T00:00:00Z"},
            {"metric_type": "reality", "value": 0.9, "observed_at": "2026-11-01T00:00:00Z"},
            {"metric_type": "reality", "value": 0.95, "observed_at": "2026-11-02T00:00:00Z"},
        ],
    )
    res_stale = cpr.compute_correlation("pr-test-pair", now_utc=now)
    assert res_stale["correlation_state"] == "UNKNOWN"
    assert "STALE_OBSERVATIONS" in res_stale["diagnostic_dimensions"]["blockers"]

    # 4. Empty source / empty unit -> UNKNOWN
    _seed_pair_obs(
        pr_store,
        [
            {"metric_type": "proxy", "value": 0.9, "source": "", "unit": "", "observed_at": "2026-12-13T12:00:00Z"},
            {"metric_type": "proxy", "value": 0.95, "source": "", "unit": "", "observed_at": "2026-12-14T00:00:00Z"},
            {"metric_type": "reality", "value": 0.9, "observed_at": "2026-12-13T12:00:00Z"},
            {"metric_type": "reality", "value": 0.95, "observed_at": "2026-12-14T00:00:00Z"},
        ],
    )
    res_unattr = cpr.compute_correlation("pr-test-pair", now_utc=now)
    assert res_unattr["correlation_state"] == "UNKNOWN"
    assert "UNATTRIBUTED_OBSERVATION" in res_unattr["diagnostic_dimensions"]["blockers"]
    assert "INCOMPATIBLE_OR_MISSING_UNITS" in res_unattr["diagnostic_dimensions"]["blockers"]

    # 5. AAA recovery pattern [1.0, 0.75, 1.0] while proxy=[1.0, 1.0, 0.0] -> WRONG_PROXY, NOT FAILING
    _seed_pair_obs(
        pr_store,
        [
            {"metric_type": "proxy", "value": 1.0, "observed_at": "2026-12-12T00:00:00Z"},
            {"metric_type": "proxy", "value": 1.0, "observed_at": "2026-12-13T00:00:00Z"},
            {"metric_type": "proxy", "value": 0.0, "observed_at": "2026-12-14T00:00:00Z"},
            {"metric_type": "reality", "value": 1.0, "observed_at": "2026-12-12T00:00:00Z"},
            {"metric_type": "reality", "value": 0.75, "observed_at": "2026-12-13T00:00:00Z"},
            {"metric_type": "reality", "value": 1.0, "observed_at": "2026-12-14T00:00:00Z"},
        ],
    )
    res_rec = cpr.compute_correlation("pr-test-pair", now_utc=now)
    assert res_rec["reality_trend"] == "flat"
    assert res_rec["correlation_state"] == "WRONG_PROXY"

    # 6. Duplicate suppression on read leaves raw observations file untouched
    _seed_pair_obs(
        pr_store,
        [
            {"metric_type": "proxy", "value": 0.85, "observed_at": "2026-12-14T00:00:00Z"},
            {"metric_type": "proxy", "value": 0.85, "observed_at": "2026-12-14T00:00:00Z"},
            {"metric_type": "proxy", "value": 0.90, "observed_at": "2026-12-14T01:00:00Z"},
            {"metric_type": "reality", "value": 0.85, "observed_at": "2026-12-14T00:00:00Z"},
            {"metric_type": "reality", "value": 0.90, "observed_at": "2026-12-14T01:00:00Z"},
        ],
    )
    res_dup = cpr.compute_correlation("pr-test-pair", now_utc=now)
    assert res_dup["raw_observations"] == 5
    assert res_dup["deduplicated_observations"] == 4
    assert res_dup["duplicate_count"] == 1
    assert res_dup["correlation_state"] == "HEALTHY"


# ── Requirement 4: Five-way mutually exclusive receipt classification ────────


def test_receipt_stream_five_way_partition():
    records = [
        {"actor_id": "a1", "step_type": "Route", "risk_class": "T0Observe"},
        {"actor_id": "a1", "step_type": "Route", "risk_class": "T0Observe"},  # repeat
        {"actor_id": "a1", "step_type": "Verify", "mechanical_self_verify": True},
        {"actor_id": "a2", "step_type": "Verify", "mechanical_self_verify": False},
        {"actor_id": "a3", "step_type": "Execute", "risk_class": "T1Mutate"},
        {"method": "POST", "path": "/mcp", "status_code": 404, "kind": "permanent_fail"},
    ]
    out = cpr.classify_receipt_stream(records)
    assert out["total"] == 6
    assert out["counts"] == {
        "OBSERVATION": 1,
        "VERIFICATION": 1,
        "FAILED_EXECUTION": 1,
        "REPEATED_RECEIPT": 2,
        "CONSEQUENTIAL_OUTCOME": 1,
    }
    assert sum(out["counts"].values()) == out["total"]


# ── Requirements 1 & 5: Zero eligible observations != PASS / IMPROVED ────────


def test_zero_eligible_observations_separated_in_uptake_and_loop_close(tmp_path: Path, capsys, monkeypatch):
    preds = tmp_path / "predictions.jsonl"
    lessons = tmp_path / "lessons.jsonl"
    bindings = tmp_path / "bindings.jsonl"
    executions = tmp_path / "executions.jsonl"

    lessons.write_text(
        json.dumps(
            {
                "lesson_id": "lesson-range_stale_at_mint-2",
                "error_type": "RANGE_STALE_AT_MINT",
                "recurrence": 2,
                "status": "CANDIDATE",
                "created_at": "2026-11-01T12:04:57Z",
                "prediction_ids": ["pred-legacy"],
            }
        )
        + "\n"
    )
    preds.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "prediction_id": "pred-legacy",
                        "created_at": "2026-09-18T07:23:19Z",
                        "threshold_low": 65,
                        "threshold_high": 75,
                    }
                ),
                json.dumps(
                    {
                        "prediction_id": "pred-nonrange-post",
                        "created_at": "2026-11-10T00:00:00Z",
                        "claim": "Boolean non-range claim",
                    }
                ),
            ]
        )
        + "\n"
    )

    # 1. check-range-snapshot zero eligible -> result == NOT_YET_EVALUABLE (never PASS)
    rc = lu.main(
        [
            "check-range-snapshot",
            "--since",
            "2026-11-01",
            "--predictions",
            str(preds),
            "--lessons",
            str(lessons),
        ]
    )
    assert rc == lu.EXIT_OK
    snap = json.loads(capsys.readouterr().out)
    assert snap["eligible_observation_count"] == 0
    assert snap["result"] == "NOT_YET_EVALUABLE"
    assert snap["success_layers"]["execution_success"] is True
    assert snap["success_layers"]["consequence_success"] == "NOT_YET_EVALUABLE"
    assert snap["success_layers"]["learning_success"] == "NOT_YET_EVALUABLE"
    assert snap["success_layers"]["human_value"]["accepted"] is None

    # 2. lesson_uptake bind + run propagates ARMED_ZERO_ELIGIBLE_OBSERVATIONS
    cmd = (
        f"{sys.executable} {WORKTREE / 'lesson_uptake.py'} check-range-snapshot "
        f"--since 2026-11-01 --predictions {preds} --lessons {lessons}"
    )
    assert (
        lu.main(
            [
                "bind",
                "--lesson-id",
                "lesson-range_stale_at_mint-2",
                "--test-id",
                "AT-range",
                "--criterion",
                "range spot-check",
                "--since",
                "2026-11-01",
                "--lessons",
                str(lessons),
                "--predictions",
                str(preds),
                "--bindings",
                str(bindings),
                "--command",
                cmd,
            ]
        )
        == lu.EXIT_OK
    )
    assert (
        lu.main(
            [
                "run",
                "--lessons",
                str(lessons),
                "--predictions",
                str(preds),
                "--bindings",
                str(bindings),
                "--executions",
                str(executions),
            ]
        )
        == lu.EXIT_OK
    )
    ex_row = json.loads(executions.read_text().splitlines()[-1])
    assert ex_row["command_success"] is True
    assert ex_row["governance_verdict"] == "ARMED_ZERO_ELIGIBLE_OBSERVATIONS"
    assert ex_row["success_layers"]["consequence_success"] == "NOT_YET_EVALUABLE"

    # 3. chron_loop_close._measured_effect must NOT count unrelated non-range predictions as IMPROVED
    import chron.chron_prediction as cp

    verified_rows = [
        {
            "prediction_id": "pred-legacy",
            "verdict": "VERIFIED_INCORRECT",
            "error_type": "RANGE_STALE_AT_MINT",
            "verified_at": "2026-10-06T09:00:00Z",
        },
        {
            "prediction_id": "pred-nonrange-post",
            "verdict": "VERIFIED_CORRECT",
            "error_type": None,
            "verified_at": "2026-11-15T09:00:00Z",
        },
        {
            "prediction_id": "pred-nonrange-post-2",
            "verdict": "VERIFIED_CORRECT",
            "error_type": None,
            "verified_at": "2026-11-16T09:00:00Z",
        },
    ]
    monkeypatch.setattr(cp, "get_verified", lambda limit=10000: verified_rows)
    monkeypatch.setattr(cp, "load_predictions", lambda: json.loads(json.dumps([json.loads(l) for l in preds.read_text().splitlines()])))
    eff = lc._measured_effect(
        {
            "lesson_id": "lesson-range_stale_at_mint-2",
            "error_type": "RANGE_STALE_AT_MINT",
            "created_at": "2026-11-01T12:04:57Z",
        }
    )
    assert eff["state"] == "NOT_YET_EVALUABLE"
    assert eff["met"] is False
    assert eff["evidence"]["eligible_after"] == 0
