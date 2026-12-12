"""CHRON Frame — independent witness integration.

FRAME sits outside CHRON. FRAME:
  - Witnesses CHRON's outputs
  - Challenges contradictions
  - Provides independent reality grounding
  - Can say CHRON is wrong without permission

No self-certification. FRAME is the independent observer.

DITEMPA BUKAN DIBERI ⚒️
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

try:
    from chron_query import compute_ev_id, compute_query_id, record_query
except ImportError:
    from chron.chron_query import compute_ev_id, compute_query_id, record_query

FRAME_URL = "http://127.0.0.1:18085"
CHRON_DATA = Path("/root/chron/data")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


# ───────────────────────── FRAME WITNESS ─────────────────────────


def request_witness(
    claim: str,
    evidence: list[str],
    source: str = "chron",
    claim_id: str | None = None,
    query_id: str | None = None,
    query_context: dict[str, Any] | None = None,
) -> dict:
    """Log a witness request for FRAME with a canonical query_id coordinate.

    This function ONLY writes the request row. The HTTP call to FRAME lives in
    server.chron_frame_witness; keeping the I/O boundary explicit prevents a
    caller from believing a request was sent when it was only recorded.

    FRAME returns:
      - witness_verdict: CONFIRMED | CONTESTED | UNVERIFIABLE
      - evidence_quality: OBSERVED | INFERRED | SPECULATIVE
      - contradictions: list of contradicting evidence
      - confidence: 0-1

    FRAME does NOT return SEAL/HOLD — that's arifOS's job.
    FRAME only witnesses reality.
    """
    claim_id = (
        claim_id or f"frame-req-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')}"
    )
    if not query_id:
        ctx = query_context or {}
        target_digest = ctx.get("target_digest") or hashlib.sha256(claim.encode("utf-8")).hexdigest()
        qrec = record_query(
            target_digest=target_digest,
            provider=ctx.get("provider", source),
            profile_digest=ctx.get("profile_digest", "chron-frame/v1"),
            operation=ctx.get("operation", "request_witness"),
            parameters=ctx.get("parameters") or {"evidence_count": len(evidence)},
            authority_digest=ctx.get("authority_digest"),
            policy_digest=ctx.get("policy_digest"),
        )
        query_id = qrec["query_id"]

    # Store the witness request
    request = {
        "claim_id": claim_id,
        "query_id": query_id,
        "timestamp": _now_iso(),
        "claim": claim,
        "evidence": evidence,
        "source": source,
        "status": "PENDING",
    }

    request_file = CHRON_DATA / "frame_requests.jsonl"
    request_file.parent.mkdir(parents=True, exist_ok=True)
    with open(request_file, "a") as f:
        f.write(json.dumps(request, default=str) + "\n")

    return {
        "status": "PENDING",
        "message": "Witness request logged. FRAME processes asynchronously.",
        "request": request,
    }


def check_witness_results(claim_id: str | None = None) -> list[dict]:
    """Check FRAME witness results."""
    results_file = CHRON_DATA / "frame_results.jsonl"
    if not results_file.exists():
        return []

    results = []
    with open(results_file) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                result = json.loads(line)
                if claim_id and result.get("claim_id") != claim_id:
                    continue
                results.append(result)
            except json.JSONDecodeError:
                continue

    return results


def record_witness_result(
    claim: str,
    verdict: str,
    evidence_quality: str,
    contradictions: list[str],
    confidence: float,
    claim_id: str | None = None,
    rows: list[dict] | None = None,
    query_id: str | None = None,
    ev_id: str | None = None,
    coverage_status: str = "complete",
) -> dict:
    """Record a FRAME witness result (called by CHRON after FRAME responds).

    `rows` preserves FRAME's per-claim dispositions. The roll-up alone is not
    enough: a CONFIRMED set can contain one CONTRADICTED row, and a reader must
    be able to see which claim carried the contradiction.
    """
    if coverage_status not in ("complete", "partial", "unknown"):
        raise ValueError(f"invalid coverage_status: {coverage_status}")
    computed_ev = ev_id or compute_ev_id(
        subject_digest=hashlib.sha256(claim.encode("utf-8")).hexdigest(),
        provider="frame",
        operation="witness_result",
        payload={
            "claim": claim,
            "verdict": verdict,
            "evidence_quality": evidence_quality,
            "contradictions": contradictions,
            "rows": rows or [],
        },
        query_id=query_id,
        coverage_status=coverage_status,
    )
    result = {
        "result_id": f"frame-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}",
        "ev_id": computed_ev,
        "query_id": query_id,
        "coverage_status": coverage_status,
        "claim_id": claim_id,
        "status": "COMPLETED",
        "timestamp": _now_iso(),
        "claim": claim,
        "verdict": verdict,
        "evidence_quality": evidence_quality,
        "contradictions": contradictions,
        "confidence": confidence,
        "rows": rows or [],
        "source": "frame",
    }

    results_file = CHRON_DATA / "frame_results.jsonl"
    results_file.parent.mkdir(parents=True, exist_ok=True)
    with open(results_file, "a") as f:
        f.write(json.dumps(result, default=str) + "\n")

    return result


# ───────────────────────── CHALLENGE ─────────────────────────


def challenge_episode(episode: dict) -> dict:
    """Submit a CHRON episode for FRAME challenge.

    FRAME checks:
      1. Do the observations match reality?
      2. Are the claims supported by evidence?
      3. Are there contradictions?
      4. Is the confidence calibrated?
    """
    claims = episode.get("claims", [])
    observations = episode.get("observations", [])

    evidence = []
    for obs in observations:
        evidence.append(
            f"OBS: {obs.get('content', '?')} (source: {obs.get('source', '?')})"
        )
    for claim in claims:
        evidence.append(
            f"CLAIM: {claim.get('statement', '?')} (state: {claim.get('truth_state', '?')})"
        )

    return request_witness(
        claim=f"Episode {episode.get('episode_id', '?')} — {episode.get('function', '?')}",
        evidence=evidence,
        source="chron_challenge",
    )


# ───────────────────────── CLI ─────────────────────────


def close_prediction_with_frame(
    prediction: dict,
    frame_observation: dict,
    *,
    log_path: Path | None = None,
) -> dict:
    """Close an operational/staging prediction once using an independent FRAME observation.

    - If already in resolved_ids(), returns ALREADY_CLOSED without writing a duplicate.
    - If FRAME witness_verdict is UNVERIFIED or missing, leaves open (AWAITING_EVIDENCE)
      with a clear reason.
    - Otherwise writes one canonical verification record with decision_reason.
    """
    from chron.chron_prediction import VERIFICATION_LOG, resolved_ids, verify_prediction

    pid = prediction.get("prediction_id")
    if not pid:
        return {"status": "INVALID", "reason": "prediction_id missing"}

    if pid in resolved_ids():
        return {
            "status": "ALREADY_CLOSED",
            "prediction_id": pid,
            "reason": "prediction already closed in verification ledger",
        }

    if not isinstance(frame_observation, dict):
        return {
            "status": "AWAITING_EVIDENCE",
            "prediction_id": pid,
            "reason": "missing_frame_observation",
        }

    wv = str(frame_observation.get("witness_verdict") or "").strip().upper()
    reason = str(frame_observation.get("reason") or "").strip() or "no reason supplied"
    if wv in ("", "UNVERIFIED"):
        return {
            "status": "AWAITING_EVIDENCE",
            "prediction_id": pid,
            "witness_verdict": wv or "UNVERIFIED",
            "reason": f"awaiting_frame_evidence: {reason}",
        }

    if wv in ("WITNESS_MATCH", "WITNESS_MATCH_UNCHANGED"):
        correct = True
        error_class = None
    elif wv in ("WITNESS_MISMATCH", "WITNESS_VIOLATION"):
        correct = False
        error_class = "EVIDENCE_CONTRADICTION"
    else:
        return {
            "status": "AWAITING_EVIDENCE",
            "prediction_id": pid,
            "witness_verdict": wv,
            "reason": f"unrecognized_frame_verdict: {wv}",
        }

    record = verify_prediction(
        prediction,
        observed_outcome=f"FRAME {wv}: {reason}",
        correct=correct,
        unverifiable=False,
        error_class=error_class,
    )
    record["evidence_source"] = "FRAME"
    record["decision_reason"] = reason
    record["frame_witness"] = {
        "action_id": frame_observation.get("action_id"),
        "witness_verdict": wv,
        "kernel_verdict": frame_observation.get("kernel_verdict"),
        "executor_receipt_id": frame_observation.get("executor_receipt_id"),
        "after_sha256": (frame_observation.get("after") or {}).get("sha256"),
    }

    target_log = log_path or VERIFICATION_LOG
    target_log.parent.mkdir(parents=True, exist_ok=True)
    with open(target_log, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, default=str) + "\n")

    return {
        "status": "CLOSED",
        "prediction_id": pid,
        "verdict": record["verdict"],
        "verification_id": record["verification_id"],
        "decision_reason": reason,
        "witness_verdict": wv,
    }


def main() -> int:
    import sys

    args = sys.argv[1:]

    if args and args[0] == "results":
        results = check_witness_results()
        print(f"FRAME witness results: {len(results)}")
        for r in results:
            print(
                f"  [{r.get('result_id', '?')}] {r.get('verdict', '?')} "
                f"confidence={r.get('confidence', '?')}"
            )
            if r.get("contradictions"):
                print(f"    contradictions: {r['contradictions']}")
    else:
        print("CHRON Frame — independent witness integration")
        print("  Use 'results' to check witness results")
        print(
            "  Use chron_mcp.call_tool('chron_episodes') to get episodes for challenge"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
