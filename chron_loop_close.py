"""CHRON Loop Closer — wires the three UNBUILT arrows.

OUTCOME → LEARNING: verify → extract_lessons
EXPERIENCE → MEMORY: arifflow bridge → episode store → durable lessons
MEMORY → POLICY: lessons → policy candidate → promotion gate

This is the runtime that closes the open loop.
Run: python3 -m chron.loop_close

DITEMPA BUKAN DIBERI ⚒️
"""

from __future__ import annotations

import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chron.chron_verify import run_verification
from chron.chron_learn import (
    extract_lessons,
    load_lessons,
    get_candidates,
    load_insufficient,
    lesson_health,
    load_active_policies,
    promote_lesson,
    retire_policy,
)
from chron.chron_prediction import get_verified, compute_calibration, save_calibration
from chron.chron_store import get_store
from chron.chron_ariflow_bridge import run_bridge, poll_fq_daemon

LESSONS_FILE = Path("/root/chron/data/lessons.jsonl")
POLICY_CANDIDATES_FILE = Path("/root/chron/data/policy_candidates.jsonl")
LOOP_LOG = Path("/root/chron/data/loop_log.jsonl")

# BL02 per-actor calibration. The producer lives OUTSIDE this repo
# (/root/scripts), but its artifact has a real downstream consumer:
# fed_router.py:49 `_CALIB_FILE` reads it to apply the BL12 REDUCE_WEIGHT
# routing penalty. A consumer with no scheduled producer reads a stale artifact
# forever, and that silence reads as health — measured 2026-10-02: the artifact
# existed, `crontab -l | grep -ci bl02` was 0, and no unit/timer invoked it.
# The loop-closer therefore owns the refresh, on the EXISTING
# chron-loop-closer.timer (daily 07:15 MYT). No new cron, no new timer
# (event-driven-first doctrine, F13 2026-09-20).
BL02_PRODUCER = Path("/root/scripts/bl02_calibration_curves.py")
BL02_ARTIFACT = Path("/root/chron/data/calibration_per_actor.json")
BL02_TIMEOUT_S = 120

MYT = timezone(timedelta(hours=8))

# Best-effort outbound steps that must never fail the loop, but must never fail
# silently either. Filled during a cycle and disclosed in the loop entry.
WARNINGS: list[dict] = []


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


# ───────────────────────── ARROW 1: OUTCOME → LEARNING ─────────────────────────


def arrow_outcome_to_learning(dry_run: bool = False) -> dict:
    """Wire: verification results → lesson extraction.

    This closes the OUTCOME → LEARNING arrow.
    After every verification run, extract lessons from verified predictions.
    """
    # 1. Run verification on due predictions
    verify_result = run_verification(dry_run=dry_run)

    # 2. Extract lessons from verified predictions
    #    (dry_run: extract_lessons APPENDS to lessons.jsonl, the insufficiency
    #     ledger and the episode store — so it must not run in a dry pass. 2026-09-18)
    lessons = [] if dry_run else extract_lessons()

    # 2b. Outcomes the classifier could not explain. Counted and reported rather
    #     than absorbed: "we measured it and cannot explain it" is a different
    #     state from "we learned nothing", and a loop that reports only lessons
    #     makes unexplained outcomes invisible. (2026-09-21)
    unclassified = [] if dry_run else load_insufficient()

    # 3. Compute calibration
    calibration = compute_calibration()
    if not dry_run:
        save_calibration(calibration)

    result = {
        "arrow": "OUTCOME → LEARNING",
        "timestamp": _now_iso(),
        "verify_result": {
            "due": verify_result.get("due", 0),
            "verified_correct": verify_result.get("verified_correct", 0),
            "verified_incorrect": verify_result.get("verified_incorrect", 0),
            "unverifiable": verify_result.get("unverifiable", 0),
        },
        "lessons_extracted": len(lessons),
        "outcomes_unclassified": len(unclassified),
        "unclassified_state": [
            {
                "error_type_seen": r.get("error_type_seen"),
                "recurrence": r.get("recurrence"),
                "reason": r.get("reason"),
            }
            for r in unclassified
        ],
        "calibration": {
            "total_verified": calibration.get("total", 0),
            "accuracy": calibration.get("accuracy"),
            "mean_brier": calibration.get("mean_brier"),
        },
        "status": "COMPLETE"
        if verify_result.get("due", 0) > 0
        else "NO_DUE_PREDICTIONS",
    }

    if not dry_run:
        try:
            from chron.chron_early_falsifier_scan import main as _binding_scan

            _binding_scan()
            result["binding_scan"] = "/root/chron/data/binding_scan.json"
        except Exception as exc:
            WARNINGS.append({"step": "binding_scan", "error": str(exc)})
        _log_loop("OUTCOME→LEARNING", result)

    return result


# ───────────────────────── ARROW 2: EXPERIENCE → MEMORY ─────────────────────────


def arrow_experience_to_memory(dry_run: bool = False) -> dict:
    """Wire: arifflow receipts → CHRON episodes → durable lessons.

    This closes the EXPERIENCE → MEMORY arrow.
    The arifflow bridge already creates episodes. This arrow ensures
    those episodes feed into the lesson extraction pipeline.

    dry_run (2026-09-18): this arrow MUTATES — it ingests receipts and appends
    episodes. It previously ignored the loop's dry_run flag, so a "dry" loop
    still wrote to the store. A dry run that mutates is not a dry run.
    """
    if dry_run:
        return {
            "arrow": "EXPERIENCE → MEMORY",
            "timestamp": _now_iso(),
            "bridge": {"status": "SKIPPED", "new_receipts": 0, "episodes_created": 0},
            "fq_poll": {
                "status": "SKIPPED",
                "significant_transitions": 0,
                "episodes_created": 0,
            },
            "store": {"total_episodes": None, "episodes_last_24h": None},
            "status": "DRY_RUN_SKIPPED",
        }

    # 1. Run arifflow bridge (creates episodes from receipts)
    bridge_result = run_bridge()

    # 2. Poll FQ daemon (creates episodes on significant transitions)
    fq_result = poll_fq_daemon()

    # 3. Check if any new episodes warrant lesson extraction
    store = get_store()
    total_episodes = store.count()

    # Count recent episodes (last 24h)
    now = datetime.now(timezone.utc)
    day_ago = (now - timedelta(hours=24)).isoformat().replace("+00:00", "Z")
    recent = store.query(since=day_ago, limit=1000)

    result = {
        "arrow": "EXPERIENCE → MEMORY",
        "timestamp": _now_iso(),
        "bridge": {
            "status": bridge_result.get("status"),
            "new_receipts": bridge_result.get("new_receipts", 0),
            "episodes_created": bridge_result.get("episodes_created", 0),
        },
        "fq_poll": {
            "status": fq_result.get("status"),
            "significant_transitions": fq_result.get("significant_transitions", 0),
            "episodes_created": fq_result.get("episodes_created", 0),
        },
        "store": {
            "total_episodes": total_episodes,
            "episodes_last_24h": len(recent),
        },
        "status": "COMPLETE",
    }

    _log_loop("EXPERIENCE→MEMORY", result)
    return result


# ───────────────────────── ARROW 3: MEMORY → POLICY ─────────────────────────
#
# ── PROMOTION CRITERIA (2026-09-21) ──────────────────────────────────────────
#
# TWO criteria are required. Both are measurable and both can return False:
#
#   1. RECURRENCE >= 2
#        Two or more decisive INCORRECT outcomes in the same error class.
#
#   2. MEASURED EFFECT
#        The error class's share of decisive outcomes FELL after the lesson was
#        created, measured over >= 2 decisive outcomes recorded after it.
#
# CRITERION 3 — external_validation — WAS DROPPED ON 2026-09-21. IT WAS NOT
# IMPLEMENTED. The code it replaced was:
#     has_external_validation = False  # Not yet implemented
# and that constant fed the eligibility flag, so every HOLD this arrow emitted
# named a missing criterion that no evidence could ever supply. A criterion that
# cannot be satisfied makes a gate that always says HOLD, which is
# indistinguishable from no gate: it launders "this was never built" into "the
# lesson did not qualify". The live store made the failure visible — the only
# promotion assessment ever produced read
# `Missing: recurrence, measurement, external_validation`, i.e. two honest
# deficits plus one permanent fiction.
#
# Why it was dropped rather than implemented: an external validator for a LESSON
# needs a witness that can FALSIFY it — an observer outside CHRON that
# independently measures whether the diagnosed error class recurs. No organ
# holds that measurement. FRAME measures drift between federation source and
# runtime; arifFlow records that events happened. Wiring either one to this flag
# would emit a green light about nothing, which is worse than the placeholder,
# because a fake witness is indistinguishable from a real check in the receipt.
# Reinstate criterion 3 only together with a witness whose output can be False
# for a bad lesson; the gate is honest at two criteria until then.
#
# VALIDITY PRECONDITION (not a criterion, and not counted as one): the lesson's
# error class must be interpretable (chron_prediction.INTERPRETABLE_ERROR_TYPES).
# A lesson built on "UNKNOWN" names no cause, so there is nothing to promote —
# it is excluded before the criteria are evaluated.

CRITERION_RECURRENCE_MIN = 2
CRITERION_MIN_AFTER_OUTCOMES = 2
CRITERION_3_DROPPED = "external_validation"
DECISIVE_VERDICTS = ("VERIFIED_CORRECT", "VERIFIED_INCORRECT")


def arrow_memory_to_policy(dry_run: bool = False) -> dict:
    """Wire: lessons → policy candidate → promotion gate.

    This closes the MEMORY → POLICY arrow. Lessons that meet BOTH criteria
    (recurrence, measured effect) are appended to policy_candidates.jsonl.

    What this arrow does NOT do: it does not deploy a policy. A promoted lesson
    is a POLICY_CANDIDATE — a proposal carrying its own evidence. Changing
    prediction behaviour is a separate, authorised act; this loop elevates
    evidence, it does not grant itself authority over doctrine.
    """
    candidates = get_candidates()
    all_lessons = load_lessons()

    # Evaluate each candidate for promotion
    promoted = []
    held = []

    for candidate in candidates:
        promotion_result = _evaluate_promotion(candidate)
        if promotion_result["eligible"]:
            promoted.append(promotion_result)
        else:
            held.append(promotion_result)

    written = 0
    admitted: list[str] = []
    retired: list[str] = []
    if not dry_run:
        written = _write_policy_candidates(promoted)
        # The ledger row is a PROPOSAL; the status row is the ADMISSION. Before
        # 2026-11-30 only the proposal landed: policy_candidates.jsonl had no
        # reader anywhere in the organ, nothing ever wrote status POLICY, and
        # load_active_policies() was therefore structurally dead — its docstring
        # even justified the emptiness with a criterion dropped in 2026-09-21.
        for p in promoted:
            row = promote_lesson(
                p["lesson_id"],
                candidate_id=f"polcand-{p['lesson_id']}",
                criteria=p["criteria"],
                promoted_by="chron-loop-closer",
                admission_evidence=p["criteria"].get("measured_effect") or {},
            )
            if row is not None:
                admitted.append(p["lesson_id"])

        # Admission is revocable on evidence, or one good measurement becomes
        # permanent institutional policy. Every active policy is re-judged by
        # the same gate that admitted it; a regression retires it.
        for policy in load_active_policies():
            assessment = _evaluate_promotion(policy)
            if assessment["eligible"]:
                continue
            row = retire_policy(
                policy["lesson_id"],
                reason=assessment.get("reason") or "no longer meets the gate",
                evidence=assessment.get("criteria") or {},
            )
            if row is not None:
                retired.append(policy["lesson_id"])

    result = {
        "arrow": "MEMORY → POLICY",
        "timestamp": _now_iso(),
        "lessons_total": len(all_lessons),
        "candidates": len(candidates),
        "promoted": len(promoted),
        "held": len(held),
        "policy_candidates_written": written,
        "policy_status_admitted": admitted,
        "policy_status_retired": retired,
        "policy_candidates_unique_total": (
            policy_candidates_unique_total() if not dry_run else None
        ),
        "promotions": promoted,
        "holds": held,
        "criteria": ["recurrence", "measured_effect"],
        "criterion_dropped": CRITERION_3_DROPPED,
        "status": "COMPLETE" if promoted else "NO_PROMOTIONS",
        "dry_run": dry_run,
    }

    if not dry_run:
        _log_loop("MEMORY→POLICY", result)
    return result


def _measured_effect(lesson: dict) -> dict:
    """Did the diagnosed error class become rarer AFTER this lesson existed?

    The claim under test is the lesson's own: "this error class is a recurring
    failure mode". If that is true, the class keeps appearing; if the lesson
    addresses the cause, its share of outcomes falls. So the measurement is a
    before/after share of decisive outcomes, not the lesson's own mean Brier —
    mean Brier belongs to the predictions that produced the lesson and cannot
    measure anything that happened afterwards.

    Tri-state by construction, because "not measured yet" is a real answer and
    conflating it with False is what made the old gate unreadable:
        NOT_YET_MEASURABLE — fewer than CRITERION_MIN_AFTER_OUTCOMES decisive
                             outcomes exist after the lesson was created.
        IMPROVED           — the class share fell over that window.
        NOT_IMPROVED       — the class share did not fall.
    """
    from chron.chron_prediction import get_verified as _get_verified

    created = lesson.get("created_at") or ""
    error_type = str(lesson.get("error_type") or "").strip().upper()

    ledger = [
        v
        for v in _get_verified(limit=10000)
        if v.get("verdict") in DECISIVE_VERDICTS and v.get("verified_at")
    ]
    before = [v for v in ledger if v.get("verified_at", "") < created]
    after = [v for v in ledger if v.get("verified_at", "") >= created]

    def _in_class(rows: list[dict]) -> int:
        return sum(
            1
            for v in rows
            if str(v.get("error_type") or "").strip().upper() == error_type
        )

    eligible_before = before
    eligible_after = after
    scope = "all_decisive_predictions"
    if error_type == "RANGE_STALE_AT_MINT":
        try:
            try:
                from chron.chron_prediction import load_predictions as _load_predictions
            except ImportError:
                from chron_prediction import load_predictions as _load_predictions

            preds_by_id = {
                p.get("prediction_id"): p
                for p in _load_predictions()
                if p.get("prediction_id")
            }
        except Exception:
            preds_by_id = {}
        if preds_by_id:
            def _in_range_scope(v: dict) -> bool:
                p = preds_by_id.get(v.get("prediction_id"), {})
                return (
                    p.get("threshold_low") is not None
                    or p.get("threshold_high") is not None
                )

            eligible_before = [v for v in before if _in_range_scope(v)]
            eligible_after = [v for v in after if _in_range_scope(v)]
            scope = "numeric_range_predictions"

    evidence = {
        "decisive_before": len(before),
        "in_class_before": _in_class(before),
        "decisive_after": len(after),
        "in_class_after": _in_class(after),
        "eligible_before": len(eligible_before),
        "eligible_after": len(eligible_after),
        "scope": scope,
        "min_after_outcomes": CRITERION_MIN_AFTER_OUTCOMES,
        "lesson_created_at": created,
    }

    if len(eligible_after) == 0:
        evidence["reason"] = "zero_eligible_observations_in_scope"
        return {"state": "NOT_YET_EVALUABLE", "met": False, "evidence": evidence}

    if len(eligible_after) < CRITERION_MIN_AFTER_OUTCOMES:
        return {"state": "NOT_YET_MEASURABLE", "met": False, "evidence": evidence}

    share_before = _in_class(eligible_before) / len(eligible_before) if eligible_before else None
    share_after = _in_class(eligible_after) / len(eligible_after)
    evidence["share_before"] = share_before
    evidence["share_after"] = share_after

    met = share_before is not None and share_after < share_before
    return {
        "state": "IMPROVED" if met else "NOT_IMPROVED",
        "met": met,
        "evidence": evidence,
    }


def _evaluate_promotion(lesson: dict) -> dict:
    """Evaluate whether a lesson qualifies for policy promotion.

    Criteria: recurrence (>= 2) and measured_effect. Criterion 3
    (external_validation) was DROPPED — see the section comment above the arrow;
    it is reported as a string, never as a False that reads like a real check.
    """
    from chron.chron_prediction import INTERPRETABLE_ERROR_TYPES

    lesson_id = lesson.get("lesson_id", "?")
    recurrence = lesson.get("recurrence", 0)
    error_type = str(lesson.get("error_type") or "").strip().upper()
    mean_brier = lesson.get("mean_brier")

    # Validity precondition — not a criterion (see section comment).
    classifiable = error_type in INTERPRETABLE_ERROR_TYPES

    recurrence_met = recurrence >= CRITERION_RECURRENCE_MIN
    effect = (
        _measured_effect(lesson)
        if classifiable
        else {
            "state": "NOT_EVALUATED_UNCLASSIFIABLE",
            "met": False,
            "evidence": {"reason": f"error class {error_type!r} names no cause"},
        }
    )

    criteria = {
        "recurrence": {
            "value": recurrence,
            "threshold": CRITERION_RECURRENCE_MIN,
            "met": recurrence_met,
        },
        "measured_effect": effect,
    }

    eligible = classifiable and recurrence_met and bool(effect.get("met"))

    if eligible:
        reason = "Meets all criteria"
    else:
        missing = []
        if not classifiable:
            missing.append(
                f"precondition:classifiable (error class {error_type!r} names no cause)"
            )
        if not recurrence_met:
            missing.append(f"recurrence ({recurrence} < {CRITERION_RECURRENCE_MIN})")
        if classifiable and effect.get("state") == "NOT_YET_MEASURABLE":
            missing.append(
                "measured_effect (NOT_YET_MEASURABLE: "
                f"{effect['evidence'].get('decisive_after', 0)} decisive outcomes after "
                f"the lesson, need {CRITERION_MIN_AFTER_OUTCOMES})"
            )
        elif classifiable and not effect.get("met"):
            missing.append(f"measured_effect ({effect.get('state')})")
        reason = "Missing: " + ", ".join(missing)

    return {
        "lesson_id": lesson_id,
        "error_type": error_type,
        "recurrence": recurrence,
        "mean_brier": mean_brier,
        "criteria": criteria,
        "criteria_evaluated": list(criteria.keys()),
        "criterion_dropped": CRITERION_3_DROPPED,
        "precondition": {"classifiable": classifiable},
        "eligible": eligible,
        "reason": reason,
    }


def _policy_candidate_ids() -> set:
    """candidate_ids already present in the ledger (for idempotent append)."""
    ids: set = set()
    if not POLICY_CANDIDATES_FILE.exists():
        return ids
    try:
        with open(POLICY_CANDIDATES_FILE) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    cid = json.loads(line).get("candidate_id")
                except Exception:
                    continue
                if cid:
                    ids.add(cid)
    except OSError:
        return ids
    return ids


def policy_candidates_unique_total() -> int:
    """Physical rows are not candidates. Report both numbers or neither."""
    return len(_policy_candidate_ids())


def _write_policy_candidates(promoted: list[dict]) -> int:
    """Append promoted lessons to the policy-candidate ledger. Idempotent per candidate.

    POLICY_CANDIDATES_FILE was defined and never written before 2026-09-21: the
    arrow could report `promoted: 1` and leave no artifact behind, so a promotion
    existed only inside a log line. Append-only; supersession, never rewrite.

    2026-11-16 (measured): the arrow re-promoted the same lesson on every run and
    appended near-identical rows. The file held **16 rows and 1 unique
    candidate_id** (`polcand-lesson-range_stale_at_mint-2`). A row count is not a
    candidate count; sixteen rows read as sixteen promotions is a 16x inflation.
    Existing rows are left untouched — they are evidence of the defect — and
    future runs are idempotent. Each new row also carries an explicit attribution
    record: promotion is a proposal, not proof that anything changed.
    """
    if not promoted:
        return 0
    POLICY_CANDIDATES_FILE.parent.mkdir(parents=True, exist_ok=True)
    existing = _policy_candidate_ids()
    try:
        try:
            from chron.chron_causal_contract import attribution_record
        except ImportError:
            from chron_causal_contract import attribution_record  # type: ignore
        attribution = attribution_record()
    except Exception:  # pragma: no cover
        attribution = {
            "behaviour_change_attribution": "UNKNOWN",
            "learning_loop_contribution": "NOT_ESTABLISHED",
        }
    written = 0
    with open(POLICY_CANDIDATES_FILE, "a") as f:
        for p in promoted:
            candidate_id = f"polcand-{p['lesson_id']}"
            if candidate_id in existing:
                continue
            existing.add(candidate_id)
            f.write(
                json.dumps(
                    {
                        "candidate_id": candidate_id,
                        "lesson_id": p["lesson_id"],
                        "error_type": p["error_type"],
                        "recurrence": p["recurrence"],
                        "criteria": p["criteria"],
                        "evidence": (p["criteria"].get("measured_effect") or {}).get(
                            "evidence"
                        ),
                        "status": "POLICY_CANDIDATE",
                        "created_at": _now_iso(),
                        # Not self-authorising: the loop proposes, it does not
                        # deploy. See the criteria comment.
                        "requires": (
                            "authorised deployment (F13/kernel) — this candidate "
                            "carries evidence, not authority"
                        ),
                        # A promotion is not an outcome. Without the chain
                        # (candidate → authorisation → artifact → deploy receipt
                        # → runtime observation) no behaviour change may be
                        # attributed to this lesson.
                        "attribution": attribution,
                    },
                    default=str,
                )
                + "\n"
            )
            written += 1
    return written


# ───────────────────────── STATE SNAPSHOT ─────────────────────────


def _store_state() -> dict:
    """Post-run snapshot of what the store actually holds.

    Why this exists (2026-09-18 loop-closure repair, L1):
    FULL_LOOP previously logged ONLY this run's deltas. Every counter read zero
    on a quiet day and also read zero when the loop was silently broken, so a
    hollow cycle and a healthy idle cycle were indistinguishable — the defect
    that let CHRON report "all zeros" while the store held live predictions.
    Delta answers "what changed"; state answers "what is true". A loop entry
    carrying both can be audited by someone who was not running it.
    """
    from chron.chron_prediction import (
        get_active as _active,
        get_due as _due,
        get_verified as _verified,
        load_predictions as _preds,
    )

    store = get_store()
    ledger = _verified(limit=10000)
    decisive = [
        v
        for v in ledger
        if v.get("verdict") in ("VERIFIED_CORRECT", "VERIFIED_INCORRECT")
    ]
    lessons = load_lessons()

    return {
        "episodes_total": store.count(),
        "episodes_by_function": store.functions(),
        "predictions_total": len(_preds()),
        "predictions_active": len(_active()),
        "predictions_due_now": len(_due()),
        "predictions_decisive": len(decisive),
        "predictions_unverifiable": len(
            [v for v in ledger if v.get("verdict") == "UNVERIFIABLE"]
        ),
        "lessons_total": len(lessons),
        "lesson_candidates": len(get_candidates()),
        # State must show the blindness, not just the lessons: an outcome the
        # classifier could not explain is invisible in lessons_total. (2026-09-21)
        "unclassified_outcomes_total": len(load_insufficient()),
        "lesson_health": lesson_health(),
    }


def _run_step(name: str, fn, *args, **kwargs) -> dict:
    """Run one arrow, capturing failure as DATA instead of swallowing it.

    Why this exists (L2): every downstream call in this module was wrapped in
    `except Exception: pass`. A bridge outage therefore produced a loop entry
    identical to a quiet run — zeros and "COMPLETE". Failure is now recorded in
    the entry, which is the only way a reader can tell the difference.
    """
    try:
        return {"ok": True, "result": fn(*args, **kwargs), "error": None}
    except Exception as e:  # noqa: BLE001 — a loop must survive its parts
        return {"ok": False, "result": None, "error": f"{type(e).__name__}: {e}"}


# ───────────────────── BL02 CALIBRATION PRODUCER ─────────────────────


def _bl02_artifact_view() -> dict:
    """Read the BL02 artifact as DATA. Absent/corrupt is a state, not an exception."""
    if not BL02_ARTIFACT.exists():
        return {"present": False}
    try:
        doc = json.loads(BL02_ARTIFACT.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001 — reported as a state below
        return {"present": True, "readable": False, "error": f"{type(e).__name__}: {e}"}
    attribution = doc.get("attribution") or {}
    vocabulary = attribution.get("vocabulary") or {}
    return {
        "present": True,
        "readable": True,
        "schema": doc.get("schema"),
        "generated_utc": doc.get("generated_utc"),
        "routable_actors": attribution.get("routable_actors"),
        "actor_buckets": sorted((doc.get("per_actor") or {}).keys()),
        "vocabulary_source": vocabulary.get("vocabulary_source"),
        "owner_on_master": vocabulary.get("owner_on_master"),
    }


def _refresh_bl02_calibration() -> dict:
    """Regenerate the per-actor calibration artifact that FED routing consumes.

    Consumption = governance: fed_router.py:49 `_CALIB_FILE` reads BL02_ARTIFACT
    to apply the BL12 REDUCE_WEIGHT routing penalty. Measured 2026-10-02, nothing
    regenerated that artifact on any schedule (`crontab -l | grep -ci bl02` = 0,
    no unit or timer referenced the producer), so the router's advisory was only
    ever as fresh as the last manual run — and a stale advisory is
    indistinguishable from a healthy one.

    Failures RAISE, so _run_step records them and the loop reports DEGRADED with
    the step named. A dark producer must not look like a quiet loop.
    """
    before = _bl02_artifact_view()

    if not BL02_PRODUCER.exists():
        raise RuntimeError(f"BL02 producer absent: {BL02_PRODUCER}")

    import subprocess

    proc = subprocess.run(
        ["/usr/bin/python3", str(BL02_PRODUCER)],
        capture_output=True,
        text=True,
        timeout=BL02_TIMEOUT_S,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"BL02 producer exited {proc.returncode}: "
            f"{(proc.stderr or proc.stdout or '').strip()[-400:]}"
        )

    after = _bl02_artifact_view()
    if not after.get("readable"):
        raise RuntimeError(
            f"BL02 artifact unreadable after refresh: {after.get('error')}"
        )
    # Proves the write actually landed instead of trusting the exit code: the
    # producer stamps generated_utc with microseconds on every run.
    if after.get("generated_utc") == before.get("generated_utc"):
        raise RuntimeError(
            "BL02 generated_utc unchanged after a successful producer run "
            f"({after.get('generated_utc')}) — producer did not write the file we read"
        )

    return {
        "arrow": "CALIBRATION → ROUTING ADVISORY",
        "status": "REFRESHED",
        "consumer": "fed_router.py:49 _CALIB_FILE (BL12 routing penalty)",
        "schedule": "chron-loop-closer.timer (existing, daily 07:15 MYT) — no new cron",
        "before": before,
        "after": after,
        "delta": {
            "routable_actors": (after.get("routable_actors") or 0)
            - (before.get("routable_actors") or 0),
        },
        "error": None,
    }


# ───────────────────── LESSON → ACCEPTANCE-TEST UPTAKE ─────────────────────


# ── UPTAKE STEP BUDGET ───────────────────────────────────────────────────────
# chron-loop-closer.service gives the WHOLE loop TimeoutStartUSec=3min (180 s).
# The consumer's --timeout defaults to 300 s and applies PER COMMAND inside a
# loop over every binding, so before 2026-11-30 one acceptance command could
# outlive the entire unit. That matters because systemd's timeout is not
# best-effort: it kills the closer mid-run and loses every later arrow, while the
# step itself is written to degrade to a WARNING. The bound belongs here, at the
# call site that knows it is running inside a unit — not in the unit file
# (configuration) and not in the consumer (it cannot know its caller's budget).
#
# 90 s leaves the rest of the loop 90 s of the unit's 180 s. Keep this below the
# unit value: tests/test_uptake_timeout_budget.py fails if the unit shrinks.
LOOP_UNIT_TIMEOUT_S = 180
UPTAKE_STEP_BUDGET_S = 90
UPTAKE_MIN_PER_COMMAND_S = 10


def _uptake_per_command_timeout(bindings: int) -> int:
    """Per-command timeout that fits the step budget, floored so a command can run.

    The floor can let the *sum* exceed the budget when there are many bindings;
    the subprocess timeout in _run_lesson_uptake is the hard ceiling for that
    case, so the step as a whole never outlives its budget.
    """
    return max(UPTAKE_MIN_PER_COMMAND_S, UPTAKE_STEP_BUDGET_S // max(1, int(bindings)))


def _run_lesson_uptake() -> dict:
    """Run the lesson→acceptance-test uptake consumer (lesson_uptake.py run).

    Wired 2026-11-30 on "sah — wire lesson_uptake into loop closer". Mirror of
    the BL02 producer fix above: lesson_uptake.py (ARIF authorisation 2026-11-02,
    p1 §12D) existed but no cron/timer ran it, so the producer minted policy
    candidates daily while the uptake proof never executed. This joins the
    EXISTING chron-loop-closer.timer (daily 07:15 MYT) — no new cron, no new
    timer (event-driven-first doctrine, F13 2026-09-20).

    Contract preserved (lesson_uptake.py docstring): a passing command is a TEST
    RESULT, never a human acceptance and never a lesson verdict; human_acceptance
    stays null until the sovereign fills it; no lesson is closed/mutated/promoted;
    policy_applied stays False. Append-only to lesson_acceptance_executions.jsonl.

    The delta is measured before/after, not trusted from the consumer's self-report
    (same discipline as the episode delta in run_full_loop).
    """
    from chron import lesson_uptake as uptake

    import subprocess
    import sys

    exec_path = uptake.DEFAULT_EXECUTIONS
    before = len(uptake._read_jsonl(exec_path))
    n_bindings = len(uptake._read_jsonl(uptake.DEFAULT_BINDINGS))
    per_command = _uptake_per_command_timeout(n_bindings)

    timed_out = False
    rc = 1
    try:
        proc = subprocess.run(
            [
                sys.executable,
                str(Path(uptake.__file__)),
                "run",
                "--timeout",
                str(per_command),
            ],
            capture_output=True,
            text=True,
            timeout=UPTAKE_STEP_BUDGET_S,
        )
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        # The step's own ceiling fired. Record it rather than let systemd's
        # 180 s kill take the closer and every later arrow with it.
        rc = 124
        timed_out = True

    after_rows = uptake._read_jsonl(exec_path)
    after = len(after_rows)
    new_rows = after_rows[before:] if after >= before else []
    passed = sum(1 for r in new_rows if r.get("command_success"))
    return {
        "arrow": "LESSON → ACCEPTANCE TEST (uptake witness)",
        "consumer": "lesson_uptake.py run (ARIF auth 2026-11-02, p1 §12D)",
        "schedule": "chron-loop-closer.timer (existing, daily 07:15 MYT) — no new cron",
        "exit_code": rc,
        "bindings": n_bindings,
        "per_command_timeout_s": per_command,
        "step_budget_s": UPTAKE_STEP_BUDGET_S,
        "timed_out": timed_out,
        "executions_before": before,
        "executions_after": after,
        "executions_new": after - before,
        "tests_passed": passed,
        "tests_failed": (after - before) - passed,
        # TEST RESULT only — never a lesson verdict, never enforcement.
        "human_acceptance": None,
        "lesson_mutated": False,
        "error": None,
    }


def _lesson_uptake_step(dry_run: bool) -> dict:
    """Best-effort uptake witness step. Failure → WARNINGS, never a loop error.

    A dry pass writes nothing (the consumer appends execution rows), so it is
    skipped exactly like the BL02 producer step.
    """
    arrow = "LESSON → ACCEPTANCE TEST (uptake witness)"
    if dry_run:
        return {"arrow": arrow, "status": "SKIPPED_DRY_RUN", "error": None}
    up = _run_step("lesson_uptake", _run_lesson_uptake)
    if not up["ok"]:
        WARNINGS.append({"step": "lesson_uptake", "warning": up["error"]})
        return {"arrow": arrow, "status": "ERROR", "error": up["error"]}
    return up["result"]


# ───────────────────────── FULL LOOP ─────────────────────────


def run_full_loop(dry_run: bool = False) -> dict:
    """Run the full CHRON loop: all three arrows + prediction generation.

    This is the runtime that closes the open loop.
    Run daily via cron, or manually.

    Arrow 0: Events → Predictions (generate if none exist)
    Arrow 1: Experience → Memory (bridge + FQ poll)
    Arrow 2: Outcome → Learning (verify + extract lessons)
    Arrow 3: Memory → Policy (evaluate promotions)
    """
    result = {
        "loop_id": f"loop-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}",
        "started_at": _now_iso(),
        "arrows": {},
    }
    errors: list[dict] = []
    WARNINGS.clear()

    # Measure the episode delta instead of trusting a sub-step's self-report.
    # 2026-09-18: delta.episodes_created summed `bridge.episodes_created` +
    # `fq_poll.episodes_created`, but run_bridge() returns new_receipts/
    # total_lines/offset and has NO episodes_created key — so the sum was
    # structurally guaranteed to read 0 while the store grew. Measured live:
    # store went 50470 -> 50505 across a run that reported episodes_created=0.
    # A delta a component reports about itself is a claim; a before/after count
    # is a measurement.
    episodes_before = get_store().count()

    # Arrow 0: Events → Predictions (ensure predictions exist for all events)
    from chron.chron_prediction import generate_from_chron_events, get_active

    active_before = len(get_active())
    gen = (
        _run_step("events_to_predictions", generate_from_chron_events)
        if not dry_run
        else {"ok": True, "result": [], "error": None}
    )
    if not gen["ok"]:
        errors.append({"step": "events_to_predictions", "error": gen["error"]})
    new_preds = gen["result"] or []
    active_after = len(get_active())
    result["arrows"]["events_to_predictions"] = {
        "arrow": "EVENTS → PREDICTIONS",
        "delta": {
            "new_generated": len(new_preds),
            "active_before": active_before,
            "active_after": active_after,
        },
        "status": "ERROR"
        if not gen["ok"]
        else ("GENERATED" if new_preds else "ALREADY_CURRENT"),
        "error": gen["error"],
    }

    # Arrow 1: Experience → Memory (bridge + FQ poll)
    exp = _run_step("experience_to_memory", arrow_experience_to_memory, dry_run)
    if not exp["ok"]:
        errors.append({"step": "experience_to_memory", "error": exp["error"]})
        result["arrows"]["experience_to_memory"] = {
            "arrow": "EXPERIENCE → MEMORY",
            "status": "ERROR",
            "error": exp["error"],
        }
    else:
        result["arrows"]["experience_to_memory"] = exp["result"]

    # Arrow 2: Outcome → Learning (verify + extract lessons)
    out = _run_step("outcome_to_learning", arrow_outcome_to_learning, dry_run)
    if not out["ok"]:
        errors.append({"step": "outcome_to_learning", "error": out["error"]})
        result["arrows"]["outcome_to_learning"] = {
            "arrow": "OUTCOME → LEARNING",
            "status": "ERROR",
            "error": out["error"],
        }
    else:
        result["arrows"]["outcome_to_learning"] = out["result"]

    # Arrow 3: Memory → Policy (evaluate promotions)
    pol = _run_step("memory_to_policy", arrow_memory_to_policy, dry_run)
    if not pol["ok"]:
        errors.append({"step": "memory_to_policy", "error": pol["error"]})
        result["arrows"]["memory_to_policy"] = {
            "arrow": "MEMORY → POLICY",
            "status": "ERROR",
            "error": pol["error"],
        }
    else:
        result["arrows"]["memory_to_policy"] = pol["result"]

    # BL02 producer step — regenerates the calibration artifact that FED routing
    # already reads (fed_router.py:49). Skipped on a dry pass because a dry run
    # writes nothing at all (invariant established 2026-09-18).
    if dry_run:
        result["arrows"]["bl02_calibration"] = {
            "arrow": "CALIBRATION → ROUTING ADVISORY",
            "status": "SKIPPED_DRY_RUN",
            "error": None,
        }
    else:
        bl02 = _run_step("bl02_calibration", _refresh_bl02_calibration)
        if not bl02["ok"]:
            errors.append({"step": "bl02_calibration", "error": bl02["error"]})
            result["arrows"]["bl02_calibration"] = {
                "arrow": "CALIBRATION → ROUTING ADVISORY",
                "status": "ERROR",
                "error": bl02["error"],
            }
        else:
            result["arrows"]["bl02_calibration"] = bl02["result"]

    # Lesson→acceptance-test uptake consumer — wired 2026-11-30 on "sah — wire
    # lesson_uptake into loop closer". The consumer existed but was unscheduled;
    # it now joins the existing 07:15 closer (no new cron). Best-effort witness:
    # a TEST RESULT, never a lesson verdict and never enforcement.
    result["arrows"]["lesson_uptake"] = _lesson_uptake_step(dry_run)

    result["completed_at"] = _now_iso()

    # ── DELTA: what changed because of this run ──
    e2m = result["arrows"].get("experience_to_memory", {})
    o2l = result["arrows"].get("outcome_to_learning", {})
    m2p = result["arrows"].get("memory_to_policy", {})
    bl02r = result["arrows"].get("bl02_calibration", {})
    episodes_after = get_store().count()
    delta = {
        "episodes_created": episodes_after - episodes_before,
        "episodes_created_reported": {
            "bridge": (e2m.get("bridge") or {}).get("episodes_created", 0),
            "fq_poll": (e2m.get("fq_poll") or {}).get("episodes_created", 0),
        },
        "predictions_verified": (
            (o2l.get("verify_result") or {}).get("verified_correct", 0)
            + (o2l.get("verify_result") or {}).get("verified_incorrect", 0)
        ),
        "predictions_new": (
            result["arrows"]["events_to_predictions"]["delta"].get("new_generated", 0)
        ),
        "lessons_extracted": o2l.get("lessons_extracted", 0),
        "outcomes_unclassified": o2l.get("outcomes_unclassified", 0),
        "policies_promoted": m2p.get("promoted", 0),
        # A LEVEL, not a change: how many actors FED routing can currently steer.
        # Excluded from the ACTIVE test below — a nonzero count is a property of
        # the store, not something this run did. None means the step did not run.
        "bl02_routable_actors": (bl02r.get("after") or {}).get("routable_actors"),
        # A change: new acceptance-test witness rows this run produced (0 on a
        # dry pass or if the uptake step errored — neither carries the key).
        "uptake_executions_new": result["arrows"].get("lesson_uptake", {}).get(
            "executions_new", 0
        ),
    }

    # ── STATE: what is true after this run ──
    state = _run_step("store_state", _store_state)
    if not state["ok"]:
        errors.append({"step": "store_state", "error": state["error"]})
        state_val = None
    else:
        state_val = state["result"]

    # ── STATUS: three-way, so a reader can tell quiet from broken ──
    #   DEGRADED — a step failed; the entry says which one
    #   QUIET    — nothing errored, nothing was due; state is the evidence
    #   ACTIVE   — this run changed something
    if errors:
        status = "DEGRADED"
    elif any(
        v
        for k, v in delta.items()
        if k
        not in ("predictions_new", "episodes_created_reported", "bl02_routable_actors")
    ):
        status = "ACTIVE"
    else:
        status = "QUIET"

    result["summary"] = {
        "status": status,
        "delta": delta,
        "state": state_val,
        "errors": errors,
    }

    # Best-effort outbound: recorded as a warning, not an error. A dark receipt
    # lane does not mean CHRON failed, but a reader must be able to see it.
    if not dry_run:
        cf_ok, cf_err = _inject_carry_forward(result["summary"])
        if not cf_ok:
            WARNINGS.append({"step": "carry_forward_inject", "warning": cf_err})

    result["summary"]["warnings"] = list(WARNINGS)

    # A dry pass writes nothing at all — including this log. (2026-09-18)
    if not dry_run:
        _log_loop("FULL_LOOP", result["summary"])

    return result


# ───────────────────────── CARRY FORWARD INJECTION ─────────────────────────


def _inject_carry_forward(summary: dict) -> tuple[bool, str | None]:
    """Inject CHRON temporal briefing into carry_forward.json.

    The next session's agent reads carry_forward.json on wake-up
    and immediately gains temporal awareness.

    Returns (ok, error). Best-effort by design — CHRON works without
    carry_forward — but the outcome is reported rather than discarded, because a
    silent failure here means every future session wakes without temporal
    awareness and nobody can tell. (2026-09-18)
    """
    try:
        import subprocess

        result = subprocess.run(
            [sys.executable, "/root/scripts/carry_forward.py", "chron-inject"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode == 0:
            return True, None
        return (
            False,
            f"carry_forward exited {result.returncode}: {(result.stderr or '').strip()[:120]}",
        )
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


# ───────────────────────── LOGGING ─────────────────────────


def _log_loop(arrow: str, data: dict) -> None:
    """Append to loop log.

    The outbound arifFlow emit runs BEFORE the entry is serialised, so a receipt
    failure is captured in the record rather than appended to the in-memory dict
    after the fact (which would have written it nowhere). (2026-09-18)
    """
    LOOP_LOG.parent.mkdir(parents=True, exist_ok=True)

    # Push to arifFlow as receipt (makes CHRON visible to federation)
    if arrow == "FULL_LOOP":
        ok, err = _emit_ariflow_receipt(data)
        if not ok:
            WARNINGS.append({"step": "arifflow_receipt", "warning": err})
        data["warnings"] = list(WARNINGS)

    entry = {
        "timestamp": _now_iso(),
        "arrow": arrow,
        "data": data,
    }
    with open(LOOP_LOG, "a") as f:
        f.write(json.dumps(entry, default=str) + "\n")


def _emit_ariflow_receipt(data: dict) -> tuple[bool, str | None]:
    """Emit CHRON loop summary as arifFlow receipt.

    This makes temporal intelligence visible to FQ monitoring,
    FRAME drift detection, and the entire federation.

    Returns (ok, error) — reported, not swallowed: a dark receipt lane means the
    federation stops seeing CHRON run while CHRON believes it reported.
    (2026-09-18)
    """
    try:
        import urllib.request
        import uuid

        receipt = {
            "receipt_id": str(uuid.uuid4()),
            "created_at": _now_iso(),
            "actor_id": "chron",
            "session_id": f"chron-loop-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}",
            "step_type": "Verify",
            "step_number": 0,
            "cost_ns": 0,
            "epistemic_label": "Derivation",
            "floor_verdict": "Pass",
            "cooling_decision": "None",
            "summary": (
                f"CHRON loop [{data.get('status')}]: "
                f"episodes={(data.get('delta') or {}).get('episodes_created', 0)}, "
                f"verified={(data.get('delta') or {}).get('predictions_verified', 0)}, "
                f"lessons={(data.get('delta') or {}).get('lessons_extracted', 0)}, "
                f"policies={(data.get('delta') or {}).get('policies_promoted', 0)}, "
                f"errors={len(data.get('errors') or [])}"
            ),
            "routed_organ": "chron",
            "payload": data,
        }

        req = urllib.request.Request(
            "http://127.0.0.1:7073/ingest",
            data=json.dumps(receipt).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            if resp.status == 200:
                return True, None
            return False, f"arifFlow returned {resp.status}"
    except Exception as e:
        # arifFlow down → CHRON still works, but the gap is now visible.
        return False, f"{type(e).__name__}: {e}"


# ───────────────────────── CLI ─────────────────────────


def main() -> int:
    import sys

    args = sys.argv[1:]
    dry_run = "--dry-run" in args

    if args and args[0] == "arrows":
        # Run individual arrows
        if "1" in args or "experience" in args:
            r = arrow_experience_to_memory()
            print(f"Arrow 1 (Experience→Memory): {json.dumps(r, indent=2)}")
        if "2" in args or "outcome" in args:
            r = arrow_outcome_to_learning(dry_run=dry_run)
            print(f"Arrow 2 (Outcome→Learning): {json.dumps(r, indent=2)}")
        if "3" in args or "memory" in args:
            r = arrow_memory_to_policy()
            print(f"Arrow 3 (Memory→Policy): {json.dumps(r, indent=2)}")
        return 0

    # Full loop
    result = run_full_loop(dry_run=dry_run)
    s = result["summary"]
    print(f"CHRON Loop Closer — {result['loop_id']}")
    print(f"  Status: {s['status']}")
    print("  Delta (what this run changed):")
    for k, v in s["delta"].items():
        print(f"    {k}: {v}")
    print("  State (what is true now):")
    for k, v in (s.get("state") or {}).items():
        print(f"    {k}: {v}")
    if s.get("errors"):
        print("  Errors:")
        for e in s["errors"]:
            print(f"    {e['step']}: {e['error']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
