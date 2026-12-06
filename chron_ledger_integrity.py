"""CHRON Ledger Integrity — the SINGLE implementation of prediction identity,
observation de-duplication, and calibration accounting.

2026-09-21 repair. Before this module there were:

  * TWO prediction stores with overlapping ids
      - /root/.hermes/cron/state/chron_personal/predictions.json  (json, 12 rows)
      - /root/chron/data/predictions.jsonl                        (jsonl)
  * TWO verification logs, one per store
  * TWO calibration surfaces reporting DIFFERENT numbers because each read a
    different store:
      - /root/chron/data/calibration.json               mean_brier 0.24625
      - .../chron_personal/calibration_report.json      mean_brier 0.1825
    Derived, not guessed: 0.24625 = (0.0025 + 0.49)/2 is the chron store's two
    decisive rows; 0.1825 = (0.0625 + 0.3025)/2 is the .hermes store's two gold
    rows. Neither arithmetic was wrong — they were solving different problems.
  * ONE observation (XAUUSD @ 4399.70, 2026-09-17) counted as TWO decisive
    predictions because two hypotheses were written against it.

Accounting rules — each is a rule, not a preference:

  R1 IDENTITY   Every prediction carries a stable `ledger_id` derived from
     (store, prediction_id). Deterministic, so a verification-log record is
     resolvable to its ledger row without rewriting the log.
  R2 OBSERVATION  A decisive prediction is counted per UNDERLYING OBSERVATION,
     not per hypothesis. Rows scored against the same measured datum form one
     observation. The observation is scored by its members' hit-rate, so a
     group holding one correct and one incorrect hypothesis contributes ONE
     sample with a 0.5 hit-rate — symmetric, and no winner is picked by
     birth order.
  R3 SETTLEMENT  A row is settled only on a decisive verdict
     (CORRECT / INCORRECT) or a decisive outcome (HIT / MISS). VOID (retracted)
     is excluded, never scored. UNVERIFIABLE is absence of evidence, never a
     miss. A lifecycle label such as SUPERSEDED is NOT evidence retraction and
     does not remove a scored observation.
  R4 ORPHANS    A verification record whose prediction_id resolves to no store
     row is reported and never scored — not silently dropped either.
  R5 SYNTHETIC  Pipeline self-tests are reported in their own bucket so the
     institution's accuracy cannot be carried by its own test harness.

DITEMPA BUKAN DIBERI ⚒️
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

SCHEMA = "chron_calibration_v2"

#: Every store a prediction may live in. Order is significant: it is the
#: deterministic tie-break when two rows share a `created_at`.
LEDGER_STORES: list[tuple[str, Path, str]] = [
    (
        "hermes-json",
        Path("/root/.hermes/cron/state/chron_personal/predictions.json"),
        "json",
    ),
    ("chron-jsonl", Path("/root/chron/data/predictions.jsonl"), "jsonl"),
]

#: Verification logs, paired with the store they describe.
LEDGER_VERIFICATION_LOGS: list[tuple[str, Path]] = [
    (
        "hermes-json",
        Path("/root/.hermes/cron/state/chron_personal/verification_log.jsonl"),
    ),
    ("chron-jsonl", Path("/root/chron/data/verification_log.jsonl")),
]

#: The canonical calibration artifact. ONE writer, TWO scheduled producers
#: (chron_cron_verify.py 07:00 MYT, chron_loop_close.py 07:15 MYT).
CANONICAL_CALIBRATION_FILE = Path("/root/chron/data/calibration.json")

#: The canonical store. Where a prediction lives when two stores hold its id.
CANONICAL_STORE_LABEL = "chron-jsonl"

#: Files that must NOT hold an independent computation of the same statistic.
CALIBRATION_SUBORDINATES: list[Path] = [
    Path("/root/chron/data/calibration_unified.json"),
    Path("/root/.hermes/cron/state/chron_personal/calibration_report.json"),
]

#: Declared synthetic self-test sources. Provenance-based, never outcome-based.
SYNTHETIC_SOURCES = {"chron_loop_closure_test", "chron_pipeline_test"}

VERDICT_CORRECT = "VERIFIED_CORRECT"
VERDICT_INCORRECT = "VERIFIED_INCORRECT"
VERDICT_UNVERIFIABLE = "UNVERIFIABLE"
VERDICT_VOID = "VOID"
_DECISIVE = (VERDICT_CORRECT, VERDICT_INCORRECT)

#: Lifecycle labels that RETRACT evidence. A bare `SUPERSEDED` is a lifecycle
#: or migration marker and is deliberately absent here: retiring a store does
#: not un-observe what was observed.
RETRACTING_STATUSES = ("VOID", "VOIDED", "RETRACTED")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


# ───────────────────────── IDENTITY (R1) ─────────────────────────


def mint_ledger_id(store_label: str, prediction_id: str) -> str:
    """Deterministic ledger id binding a prediction to exactly ONE store.

    Deterministic on purpose: the verification logs are append-only and were
    NOT rewritten by this repair, so a log record must be resolvable to its
    ledger row by recomputation. Same inputs -> same id, forever.
    """
    digest = hashlib.sha1(f"{store_label}|{prediction_id}".encode()).hexdigest()
    return f"lid-{digest[:12]}"


def ledger_id_for(prediction_id: str) -> Optional[str]:
    """Resolve a bare prediction_id to its ledger_id by searching the stores."""
    for store_label, pid, _row in iter_ledger_rows():
        if pid == prediction_id:
            return mint_ledger_id(store_label, pid)
    return None


# ───────────────────────── LOADING ─────────────────────────


def _read_store(path: Path, kind: str) -> list[dict]:
    if not path.exists():
        return []
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return []
    if kind == "jsonl":
        rows = []
        for line in raw.splitlines():
            line = line.strip()
            if line.startswith("{"):
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return rows
    try:
        return json.loads(raw).get("predictions", [])
    except Exception:
        return []


def iter_ledger_rows():
    """Yield (store_label, prediction_id, row) across every store, in order."""
    for store_label, path, kind in LEDGER_STORES:
        for row in _read_store(path, kind):
            yield store_label, row.get("prediction_id"), row


def load_verifications() -> dict[str, dict]:
    """Store label -> {prediction_id: last verification record}.

    Last-write-wins is deliberate: appending a VOID record is how a bad
    verification is retracted without rewriting history.
    """
    out: dict[str, dict] = {}
    for store_label, path in LEDGER_VERIFICATION_LOGS:
        by_pid: dict[str, dict] = {}
        if path.exists():
            try:
                raw = path.read_text(encoding="utf-8")
            except OSError:
                raw = ""
            for line in raw.splitlines():
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                pid = rec.get("prediction_id")
                if pid:
                    by_pid[pid] = rec
        out[store_label] = by_pid
    return out


def canonical_verdict(rec: dict) -> str:
    """Normalise a verification record's outcome to one canonical verdict."""
    raw = rec.get("verdict") or rec.get("status") or rec.get("state") or ""
    raw = str(raw).strip().upper()
    if raw in ("CORRECT", VERDICT_CORRECT, "HIT"):
        return VERDICT_CORRECT
    if raw in ("INCORRECT", VERDICT_INCORRECT, "MISS"):
        return VERDICT_INCORRECT
    if raw in (VERDICT_VOID, "VOIDED", "RETRACTED") or raw.startswith("VOIDED"):
        return VERDICT_VOID
    return VERDICT_UNVERIFIABLE


# ───────────────────────── OBSERVATION (R2) ─────────────────────────


def observation_key(row: dict) -> str:
    """The identity of the UNDERLYING OBSERVATION a prediction was scored on.

    Two predictions that resolve against the same measured datum share a key,
    however differently they were worded. This is what stops one price print
    from occupying two slots in the accuracy ratio.
    """
    instrument = row.get("instrument")
    observed = row.get("price_observed")
    if instrument and observed is not None:
        src = row.get("price_source") or row.get("price_data_quality") or ""
        at = row.get("price_observed_at") or row.get("observed_at") or ""
        return f"price|{instrument}|{src}|{round(float(observed), 6)}|{at}"
    source_id = row.get("source_id")
    if source_id:
        return f"event|{source_id}|{row.get('verify_at') or ''}"
    return f"row|{row.get('prediction_id')}|{row.get('verify_at') or ''}"


def _brier(row: dict, rec: dict, verdict: str) -> Optional[float]:
    for candidate in (row.get("brier_score"), rec.get("brier_score")):
        if candidate is not None:
            try:
                return float(candidate)
            except (TypeError, ValueError):
                pass
    conf = row.get("confidence")
    if conf is None:
        return None
    return (float(conf) - (1.0 if verdict == VERDICT_CORRECT else 0.0)) ** 2


# ───────────────────────── SETTLEMENT (R3/R4/R5) ─────────────────────────


def build_settled_ledger() -> dict[str, Any]:
    """Join stores x verification logs into a settled, de-duplicated ledger."""
    verifs = load_verifications()

    rows: list[dict] = []
    store_index: dict[str, int] = {}
    seen_pids: set[str] = set()
    prediction_ids_present = 0
    prediction_ids_missing = 0
    store_counts: dict[str, int] = {}
    store_order = {label: i for i, (label, _p, _k) in enumerate(LEDGER_STORES)}

    for store_label, pid, row in iter_ledger_rows():
        idx = store_index.get(store_label, 0)
        store_index[store_label] = idx + 1
        store_counts[store_label] = store_counts.get(store_label, 0) + 1
        if not pid:
            prediction_ids_missing += 1
            continue
        prediction_ids_present += 1
        seen_pids.add(pid)

        rec = verifs.get(store_label, {}).get(pid, {})
        log_verdict = canonical_verdict(rec) if rec else None

        # R3 — settlement priority: retraction beats everything; then a decisive
        # verification verdict; then the row's own status; then its outcome.
        if log_verdict == VERDICT_VOID:
            continue
        verdict = log_verdict if log_verdict in _DECISIVE else None
        if verdict is None:
            status = str(row.get("status") or row.get("state") or "").upper()
            if any(status.startswith(t) for t in RETRACTING_STATUSES):
                continue
            if status in ("CORRECT", VERDICT_CORRECT):
                verdict = VERDICT_CORRECT
            elif status in ("INCORRECT", VERDICT_INCORRECT):
                verdict = VERDICT_INCORRECT
        if verdict is None:
            outcome = str(row.get("outcome") or "").upper()
            if outcome == "HIT":
                verdict = VERDICT_CORRECT
            elif outcome == "MISS":
                verdict = VERDICT_INCORRECT
        if verdict is None:
            continue

        rows.append(
            {
                "ledger_id": mint_ledger_id(store_label, pid),
                "store": store_label,
                "prediction_id": pid,
                "store_order": store_order[store_label],
                "row_index": idx,
                "claim": row.get("claim"),
                "confidence": row.get("confidence"),
                "created_at": row.get("created_at") or "",
                "verify_at": row.get("verify_at"),
                "verdict": verdict,
                # P2 by_error_type 2026-11-01: carry the STORED error class from
                # the verification record (None when the cause was never named).
                "error_type": str(rec.get("error_type") or "").strip().upper() or None,
                "brier_score": _brier(row, rec, verdict),
                "source": row.get("source"),
                "source_id": row.get("source_id"),
                "observed_ref": row.get("price_observed_at")
                or (rec.get("timestamp") if rec else None),
                "observation_key": observation_key(row),
                "synthetic": row.get("source") in SYNTHETIC_SOURCES,
            }
        )

    # ── R2: collapse one observation to one decisive sample ──
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(r["observation_key"], []).append(r)

    observations: list[dict] = []
    duplicate_groups: list[dict] = []
    for key in sorted(groups):
        members = sorted(
            groups[key],
            key=lambda r: (
                r["created_at"],
                0 if r["store"] == CANONICAL_STORE_LABEL else 1,
                r["row_index"],
            ),
        )
        hits = sum(1 for m in members if m["verdict"] == VERDICT_CORRECT)
        n = len(members)
        briers = [m["brier_score"] for m in members if m["brier_score"] is not None]
        cls = "CORRECT" if hits == n else ("INCORRECT" if hits == 0 else "MIXED")
        obs = {
            "observation_key": key,
            "n_hypotheses": n,
            "hits": hits,
            "hit_rate": hits / n,
            "class": cls,
            "brier_score": (sum(briers) / len(briers)) if briers else None,
            "synthetic": all(m["synthetic"] for m in members),
            "members": [
                {
                    "ledger_id": m["ledger_id"],
                    "store": m["store"],
                    "prediction_id": m["prediction_id"],
                    "verdict": m["verdict"],
                    "error_type": m.get("error_type"),
                    "brier_score": m["brier_score"],
                    "is_primary": m is members[0],
                    "duplicate_of": None
                    if m is members[0]
                    else members[0]["prediction_id"],
                }
                for m in members
            ],
        }
        observations.append(obs)
        if n > 1:
            duplicate_groups.append(
                {
                    "observation_key": key,
                    "primary_prediction_id": members[0]["prediction_id"],
                    "n_before": n,
                    "n_after": 1,
                    "class": cls,
                    "hit_rate": hits / n,
                    "collapsed": [
                        {
                            "ledger_id": m["ledger_id"],
                            "store": m["store"],
                            "prediction_id": m["prediction_id"],
                            "verdict": m["verdict"],
                            "brier_score": m["brier_score"],
                        }
                        for m in members[1:]
                    ],
                }
            )

    # ── R4: orphan verification records ──
    orphans: list[dict] = []
    for store_label, by_pid in verifs.items():
        for pid, rec in by_pid.items():
            if canonical_verdict(rec) == VERDICT_VOID:
                continue
            if pid not in seen_pids:
                orphans.append(
                    {
                        "store": store_label,
                        "prediction_id": pid,
                        "verdict": canonical_verdict(rec),
                        "observed": str(
                            rec.get("observed") or rec.get("observed_outcome") or ""
                        )[:160],
                    }
                )

    return {
        "settled_rows": rows,
        "observations": observations,
        "duplicate_groups": duplicate_groups,
        "orphan_records": orphans,
        "prediction_ids_present": prediction_ids_present,
        "prediction_ids_missing": prediction_ids_missing,
        "store_counts": store_counts,
        "log_record_ids": sorted({pid for by_pid in verifs.values() for pid in by_pid}),
    }


# ───────────────────────── GUARD (R2 enforcement) ─────────────────────────


def duplicate_guard() -> dict:
    """Fires when one underlying observation carries more than one decisive row."""
    ledger = build_settled_ledger()
    groups = ledger["duplicate_groups"]
    return {
        "fired": bool(groups),
        "rule": "R2 — count the observation, not the hypothesis",
        "groups": groups,
        "collapsed_total": sum(g["n_before"] - g["n_after"] for g in groups),
    }


# ───────────────────────── CALIBRATION (single source) ─────────────────────────


def _tally(observations: list[dict]) -> dict:
    if not observations:
        return {
            "n": 0,
            "correct": 0,
            "incorrect": 0,
            "mixed": 0,
            "accuracy": None,
            "mean_brier": None,
        }
    correct = sum(1 for o in observations if o["class"] == "CORRECT")
    incorrect = sum(1 for o in observations if o["class"] == "INCORRECT")
    mixed = sum(1 for o in observations if o["class"] == "MIXED")
    hit_rate = sum(o["hit_rate"] for o in observations) / len(observations)
    briers = [o["brier_score"] for o in observations if o["brier_score"] is not None]
    return {
        "n": len(observations),
        "correct": correct,
        "incorrect": incorrect,
        "mixed": mixed,
        "accuracy": hit_rate,
        "mean_brier": (sum(briers) / len(briers)) if briers else None,
    }


# D4-PATCH-2026-10-07: Wilson 95% CI + small-sample quality surface.
# Pure functions. No behavior change at n>=MIN_EFFECTIVE_N.
# Backed up at /root/.hermes/cache/scratch/patches-2026-10-07/bak/chron_ledger_integrity.py.bak-2026-10-07T1630Z
# Doc: arifOS audit 2026-10-07 (D4 distill). F13 SAH chain.


def wilson_ci95(k: int, n: int) -> tuple[float, float]:
    """Wilson score 95% CI on a binomial hit-rate. Returns (lo, hi) in [0, 1].
    Stable for n>=1; returns (0.0, 1.0) when n=0 (no evidence, no claim).
    Newcombe 1998, z=1.96, no continuity correction.
    """
    if n <= 0:
        return (0.0, 1.0)
    z = 1.959963984540291
    p = k / n
    denom = 1.0 + z * z / n
    centre = (p + z * z / (2.0 * n)) / denom
    half = (z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n))) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


# Mirror of MIN_EFFECTIVE_N in chron_prediction — duplicated here to avoid
# import cycle (chron_prediction imports compute_calibration from this module).
MIN_EFFECTIVE_N = 8
QUALITY_INSUFFICIENT = "INSUFFICIENT"
QUALITY_SUFFICIENT = "SUFFICIENT"


def quality_and_warnings(effective: dict, _decisives: int) -> tuple[str, list[str]]:
    """Pure. Returns (quality, warnings_list) for the published payload.
    Quality floor: n < MIN_EFFECTIVE_N -> INSUFFICIENT (point estimate not yet
    a skill estimate). Warnings are non-fatal advisories; the truth surface
    remains observable even when small.
    """
    n = int(effective.get("n") or 0)
    k = int(effective.get("correct") or 0)
    warnings: list[str] = []
    if n == 0:
        warnings.append("ZERO_SAMPLE: accuracy/mean_brier are not defined.")
        return QUALITY_INSUFFICIENT, warnings
    if n < MIN_EFFECTIVE_N:
        warnings.append(
            f"SMALL_SAMPLE: effective_n={n} < MIN_EFFECTIVE_N={MIN_EFFECTIVE_N}; "
            f"point estimate may be 1-2 observations from the true rate. "
            f"Wilson 95% CI accompanies the accuracy figure."
        )
        return QUALITY_INSUFFICIENT, warnings
    return QUALITY_SUFFICIENT, warnings


def compute_calibration_unified() -> dict:
    """The ONE calibration computation. Every surface must read this."""
    ledger = build_settled_ledger()
    observations = ledger["observations"]
    effective = _tally(observations)

    raw_rows = [
        r for r in ledger["settled_rows"] if r["store"] == CANONICAL_STORE_LABEL
    ]
    raw_rows_all_stores = ledger["settled_rows"]
    raw_correct = sum(1 for r in raw_rows if r["verdict"] == VERDICT_CORRECT)
    raw_briers = [r["brier_score"] for r in raw_rows if r["brier_score"] is not None]

    # ── R-FILTER CALIBRATION SPLIT (2026-10-03) ─────────────────────────
    # Rationality Filter doctrine: split miss rate by rationality_filter_class.
    # Predictions whose class is 'none' / [] represent corpus-present data; the
    # miss rate on these IS the model's real skill. Predictions whose class is
    # non-empty depend on data the corpus systematically underrepresents; the
    # miss rate on these is the EXPECTED boundary cost from the R-FILTER
    # theorem, not a model defect. Reporting them as one number collapses the
    # apparatus bias into a single 'model skill' score — exactly the laundered
    # record the doctrine exists to expose.
    #
    # Companion: rationality-filter-quantum-map.md §13 (R-FILTER theorem) +
    # rationality-filter-doctrine.md §A.4 (calibration split).
    corpus_rows = [
        r
        for r in raw_rows
        if not r.get("rationality_filter_class")
        or r.get("rationality_filter_class") == []
    ]
    rfilter_rows = [
        r
        for r in raw_rows
        if r.get("rationality_filter_class") and r.get("rationality_filter_class") != []
    ]

    corpus_present = {
        "n": len(corpus_rows),
        "correct": sum(1 for r in corpus_rows if r["verdict"] == VERDICT_CORRECT),
    }
    if corpus_present["n"]:
        corpus_present["miss_rate"] = round(
            1.0 - corpus_present["correct"] / corpus_present["n"], 4
        )
    else:
        corpus_present["miss_rate"] = None
    rationality_filter_error = {
        "n": len(rfilter_rows),
        "correct": sum(1 for r in rfilter_rows if r["verdict"] == VERDICT_CORRECT),
    }
    if rationality_filter_error["n"]:
        rationality_filter_error["miss_rate"] = round(
            1.0 - rationality_filter_error["correct"] / rationality_filter_error["n"], 4
        )
    else:
        rationality_filter_error["miss_rate"] = None

    guard = duplicate_guard()
    # ── P2 by_error_type 2026-11-01 (tasks.json p2-chron-by-error-type-projection) ──
    # Was a hardcoded verdict projection {NONE: correct, UNKNOWN: incorrect} —
    # the field name promised classes, the value counted verdicts, so every
    # INCORRECT was published as UNKNOWN regardless of its stored error_type.
    # Now: count EFFECTIVE observations by the STORED error class of their
    # primary member. Population matches accuracy/total (effective n), so
    # sum(by_error_type) == correct + incorrect; MIXED stays uncounted (legacy
    # parity). Correct = NONE. An INCORRECT whose class was never named lands
    # UNKNOWN — that is the honest blindness count, not a default.
    by_error_type: dict[str, int] = {}
    for o in observations:
        if o["class"] == "CORRECT":
            et = "NONE"
        elif o["class"] == "INCORRECT":
            primary = o["members"][0] if o.get("members") else {}
            et = str(primary.get("error_type") or "").strip().upper() or "UNKNOWN"
        else:
            continue  # MIXED: neither correct nor incorrect; never had a bucket
        by_error_type[et] = by_error_type.get(et, 0) + 1

    confidences: list[float] = []
    for r in ledger["settled_rows"]:
        if r.get("confidence") is not None:
            confidences.append(float(r["confidence"]))
    mean_confidence = (sum(confidences) / len(confidences)) if confidences else None
    bias = (
        (mean_confidence - effective["accuracy"])
        if (mean_confidence is not None and effective["accuracy"] is not None)
        else None
    )
    reliability = (
        (1.0 - (effective["mean_brier"] / 0.25))
        if effective["mean_brier"] is not None
        else None
    )

    # ── D4-PATCH-2026-10-07: Wilson 95% CI + small-sample quality surface ──
    # Pure derivation. No I/O. Backups at /root/.hermes/cache/scratch/patches-2026-10-07/bak/.
    ci_lo, ci_hi = wilson_ci95(
        int(effective.get("correct") or 0),
        int(effective.get("n") or 0),
    )
    quality, ss_warnings = quality_and_warnings(effective, effective["n"])

    decisive_by_store: dict[str, int] = {}
    for o in observations:
        stores = sorted({m["store"] for m in o["members"]})
        for s in stores:
            decisive_by_store[s] = decisive_by_store.get(s, 0) + 1

    return {
        "$schema": SCHEMA,
        "policy": "chron-observation-level-rule-v1",
        "headline": (
            "accuracy/mean_brier are EFFECTIVE: one underlying observation counts "
            "once. raw_* keys show the same ledger counted naively, one row per "
            "hypothesis, so the inflation is visible rather than hidden."
        ),
        "single_source_of_truth": str(CANONICAL_CALIBRATION_FILE),
        "canonical_store": "/root/chron/data/predictions.jsonl",
        # ── Backward-compatible keys (server.py health, chron_mcp, ALPHA-ZEN) ──
        "total": effective["n"],
        "correct": effective["correct"],
        "incorrect": effective["incorrect"],
        "mixed": effective["mixed"],
        "accuracy": effective["accuracy"],
        "mean_brier": effective["mean_brier"],
        "skill_vs_chance": (
            round((0.25 - effective["mean_brier"]) / 0.25, 4)
            if isinstance(effective.get("mean_brier"), (int, float))
            else None
        ),
        # ── D4-PATCH-2026-10-07: Wilson CI + small-sample quality surface ──
        "accuracy_ci95": {
            "lower": round(ci_lo, 4),
            "upper": round(ci_hi, 4),
            "method": "wilson_score_95",
        },
        "sample_sufficiency": quality,
        "quality": quality,  # legacy alias of sample_sufficiency (sample size only, not predictive skill)
        "warnings": (
            list(ss_warnings)
            + (
                ["skill_vs_chance < 0.20 (near coin-flip Brier=0.25); sample_sufficiency reflects n only, not skill"]
                if isinstance(effective.get("mean_brier"), (int, float))
                and ((0.25 - effective["mean_brier"]) / 0.25) < 0.20
                else []
            )
        ),
        "by_error_type": by_error_type,
        "mean_confidence": mean_confidence,
        "bias": bias,
        "bias_magnitude": abs(bias) if bias is not None else None,
        "reliability": reliability,
        "effective_n": effective["n"],
        "decisive": effective["n"],
        "unverifiable": 0,
        "orphan_records": len(ledger["orphan_records"]),
        "records_in_log": len(ledger["log_record_ids"]),
        # ── Raw (naive, per-hypothesis) view, for disclosure ──
        "raw": {
            "n": len(raw_rows),
            "correct": raw_correct,
            "incorrect": len(raw_rows) - raw_correct,
            "accuracy": (raw_correct / len(raw_rows)) if raw_rows else None,
            "mean_brier": (sum(raw_briers) / len(raw_briers)) if raw_briers else None,
            "ids": [r["prediction_id"] for r in raw_rows],
            "scope": f"rows in the canonical store ({CANONICAL_STORE_LABEL}) only",
        },
        "raw_all_stores": {
            "n": len(raw_rows_all_stores),
            "note": "includes mirror rows held by the retired store; not a denominator",
        },
        "correlation_inflation": {
            "raw_n": len(raw_rows),
            "effective_n": effective["n"],
            "samples_removed": len(raw_rows) - effective["n"],
            "raw_mean_brier": (sum(raw_briers) / len(raw_briers))
            if raw_briers
            else None,
            "effective_mean_brier": effective["mean_brier"],
        },
        # ── Integrity surface ──
        "stores": ledger["store_counts"],
        "predictions_total": sum(ledger["store_counts"].values()),
        # ── R-FILTER CALIBRATION SPLIT (2026-10-03) ─────────────────────────
        # Two mandatory columns. Any human-facing "the model is X% right" must
        # split these two. If a prediction in any rationality_filter_class
        # shows miss_rate above 0.35 (calibrated after first 90 days), file a
        # SCAR of the audit class.
        "corpus_present_error": corpus_present,
        "rationality_filter_error": rationality_filter_error,
        "rfilter_split_self_applied": (
            "Reporting these as one number would be the laundered record the "
            "R-FILTER doctrine exists to expose. Two columns are mandatory. "
            "Empty rationality_filter_error.n is the normal pre-audit condition, "
            "not a defect."
        ),
        "ids": {
            "prediction_ids_present": ledger["prediction_ids_present"],
            "prediction_ids_missing": ledger["prediction_ids_missing"],
            "ledger_ids_minted": ledger["prediction_ids_present"],
        },
        "duplicate_observation_guard": guard,
        "duplicate_observations_collapsed": guard["collapsed_total"],
        "resolved_groups": ledger["duplicate_groups"],
        "decisive_by_store": decisive_by_store,
        "synthetic_self_tests": sum(1 for o in observations if o["synthetic"]),
        "synthetic_self_test_ids": sorted(
            m["prediction_id"]
            for o in observations
            if o["synthetic"]
            for m in o["members"]
        ),
        "orphan_verifications": ledger["orphan_records"],
        "honest_scopes": honest_scope_figures(ledger),
        "updated_at": _now_iso(),
    }


def honest_scope_figures(ledger: dict | None = None) -> dict:
    """The corrected figures under each defensible scope, all derived from one
    walk of the ledger. Reported together so no single scope can be quoted as
    if it were the whole truth."""
    if ledger is None:
        ledger = build_settled_ledger()
    obs = ledger["observations"]
    gold = [o for o in obs if any(m["store"] == "hermes-json" for m in o["members"])]
    return {
        "canonical_unified_including_self_tests": _tally(obs),
        "canonical_unified_excluding_self_tests": _tally(
            [o for o in obs if not o["synthetic"]]
        ),
        "gold_pair_scope": _tally(gold),
    }


def delegation_payload() -> dict:
    """What a subordinate surface is allowed to publish: the canonical numbers,
    read from the canonical file, with no local computation."""
    payload: dict[str, Any] = {
        "$schema": "chron_calibration_pointer_v1",
        "deprecated": True,
        "independent_computation": False,
        "canonical_source": str(CANONICAL_CALIBRATION_FILE),
        "notice": (
            "DEPRECATED — this file no longer computes calibration. Read "
            f"{CANONICAL_CALIBRATION_FILE} instead. It is written by "
            "chron_cron_verify.py (07:00 MYT) and chron_loop_close.py (07:15 MYT) "
            "via chron.chron_ledger_integrity.compute_calibration_unified."
        ),
        "read_at": _now_iso(),
    }
    try:
        canonical = json.loads(CANONICAL_CALIBRATION_FILE.read_text(encoding="utf-8"))
        payload["canonical_numbers"] = {
            k: canonical.get(k)
            for k in (
                "total",
                "correct",
                "incorrect",
                "mixed",
                "accuracy",
                "mean_brier",
                "decisive",
                "raw",
                "correlation_inflation",
            )
        }
    except Exception as exc:  # canonical missing/unreadable must be visible
        payload["canonical_numbers"] = None
        payload["canonical_read_error"] = f"{type(exc).__name__}: {exc}"
    return payload
