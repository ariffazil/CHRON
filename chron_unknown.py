"""CHRON ResidualUnknown — Durable Temporal Unknown Ledger (unk_<sha256>).

Unknowns are temporal state-transition objects, not static verdicts:
  open -> investigating -> blocked | contradicted -> resolved

Invariants (distilled from rea-agents 6.10.1):
  1. unknown_id = unk_<sha256> of (domain, collapsed question, scope_digest).
  2. Append-only hash-chained revisions with expected_revision optimistic lock.
  3. No ev_ ID may appear in both supporting and contradicting lists.
  4. Verified closure REQUIRES observed ev_ IDs — never prose alone.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from chron_query import canonical_json
except ImportError:
    from chron.chron_query import canonical_json

CHRON_DATA = Path(os.environ.get("CHRON_STORE_DIR", "/root/chron/data"))
UNKNOWNS_FILE = CHRON_DATA / "unknowns.jsonl"

VALID_STATUSES = frozenset({"open", "investigating", "blocked", "contradicted", "resolved"})
VALID_SEVERITIES = frozenset({"low", "medium", "high", "critical"})
VALID_RESOLUTION_KINDS = frozenset({"verified", "withdrawn", "out-of-scope"})


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _collapse_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip())


def compute_unknown_id(
    *,
    domain: str,
    question: str,
    scope_digest: str | None = None,
) -> str:
    """Compute deterministic unk_<sha256> identity from domain + question + scope."""
    q = _collapse_ws(question)
    if not q:
        raise ValueError("question must be non-empty")
    projection = {
        "domain": str(domain).strip(),
        "question": q,
        "scope_digest": scope_digest,
    }
    digest = hashlib.sha256(canonical_json(projection).encode("utf-8")).hexdigest()
    return f"unk_{digest}"


def _compute_revision_digest(record: dict[str, Any]) -> str:
    body = {k: v for k, v in record.items() if k != "revision_digest"}
    return hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()


def _validate_evidence_lists(
    supporting: list[str],
    contradicting: list[str],
) -> tuple[list[str], list[str]]:
    sup = list(dict.fromkeys(supporting))
    con = list(dict.fromkeys(contradicting))
    overlap = set(sup) & set(con)
    if overlap:
        raise ValueError(f"evidence_id_conflict: {sorted(overlap)}")
    return sup, con


def _load_heads(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    heads: dict[str, dict[str, Any]] = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            uid = row.get("unknown_id")
            if uid:
                heads[uid] = row
    return heads


def record_unknown(
    *,
    domain: str,
    question: str,
    scope_digest: str | None = None,
    severity: str = "medium",
    supporting_evidence_ids: list[str] | None = None,
    contradicting_evidence_ids: list[str] | None = None,
    required_queries: list[str] | None = None,
    required_evidence: list[str] | None = None,
    required_authority: str = "OBSERVATIONAL_ONLY",
    required_confidence: str = "OBSERVED",
    unknowns_path: Path | None = None,
) -> dict[str, Any]:
    """Open revision 1 of a ResidualUnknown, or return already-exists if present."""
    if severity not in VALID_SEVERITIES:
        raise ValueError(f"invalid_severity: {severity}")
    q = _collapse_ws(question)
    uid = compute_unknown_id(domain=domain, question=q, scope_digest=scope_digest)
    target = unknowns_path or UNKNOWNS_FILE
    heads = _load_heads(target)
    if uid in heads:
        return {"status": "already-exists", "unknown": heads[uid]}

    sup, con = _validate_evidence_lists(
        supporting_evidence_ids or [],
        contradicting_evidence_ids or [],
    )
    initial_status = "contradicted" if con else "open"
    record: dict[str, Any] = {
        "schema": "chron.unknown.v1",
        "unknown_id": uid,
        "revision": 1,
        "previous_revision_digest": None,
        "scope_digest": scope_digest,
        "domain": str(domain).strip(),
        "question": q,
        "status": initial_status,
        "severity": severity,
        "supporting_evidence_ids": sup,
        "contradicting_evidence_ids": con,
        "required_queries": list(dict.fromkeys(required_queries or [])),
        "required_evidence": list(dict.fromkeys(required_evidence or [])),
        "required_authority": required_authority,
        "required_confidence": required_confidence,
        "resolution": None,
        "updated_at": _now_iso(),
    }
    record["revision_digest"] = _compute_revision_digest(record)

    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, default=str) + "\n")
    return {"status": "created", "unknown": record}


def update_unknown(
    *,
    unknown_id: str,
    expected_revision: int,
    status: str | None = None,
    severity: str | None = None,
    supporting_evidence_ids: list[str] | None = None,
    contradicting_evidence_ids: list[str] | None = None,
    required_queries: list[str] | None = None,
    required_evidence: list[str] | None = None,
    resolution: dict[str, Any] | None = None,
    unknowns_path: Path | None = None,
) -> dict[str, Any]:
    """Append a new hash-chained revision with optimistic concurrency + ev_ closure gate."""
    target = unknowns_path or UNKNOWNS_FILE
    heads = _load_heads(target)
    if unknown_id not in heads:
        raise KeyError(f"unknown_not_found: {unknown_id}")
    prev = heads[unknown_id]
    if prev["revision"] != expected_revision:
        raise ValueError(
            f"revision_conflict: expected={expected_revision} actual={prev['revision']}"
        )

    new_status = status or prev["status"]
    if new_status not in VALID_STATUSES:
        raise ValueError(f"invalid_status: {new_status}")
    new_severity = severity or prev["severity"]
    if new_severity not in VALID_SEVERITIES:
        raise ValueError(f"invalid_severity: {new_severity}")

    sup, con = _validate_evidence_lists(
        supporting_evidence_ids if supporting_evidence_ids is not None else prev["supporting_evidence_ids"],
        contradicting_evidence_ids if contradicting_evidence_ids is not None else prev["contradicting_evidence_ids"],
    )
    if new_status == "contradicted" and not con:
        raise ValueError("contradicted_status_requires_contradicting_ev_ids")

    new_resolution = resolution if resolution is not None else prev["resolution"]
    if new_status == "resolved":
        if not isinstance(new_resolution, dict):
            raise ValueError("resolved_status_requires_resolution_object")
        kind = new_resolution.get("kind")
        if kind not in VALID_RESOLUTION_KINDS:
            raise ValueError(f"invalid_resolution_kind: {kind}")
        if kind == "verified":
            ev_ids = new_resolution.get("evidence_ids") or []
            if not ev_ids or not all(isinstance(e, str) and e.startswith("ev_") for e in ev_ids):
                raise ValueError("verified_resolution_requires_ev_ids")
    elif new_resolution is not None:
        raise ValueError("non_resolved_unknown_cannot_carry_resolution")

    record: dict[str, Any] = {
        "schema": "chron.unknown.v1",
        "unknown_id": unknown_id,
        "revision": prev["revision"] + 1,
        "previous_revision_digest": prev["revision_digest"],
        "scope_digest": prev["scope_digest"],
        "domain": prev["domain"],
        "question": prev["question"],
        "status": new_status,
        "severity": new_severity,
        "supporting_evidence_ids": sup,
        "contradicting_evidence_ids": con,
        "required_queries": (
            list(dict.fromkeys(required_queries))
            if required_queries is not None
            else prev.get("required_queries", [])
        ),
        "required_evidence": (
            list(dict.fromkeys(required_evidence))
            if required_evidence is not None
            else prev.get("required_evidence", [])
        ),
        "required_authority": prev["required_authority"],
        "required_confidence": prev["required_confidence"],
        "resolution": new_resolution,
        "updated_at": _now_iso(),
    }
    record["revision_digest"] = _compute_revision_digest(record)

    with open(target, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, default=str) + "\n")
    return {"status": "updated", "unknown": record}


def list_unknowns(
    *,
    status: str | None = None,
    domain: str | None = None,
    severity: str | None = None,
    unknowns_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Return current head revisions filtered by status/domain/severity."""
    heads = _load_heads(unknowns_path or UNKNOWNS_FILE)
    out = []
    for uid in sorted(heads):
        row = heads[uid]
        if status and row.get("status") != status:
            continue
        if domain and row.get("domain") != domain:
            continue
        if severity and row.get("severity") != severity:
            continue
        out.append(row)
    return out
