"""CHRON Query — Reality Coordinate Identity (query_<sha256>).

Answers: "Which reality slice produced this observation?"
Deterministic across hosts via canonical JSON (sorted keys, compact, excluding
volatile display paths/timestamps). Append-only JSONL store alongside episodes.

Dependency order: query_ (CHRON) -> ev_ (FRAME) -> unk_ (CHRON) -> verdict_ (arifOS).
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CHRON_DATA = Path(os.environ.get("CHRON_STORE_DIR", "/root/chron/data"))
QUERIES_FILE = CHRON_DATA / "queries.jsonl"
STORE_GENERATION = "gen-2026-09-21T13-05Z"

# Volatile display fields excluded from canonical identity hashes.
_VOLATILE_KEYS = frozenset(
    {
        "local_path",
        "display_name",
        "timestamp",
        "measured_at",
        "recorded_at",
        "retrieved_at",
        "known_at",
        "witnessed_at",
    }
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def canonical_json(obj: Any) -> str:
    """RFC 8785-style canonical JSON: sorted keys, no extra whitespace."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def strip_volatile(obj: Any) -> Any:
    """Recursively strip volatile display/timestamp fields for semantic hashing."""
    if isinstance(obj, dict):
        return {
            k: strip_volatile(v)
            for k, v in obj.items()
            if k not in _VOLATILE_KEYS
        }
    if isinstance(obj, list):
        return [strip_volatile(item) for item in obj]
    return obj


def compute_query_id(
    *,
    target_digest: str,
    operation: str,
    parameters: dict[str, Any] | None = None,
    authority_digest: str | None = None,
    policy_digest: str | None = None,
    tool_digest: str | None = None,
    provider: str = "chron",
    profile_digest: str = "v1",
) -> str:
    """Compute deterministic query_<sha256> reality coordinate.

    Canonical RFC 8785 projection over:
      target_digest, authority_digest, policy_digest, tool_digest, operation, parameters.
    If tool_digest is omitted, derives deterministically from provider:profile_digest.
    """
    resolved_tool = tool_digest if tool_digest is not None else f"{provider}:{profile_digest}"
    projection = {
        "target_digest": str(target_digest),
        "authority_digest": authority_digest,
        "policy_digest": policy_digest,
        "tool_digest": str(resolved_tool),
        "operation": str(operation),
        "parameters": strip_volatile(parameters or {}),
    }
    digest = hashlib.sha256(canonical_json(projection).encode("utf-8")).hexdigest()
    return f"query_{digest}"


def compute_ev_id(
    *,
    subject_digest: str | None,
    provider: str,
    operation: str,
    payload: Any,
    query_id: str | None = None,
    coverage_status: str = "complete",
) -> str:
    """Compute deterministic ev_<sha256> witness atom identity."""
    projection = {
        "subject_digest": subject_digest,
        "provider": str(provider),
        "operation": str(operation),
        "payload": strip_volatile(payload),
        "query_id": query_id,
        "coverage_status": coverage_status,
    }
    digest = hashlib.sha256(canonical_json(projection).encode("utf-8")).hexdigest()
    return f"ev_{digest}"


def record_query(
    *,
    target_digest: str,
    operation: str,
    parameters: dict[str, Any] | None = None,
    authority_digest: str | None = None,
    policy_digest: str | None = None,
    tool_digest: str | None = None,
    provider: str = "chron",
    profile_digest: str = "v1",
    queries_path: Path | None = None,
) -> dict[str, Any]:
    """Record a reality coordinate in CHRON's append-only queries.jsonl."""
    resolved_tool = tool_digest if tool_digest is not None else f"{provider}:{profile_digest}"
    qid = compute_query_id(
        target_digest=target_digest,
        authority_digest=authority_digest,
        policy_digest=policy_digest,
        tool_digest=resolved_tool,
        operation=operation,
        parameters=parameters,
        provider=provider,
        profile_digest=profile_digest,
    )
    record = {
        "schema": "chron.query.v1",
        "query_id": qid,
        "target_digest": str(target_digest),
        "authority_digest": authority_digest,
        "policy_digest": policy_digest,
        "tool_digest": str(resolved_tool),
        "provider": str(provider),
        "profile_digest": str(profile_digest),
        "operation": str(operation),
        "parameters": parameters or {},
        "recorded_at": _now_iso(),
        "store_generation": STORE_GENERATION,
    }
    target = queries_path or QUERIES_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, default=str) + "\n")
    return record


def replay_query(
    query_id: str,
    *,
    target_digest: str,
    operation: str,
    parameters: dict[str, Any] | None = None,
    authority_digest: str | None = None,
    policy_digest: str | None = None,
    tool_digest: str | None = None,
    provider: str = "chron",
    profile_digest: str = "v1",
) -> dict[str, Any]:
    """Verify whether a candidate execution replays the exact same reality slice."""
    candidate_id = compute_query_id(
        target_digest=target_digest,
        authority_digest=authority_digest,
        policy_digest=policy_digest,
        tool_digest=tool_digest,
        operation=operation,
        parameters=parameters,
        provider=provider,
        profile_digest=profile_digest,
    )
    return {
        "expected_query_id": query_id,
        "candidate_query_id": candidate_id,
        "replay_match": candidate_id == query_id,
    }


def lookup_query(
    query_id: str,
    *,
    queries_path: Path | None = None,
) -> dict[str, Any] | None:
    """Return latest recorded entry for query_id, or None."""
    target = queries_path or QUERIES_FILE
    if not target.exists():
        return None
    found: dict[str, Any] | None = None
    with open(target, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("query_id") == query_id:
                found = row
    return found


def list_queries(
    *,
    target_digest: str | None = None,
    operation: str | None = None,
    limit: int = 50,
    queries_path: Path | None = None,
) -> list[dict[str, Any]]:
    """List distinct reality coordinates (latest occurrence per query_id)."""
    target = queries_path or QUERIES_FILE
    if not target.exists():
        return []
    seen: dict[str, dict[str, Any]] = {}
    with open(target, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if target_digest and row.get("target_digest") != target_digest:
                continue
            if operation and row.get("operation") != operation:
                continue
            qid = row.get("query_id")
            if qid:
                seen[qid] = row
    return list(seen.values())[-limit:]
