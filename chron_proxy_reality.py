"""CHRON Proxy-Reality Correlation — tracks whether proxy improvements
correlate with reality improvements.

Implements Gap 2 of the Proxy-Reality Paradox doctrine:
  "CHRON adds a proxy-reality correlation metric — track whether improving
   a proxy correlates with improving the reality it represents."

Each organ declares a proxy→reality pair in its init-to-seal prompt.
This module tracks observations over time and computes whether proxy
trends match reality trends — or diverge.

Divergence states:
  HEALTHY     — proxy ↑, reality ↑  (or both stable)
  GAMING      — proxy ↑, reality ↓  (proxy being optimized, reality ignored)
  WRONG_PROXY — proxy ↓, reality ↑  (wrong metric being tracked)
  FAILING     — proxy ↓, reality ↓  (systemic degradation)
  UNKNOWN     — insufficient data

DITEMPA BUKAN DIBERI ⚒️
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

DATA_DIR = Path("/root/chron/data")
PAIRS_FILE = DATA_DIR / "proxy_reality_pairs.json"
OBSERVATIONS_FILE = DATA_DIR / "proxy_reality_observations.jsonl"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _ensure_dir():
    DATA_DIR.mkdir(parents=True, exist_ok=True)


# ───────────────────────── PAIR REGISTRY ─────────────────────────


def _load_pairs() -> dict[str, dict]:
    if not PAIRS_FILE.exists():
        return {}
    try:
        return json.loads(PAIRS_FILE.read_text())
    except Exception:
        return {}


def _save_pairs(pairs: dict[str, dict]):
    _ensure_dir()
    PAIRS_FILE.write_text(json.dumps(pairs, indent=2, default=str))


def register_pair(
    organ: str,
    proxy_name: str,
    proxy_description: str,
    reality_name: str,
    reality_description: str,
    divergence_threshold: float = 0.3,
    diagnostic_question: str = "",
) -> dict:
    """Register a proxy→reality pair for an organ.

    Args:
        organ: organ name (e.g., "GEOX", "WEALTH", "333-AGI")
        proxy_name: short name for the proxy metric
        proxy_description: what the proxy measures
        reality_name: short name for the reality metric
        reality_description: what reality it should represent
        divergence_threshold: min delta between proxy and reality trends
            to flag divergence (0.0-1.0)
        diagnostic_question: the "every X must ask" question from init-to-seal

    Returns:
        The registered pair record.
    """
    pairs = _load_pairs()
    pair_id = f"pr-{organ.lower()}-{uuid.uuid4().hex[:8]}"

    pair = {
        "pair_id": pair_id,
        "organ": organ,
        "proxy_name": proxy_name,
        "proxy_description": proxy_description,
        "reality_name": reality_name,
        "reality_description": reality_description,
        "divergence_threshold": divergence_threshold,
        "diagnostic_question": diagnostic_question,
        "status": "ACTIVE",
        "registered_at": _now_iso(),
        "last_observed_proxy_at": None,
        "last_observed_reality_at": None,
        "last_correlation_state": "UNKNOWN",
    }

    pairs[pair_id] = pair
    _save_pairs(pairs)
    return pair


def list_pairs(organ: Optional[str] = None) -> list[dict]:
    """List registered pairs, optionally filtered by organ."""
    pairs = _load_pairs()
    result = list(pairs.values())
    if organ:
        result = [p for p in result if p["organ"].upper() == organ.upper()]
    return result


# ───────────────────────── OBSERVATIONS ─────────────────────────


def _load_observations(pair_id: Optional[str] = None) -> list[dict]:
    """Load observations, optionally filtered by pair_id."""
    if not OBSERVATIONS_FILE.exists():
        return []
    obs = []
    with open(OBSERVATIONS_FILE) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                if pair_id is None or rec.get("pair_id") == pair_id:
                    obs.append(rec)
            except json.JSONDecodeError:
                continue
    return obs


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    """Parse an ISO-8601 timestamp into UTC datetime, or None if invalid."""
    if not ts or not isinstance(ts, str):
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _deduplicate_observations(rows: list[dict]) -> tuple[list[dict], int]:
    """Filter consecutive/exact duplicate observations on read while preserving store history."""
    deduped: list[dict] = []
    seen_exact: set[tuple] = set()
    last_by_key: dict[tuple[str, str, str, str], datetime] = {}
    duplicates = 0

    for row in rows:
        mtype = str(row.get("metric_type") or "")
        val = row.get("value")
        unit = str(row.get("unit") or "")
        src = str(row.get("source") or "")
        ev = str(row.get("evidence_ref") or "")
        obs_at = str(row.get("observed_at") or "")
        exact_key = (mtype, val, unit, src, ev, obs_at)
        if exact_key in seen_exact:
            duplicates += 1
            continue
        seen_exact.add(exact_key)

        dt = _parse_iso(obs_at)
        burst_key = (mtype, str(val), unit, src)
        if dt is not None and burst_key in last_by_key:
            if abs((dt - last_by_key[burst_key]).total_seconds()) < 2.0:
                duplicates += 1
                continue
        if dt is not None:
            last_by_key[burst_key] = dt
        deduped.append(row)

    return deduped, duplicates


def observe(
    pair_id: str,
    metric_type: str,
    value: float,
    unit: str = "",
    source: str = "",
    evidence_ref: str = "",
    observed_at: Optional[str] = None,
) -> dict:
    """Record an observation for a proxy or reality metric.

    Args:
        pair_id: the proxy-reality pair ID
        metric_type: "proxy" or "reality"
        value: the observed value (normalized to 0.0-1.0 where possible)
        unit: unit of measurement
        source: what tool/system produced this value
        evidence_ref: path or URL to supporting evidence
        observed_at: optional ISO-8601 observation timestamp (preserves original
            measurement time instead of overwriting with drain/ingest time)

    Returns:
        The observation record.
    """
    if metric_type not in ("proxy", "reality"):
        raise ValueError("metric_type must be 'proxy' or 'reality'")

    pairs = _load_pairs()
    if pair_id not in pairs:
        raise ValueError(f"Unknown pair_id: {pair_id}")

    stamp = observed_at or _now_iso()
    obs = {
        "observation_id": f"obs-{uuid.uuid4().hex[:12]}",
        "pair_id": pair_id,
        "metric_type": metric_type,
        "value": float(value),
        "unit": unit,
        "source": source,
        "evidence_ref": evidence_ref,
        "observed_at": stamp,
    }

    _ensure_dir()
    with open(OBSERVATIONS_FILE, "a") as f:
        f.write(json.dumps(obs, default=str) + "\n")

    # Update pair's last-observed timestamp only if newer or unset
    ts_key = f"last_observed_{metric_type}_at"
    prev_dt = _parse_iso(pairs[pair_id].get(ts_key))
    cur_dt = _parse_iso(stamp)
    if prev_dt is None or (cur_dt is not None and cur_dt >= prev_dt):
        pairs[pair_id][ts_key] = stamp
    _save_pairs(pairs)

    return obs


# ───────────────────────── CORRELATION ─────────────────────────


def _compute_trend(values: list[float], window: int = 5) -> str:
    """Compute trend direction from the last N values without dip-recovery artifacts.

    Returns: "up", "down", "flat", or "insufficient"
    """
    recent = values[-window:]
    n = len(recent)
    if n < 2:
        return "insufficient"

    scale = max(1.0, max(abs(v) for v in recent))
    threshold = 0.05 * scale

    # Explicit V-shape / dip-recovery guard: if latest sample recovered to or above
    # window start from an interior dip, never classify as downward degradation.
    if n >= 3 and recent[-1] >= recent[0] - 1e-9 and recent[-1] > recent[-2]:
        if recent[-1] - recent[0] > threshold:
            return "up"
        return "flat"

    x_mean = (n - 1) / 2.0
    y_mean = sum(recent) / n
    denom = sum((i - x_mean) ** 2 for i in range(n))
    slope = sum((i - x_mean) * (recent[i] - y_mean) for i in range(n)) / denom if denom > 0 else 0.0
    net_change = slope * (n - 1)

    if net_change > threshold:
        return "up"
    if net_change < -threshold:
        return "down"
    return "flat"


def _trend_to_delta(trend: str) -> int:
    """Convert trend to numeric for correlation comparison."""
    return {"up": 1, "down": -1, "flat": 0, "insufficient": 0}[trend]


# POLICY_CHOICE_UNRATIFIED (F13 ENFORCEMENT_REPAIR P3, 2026-12-16): the 0.50
# adequacy floor is an engineering placeholder — no derivation, calibration, or
# F13 ratification exists for any unit below. Value kept unchanged pending a
# sovereign ruling; do not cite them as a derived standard.
ADEQUACY_FLOORS_BY_UNIT: dict[str, float] = {
    "healthy_actor_fraction": 0.50,  # POLICY_CHOICE_UNRATIFIED — placeholder, not derived
    "probe_agreement_fraction": 0.50,  # POLICY_CHOICE_UNRATIFIED — placeholder, not derived
    "task_success_0_1": 0.50,  # POLICY_CHOICE_UNRATIFIED — placeholder, not derived
    "ratio": 0.50,  # POLICY_CHOICE_UNRATIFIED — placeholder, not derived
    "fraction": 0.50,  # POLICY_CHOICE_UNRATIFIED — placeholder, not derived
}


def compute_correlation(
    pair_id: str,
    window: int = 5,
    *,
    persist: bool = False,
    max_age_hours: float = 168.0,
    reality_min_adequate: Optional[float] = None,
    now_utc: Optional[datetime] = None,
) -> dict:
    """Compute epistemic proxy-reality correlation for a single pair (pure read by default).

    Separates coverage, freshness, attribution, source independence, unit
    compatibility, trend, and absolute adequacy before ever returning HEALTHY.
    """
    pairs = _load_pairs()
    pair = pairs.get(pair_id)
    if not pair:
        return {"error": f"Unknown pair_id: {pair_id}"}

    raw_obs = _load_observations(pair_id)
    obs, duplicate_count = _deduplicate_observations(raw_obs)
    proxy_rows = [o for o in obs if o.get("metric_type") == "proxy"]
    reality_rows = [o for o in obs if o.get("metric_type") == "reality"]

    proxy_win_rows = proxy_rows[-window:]
    reality_win_rows = reality_rows[-window:]
    proxy_values = [o["value"] for o in proxy_rows]
    reality_values = [o["value"] for o in reality_rows]

    proxy_trend = _compute_trend(proxy_values, window)
    reality_trend = _compute_trend(reality_values, window)
    proxy_delta = _trend_to_delta(proxy_trend)
    reality_delta = _trend_to_delta(reality_trend)

    proxy_units = sorted({str(o.get("unit") or "").strip() for o in proxy_win_rows})
    reality_units = sorted({str(o.get("unit") or "").strip() for o in reality_win_rows})
    proxy_sources = sorted({str(o.get("source") or "").strip() for o in proxy_win_rows})
    reality_sources = sorted({str(o.get("source") or "").strip() for o in reality_win_rows})

    unattributed = (
        any(not s for s in proxy_sources)
        or any(not s for s in reality_sources)
    )
    units_valid = (
        len(proxy_units) == 1
        and len(reality_units) == 1
        and bool(proxy_units[0])
        and bool(reality_units[0])
    )
    sources_disjoint = (
        bool(proxy_sources)
        and bool(reality_sources)
        and not unattributed
        and set(proxy_sources).isdisjoint(set(reality_sources))
    )

    ref_now = now_utc or datetime.now(timezone.utc)
    p_latest_dt = _parse_iso(proxy_win_rows[-1].get("observed_at")) if proxy_win_rows else None
    r_latest_dt = _parse_iso(reality_win_rows[-1].get("observed_at")) if reality_win_rows else None
    p_age_h = round((ref_now - p_latest_dt).total_seconds() / 3600.0, 2) if p_latest_dt else None
    r_age_h = round((ref_now - r_latest_dt).total_seconds() / 3600.0, 2) if r_latest_dt else None
    fresh = (
        p_age_h is not None
        and r_age_h is not None
        and p_age_h <= max_age_hours
        and r_age_h <= max_age_hours
    )

    reality_unit = reality_units[0] if len(reality_units) == 1 else ""
    if reality_min_adequate is not None:
        floor: Optional[float] = float(reality_min_adequate)
    elif pair.get("reality_min_adequate") is not None:
        floor = float(pair["reality_min_adequate"])
    elif reality_unit in ADEQUACY_FLOORS_BY_UNIT:
        floor = ADEQUACY_FLOORS_BY_UNIT[reality_unit]
    else:
        floor = None

    reality_latest = reality_values[-1] if reality_values else None
    proxy_latest = proxy_values[-1] if proxy_values else None
    bounded_reality = (
        floor is not None
        and bool(reality_win_rows)
        and 0.0 <= min(o["value"] for o in reality_win_rows)
        and max(o["value"] for o in reality_win_rows) <= 1.0
    )
    if floor is None:
        reality_adequate = True
        adequacy_status = "DOMAIN_FLOOR_UNCONFIGURED"
    elif reality_latest is not None and bounded_reality:
        reality_adequate = reality_latest >= floor
        adequacy_status = "ADEQUATE" if reality_adequate else "BELOW_FLOOR"
    else:
        reality_adequate = True
        adequacy_status = "UNBOUNDED_DOMAIN"

    blockers: list[str] = []
    if proxy_trend == "insufficient" or reality_trend == "insufficient":
        blockers.append("COVERAGE_INSUFFICIENT")
    if unattributed:
        blockers.append("UNATTRIBUTED_OBSERVATION")
    if not units_valid:
        blockers.append("INCOMPATIBLE_OR_MISSING_UNITS")
    if not fresh:
        blockers.append("STALE_OBSERVATIONS")
    if not sources_disjoint and not unattributed and proxy_sources and reality_sources:
        blockers.append("SAME_SOURCE_NOT_INDEPENDENT")
    if not reality_adequate:
        blockers.append("REALITY_BELOW_ADEQUACY_FLOOR")

    div_thresh = float(pair.get("divergence_threshold", 0.3))
    bounded_proxy = bool(proxy_win_rows) and 0.0 <= min(o["value"] for o in proxy_win_rows) and max(o["value"] for o in proxy_win_rows) <= 1.0
    gap_exceeded = (
        bounded_proxy
        and bounded_reality
        and proxy_latest is not None
        and reality_latest is not None
        and (proxy_latest - reality_latest) >= div_thresh
    )

    # Fail-closed classification: insufficient/stale/unattributed/unit-invalid never read HEALTHY
    if "COVERAGE_INSUFFICIENT" in blockers or "UNATTRIBUTED_OBSERVATION" in blockers or "INCOMPATIBLE_OR_MISSING_UNITS" in blockers or "STALE_OBSERVATIONS" in blockers:
        state = "UNKNOWN"
    elif not reality_adequate:
        # Persistent low reality + optimistic/non-falling proxy is GAMING; both falling/low is FAILING
        if proxy_delta > 0 or (proxy_delta == 0 and proxy_latest is not None and proxy_latest >= 1.0):
            state = "GAMING"
        else:
            state = "FAILING"
    elif proxy_delta > 0 and reality_delta < 0:
        state = "GAMING"
    elif proxy_delta < 0 and reality_delta > 0:
        state = "WRONG_PROXY"
    elif proxy_delta < 0 or reality_delta < 0:
        if proxy_delta == 0 and reality_delta < 0:
            state = "FAILING"
        elif proxy_delta < 0 and reality_delta == 0:
            state = "WRONG_PROXY"
        else:
            state = "FAILING"
    elif proxy_delta > 0 and reality_delta == 0:
        blockers.append("PROXY_RISING_REALITY_FLAT")
        state = "UNKNOWN"
    elif gap_exceeded:
        blockers.append("POSITIVE_PROXY_GAP_EXCEEDS_THRESHOLD")
        state = "GAMING"
    elif not sources_disjoint:
        state = "UNKNOWN"
    else:
        state = "HEALTHY"

    result = {
        "pair_id": pair_id,
        "organ": pair["organ"],
        "proxy_name": pair["proxy_name"],
        "reality_name": pair["reality_name"],
        "diagnostic_question": pair.get("diagnostic_question", ""),
        "proxy_trend": proxy_trend,
        "reality_trend": reality_trend,
        "raw_observations": len(raw_obs),
        "deduplicated_observations": len(obs),
        "duplicate_count": duplicate_count,
        "proxy_observations": len(proxy_values),
        "reality_observations": len(reality_values),
        "proxy_latest": proxy_latest,
        "reality_latest": reality_latest,
        "proxy_window": proxy_values[-window:] if proxy_values else [],
        "reality_window": reality_values[-window:] if reality_values else [],
        "proxy_units": proxy_units,
        "reality_units": reality_units,
        "proxy_sources": proxy_sources,
        "reality_sources": reality_sources,
        "diagnostic_dimensions": {
            "trend": {"proxy": proxy_trend, "reality": reality_trend},
            "absolute_adequacy": {
                "adequate": None if floor is None else reality_adequate,
                "status": adequacy_status,
                "floor": floor if bounded_reality else None,
                "unit": reality_unit or None,
                "reality_latest": reality_latest,
            },
            "freshness": {
                "fresh": fresh,
                "proxy_age_hours": p_age_h,
                "reality_age_hours": r_age_h,
                "max_age_hours": max_age_hours,
            },
            "source_independence": {"disjoint": sources_disjoint},
            "unit_compatibility": {"valid": units_valid},
            "coverage": {"proxy_n": len(proxy_values), "reality_n": len(reality_values)},
            "intent_inferred": False,
            "blockers": blockers,
        },
        "correlation_state": state,
        "intent_inferred": False,
        "classification_note": (
            "proxy_divergence_not_deliberate_intent" if state == "GAMING" else None
        ),
        "is_divergent": state in ("GAMING", "WRONG_PROXY"),
        "diagnostic_needed": state in ("GAMING", "WRONG_PROXY", "FAILING"),
        "computed_at": _now_iso(),
    }

    if persist:
        pairs[pair_id]["last_correlation_state"] = state
        _save_pairs(pairs)

    return result


def compute_all(
    organ: Optional[str] = None,
    window: int = 5,
    *,
    persist: bool = False,
    max_age_hours: float = 168.0,
    reality_min_adequate: Optional[float] = None,
    now_utc: Optional[datetime] = None,
) -> dict:
    """Compute correlation for all registered pairs without mutating disk by default."""
    pairs = list_pairs(organ)
    results = [
        compute_correlation(
            pair["pair_id"],
            window,
            persist=persist,
            max_age_hours=max_age_hours,
            reality_min_adequate=reality_min_adequate,
            now_utc=now_utc,
        )
        for pair in pairs
    ]

    states = [r["correlation_state"] for r in results if "error" not in r]
    divergent = [r for r in results if r.get("is_divergent")]
    needs_diagnostic = [r for r in results if r.get("diagnostic_needed")]

    return {
        "pairs": results,
        "total": len(results),
        "healthy": sum(1 for s in states if s == "HEALTHY"),
        "gaming": sum(1 for s in states if s == "GAMING"),
        "wrong_proxy": sum(1 for s in states if s == "WRONG_PROXY"),
        "failing": sum(1 for s in states if s == "FAILING"),
        "unknown": sum(1 for s in states if s == "UNKNOWN"),
        "divergent_count": len(divergent),
        "needs_diagnostic_count": len(needs_diagnostic),
        "divergent_pairs": [
            {
                "organ": r["organ"],
                "proxy": r["proxy_name"],
                "reality": r["reality_name"],
                "state": r["correlation_state"],
                "question": r["diagnostic_question"],
                "blockers": r["diagnostic_dimensions"]["blockers"],
            }
            for r in divergent
        ],
        "computed_at": _now_iso(),
    }


# ───────────────────────── RECEIPT CLASSIFICATION ─────────────────────────


def classify_receipt_stream(records: list[dict]) -> dict:
    """Partition heterogeneous receipt/outcome records into 5 mutually exclusive classes.

    Prevents failed HTTP requests, repeated heartbeats, self-verifies, and
    read-only observations from inflating consequential outcome counts.
    """
    counts = {
        "OBSERVATION": 0,
        "VERIFICATION": 0,
        "FAILED_EXECUTION": 0,
        "REPEATED_RECEIPT": 0,
        "CONSEQUENTIAL_OUTCOME": 0,
    }
    seen_shapes: set[tuple] = set()

    for r in records:
        status_code = r.get("status_code")
        exit_code = r.get("exit_code")
        floor_verdict = str(r.get("floor_verdict") or "").strip()
        kind = str(r.get("kind") or "").strip().lower()

        is_failed = (
            (isinstance(status_code, (int, float)) and status_code >= 400)
            or (isinstance(exit_code, int) and exit_code != 0)
            or (floor_verdict and floor_verdict.lower() not in ("pass", "allow", "nominal"))
            or ("fail" in kind or "error" in kind)
        )
        if is_failed:
            counts["FAILED_EXECUTION"] += 1
            continue

        actor = str(r.get("actor_id") or "")
        step = str(r.get("step_type") or "")
        risk = str(r.get("risk_class") or "")
        meta = r.get("metadata") if isinstance(r.get("metadata"), dict) else {}
        ep_label = str(r.get("epistemic_label") or meta.get("epistemic_label") or "")
        method = str(r.get("method") or "")
        route = str(r.get("path") or r.get("tool") or "")

        shape = (actor, step, risk, ep_label, method, route, status_code)
        if bool(r.get("mechanical_self_verify")) or shape in seen_shapes:
            counts["REPEATED_RECEIPT"] += 1
            continue
        seen_shapes.add(shape)

        step_lower = step.lower()
        if step_lower == "verify":
            counts["VERIFICATION"] += 1
        elif risk == "T0Observe" or step_lower in ("route", "observe", "probe"):
            counts["OBSERVATION"] += 1
        elif step_lower == "execute" or (isinstance(status_code, (int, float)) and 200 <= status_code < 300):
            counts["CONSEQUENTIAL_OUTCOME"] += 1
        else:
            counts["OBSERVATION"] += 1

    return {"total": len(records), "counts": counts}


# ───────────────────────── SEED DEFAULTS ─────────────────────────

# Pre-registered pairs from init-to-seal proxy→reality blocks.
# These are registered on first import if no pairs exist yet.

DEFAULT_PAIRS = [
    {
        "organ": "333-AGI",
        "proxy_name": "test_pass_rate",
        "proxy_description": "Code compiles, tests pass, benchmark score improves",
        "reality_name": "intended_outcome",
        "reality_description": "Real-world intended outcome actually achieved",
        "diagnostic_question": "Does passing this test mean the problem is actually solved, or only that the test is satisfied?",
    },
    {
        "organ": "GEOX",
        "proxy_name": "interpretation_score",
        "proxy_description": "Seismic interpretation, well log analysis, prospect evaluation scores",
        "reality_name": "subsurface_truth",
        "reality_description": "Actual subsurface geology — what is really down there",
        "diagnostic_question": "Does this model fit the data because it's correct, or because I haven't measured the dimension that would falsify it?",
    },
    {
        "organ": "WEALTH",
        "proxy_name": "computed_metrics",
        "proxy_description": "Market data feeds, computed NPV/EMV, risk metrics",
        "reality_name": "capital_position",
        "reality_description": "Actual capital position, liquidity, and downside exposure",
        "diagnostic_question": "Does this number reflect current reality, or only the last time we measured?",
    },
    {
        "organ": "WELL",
        "proxy_name": "vitality_scores",
        "proxy_description": "Biometric scores, vitality indices, triadic snapshot numbers",
        "reality_name": "human_state",
        "reality_description": "Actual human state — energy, readiness, dignity, meaning",
        "diagnostic_question": "Does this score capture the human, or only the dimension I can measure?",
    },
    {
        "organ": "arifFlow",
        "proxy_name": "fq_ratio",
        "proxy_description": "FQ ratio, receipt count, step-type distribution",
        "reality_name": "metabolic_health",
        "reality_description": "Actual metabolic health — is the federation learning from its actions?",
        "diagnostic_question": "Does this ratio show learning, or only activity?",
    },
    {
        "organ": "FRAME",
        "proxy_name": "drift_signals",
        "proxy_description": "Drift signals, behavioral metrics, trend monotonicity",
        "reality_name": "institutional_drift",
        "reality_description": "Actual institutional drift — is the federation getting worse at what matters?",
        "diagnostic_question": "Does this signal reflect real degradation, or only measurement noise on a proxy?",
    },
    {
        "organ": "FED",
        "proxy_name": "route_decision",
        "proxy_description": "Model routing decision, latency, token count, cost",
        "reality_name": "task_outcome",
        "reality_description": "Actual capability-to-task fit — did the model solve the problem?",
        "diagnostic_question": "Does this model choice optimize cost, or actual task outcome?",
    },
    {
        "organ": "CHRON",
        "proxy_name": "prediction_record",
        "proxy_description": "Timestamps, prediction records, calibration statistics",
        "reality_name": "genuine_falsification",
        "reality_description": "Actual temporal ordering and genuine falsification by outcomes",
        "diagnostic_question": "Was this falsifiable before the outcome, or only interpretable after?",
    },
    {
        "organ": "HERMES",
        "proxy_name": "validated_claims",
        "proxy_description": "Validated claims, qualia boundary classifications",
        "reality_name": "human_experience",
        "reality_description": "Actual human experience — what the person is really feeling, meaning, needing",
        "diagnostic_question": "Does this validated claim capture the human, or only what I can access about them?",
    },
    {
        "organ": "arifOS",
        "proxy_name": "session_binding",
        "proxy_description": "Session binding, SCT token validity, identity hash match",
        "reality_name": "current_authority",
        "reality_description": "Actual identity and authority of the actor at execution time",
        "diagnostic_question": "Does this token prove current authority, or only past authorization?",
    },
    {
        "organ": "A-FORGE",
        "proxy_name": "receipt_chain",
        "proxy_description": "Command exit code, receipt minted, hash chain intact",
        "reality_name": "system_state_change",
        "reality_description": "Actual system state change — did the mutation produce the intended effect?",
        "diagnostic_question": "Does the receipt prove the effect, or only that the command ran?",
    },
    {
        "organ": "888-APEX",
        "proxy_name": "floor_scores",
        "proxy_description": "Floor evaluation scores, pass/fail counts, checklist completion",
        "reality_name": "constitutional_fitness",
        "reality_description": "Constitutional fitness — whether the action is actually safe and wise",
        "diagnostic_question": "Do these floor scores reflect constitutional safety, or only formal compliance?",
    },
    {
        "organ": "555-ASI",
        "proxy_name": "multimodal_confidence",
        "proxy_description": "Multimodal analysis output, confidence scores, classification labels",
        "reality_name": "actual_content",
        "reality_description": "Actual content, meaning, and provenance of the image/audio/video",
        "diagnostic_question": "Does my confidence reflect the evidence, or only the fluency of my output?",
    },
    {
        "organ": "AAA",
        "proxy_name": "dashboard_status",
        "proxy_description": "Displayed organ status, agent registry, cockpit dashboard",
        "reality_name": "organ_state",
        "reality_description": "Actual organ state — is each organ really doing what the dashboard says?",
        "diagnostic_question": "Does this dashboard show reality, or only the last successful probe?",
    },
]


def seed_defaults() -> int:
    """Register default pairs if none exist. Returns count registered."""
    if _load_pairs():
        return 0  # already seeded
    count = 0
    for p in DEFAULT_PAIRS:
        register_pair(**p)
        count += 1
    return count
