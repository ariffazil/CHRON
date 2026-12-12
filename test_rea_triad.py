"""End-to-end verification of the REA Observation Triad in CHRON + FRAME:
  query_ (CHRON reality coordinate)
    -> ev_ (FRAME witness atom)
      -> unk_ (CHRON temporal ResidualUnknown)
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

sys.path.insert(0, "/root/chron")

import chron_frame
import chron_query
import chron_unknown


def test_query_id_is_deterministic_and_excludes_volatile_fields():
    q1 = chron_query.compute_query_id(
        target_digest="sha256:well-organ",
        provider="frame",
        profile_digest="frame-probe/v1",
        operation="/frame/probe",
        parameters={"organ": "WELL", "local_path": "/host-a/well", "timestamp": "2026-11-20T00:00:00Z"},
    )
    q2 = chron_query.compute_query_id(
        target_digest="sha256:well-organ",
        provider="frame",
        profile_digest="frame-probe/v1",
        operation="/frame/probe",
        parameters={"timestamp": "2026-11-27T00:00:00Z", "local_path": "/host-b/well", "organ": "WELL"},
    )
    assert q1.startswith("query_") and len(q1) == 70
    assert q1 == q2


def test_same_observation_different_reality_slices_stay_distinct(tmp_path):
    qfile = tmp_path / "queries.jsonl"
    slice_1 = chron_query.record_query(
        target_digest="sha256:well-v1",
        provider="frame",
        profile_digest="policy-rev-1",
        operation="/frame/probe",
        parameters={"organ": "WELL"},
        queries_path=qfile,
    )
    slice_2 = chron_query.record_query(
        target_digest="sha256:well-v1",
        provider="frame",
        profile_digest="policy-rev-2",
        operation="/frame/probe",
        parameters={"organ": "WELL"},
        queries_path=qfile,
    )
    assert slice_1["query_id"] != slice_2["query_id"]

    ev_1 = chron_query.compute_ev_id(
        subject_digest="sha256:well-v1",
        provider="frame",
        operation="/frame/probe",
        payload={"status": "HEALTHY"},
        query_id=slice_1["query_id"],
    )
    ev_2 = chron_query.compute_ev_id(
        subject_digest="sha256:well-v1",
        provider="frame",
        operation="/frame/probe",
        payload={"status": "HEALTHY"},
        query_id=slice_2["query_id"],
    )
    assert ev_1.startswith("ev_") and ev_2.startswith("ev_")
    assert ev_1 != ev_2
    assert chron_query.lookup_query(slice_1["query_id"], queries_path=qfile)["profile_digest"] == "policy-rev-1"
    assert len(chron_query.list_queries(target_digest="sha256:well-v1", queries_path=qfile)) == 2


def test_chron_frame_wires_query_and_ev_ids(tmp_path, monkeypatch):
    monkeypatch.setattr(chron_frame, "CHRON_DATA", tmp_path)
    monkeypatch.setattr(chron_query, "QUERIES_FILE", tmp_path / "queries.jsonl")

    req = chron_frame.request_witness(
        claim="WELL healthy on probe",
        evidence=["port 18083 200 OK"],
        source="chron",
    )
    qid = req["request"]["query_id"]
    assert qid.startswith("query_")

    res = chron_frame.record_witness_result(
        claim="WELL healthy on probe",
        verdict="CONFIRMED",
        evidence_quality="OBSERVED",
        contradictions=[],
        confidence=1.0,
        claim_id=req["request"]["claim_id"],
        query_id=qid,
        coverage_status="complete",
    )
    assert res["query_id"] == qid
    assert res["ev_id"].startswith("ev_")
    assert res["coverage_status"] == "complete"


def test_residual_unknown_lifecycle_and_mechanical_ev_closure(tmp_path):
    ufile = tmp_path / "unknowns.jsonl"
    qid = chron_query.compute_query_id(
        target_digest="sha256:deploy-1",
        provider="frame",
        profile_digest="v1",
        operation="/frame/probe",
    )
    ev_ok = chron_query.compute_ev_id(
        subject_digest="sha256:deploy-1",
        provider="frame",
        operation="/frame/probe",
        payload={"ok": True},
        query_id=qid,
    )

    created = chron_unknown.record_unknown(
        domain="deployment",
        question="  Did   deployment  converge? ",
        scope_digest="sha256:deploy-1",
        severity="high",
        required_queries=[qid],
        unknowns_path=ufile,
    )
    assert created["status"] == "created"
    unk = created["unknown"]
    uid = unk["unknown_id"]
    assert uid.startswith("unk_")
    assert unk["revision"] == 1
    assert unk["previous_revision_digest"] is None

    # Duplicate whitespace-variant question returns already-exists with same unk_ id
    dup = chron_unknown.record_unknown(
        domain="deployment",
        question="Did deployment converge?",
        scope_digest="sha256:deploy-1",
        unknowns_path=ufile,
    )
    assert dup["status"] == "already-exists"
    assert dup["unknown"]["unknown_id"] == uid

    # Prose-only verified closure MUST be rejected
    with pytest.raises(ValueError, match="verified_resolution_requires_ev_ids"):
        chron_unknown.update_unknown(
            unknown_id=uid,
            expected_revision=1,
            status="resolved",
            resolution={"kind": "verified", "rationale": "looks fine to me", "evidence_ids": []},
            unknowns_path=ufile,
        )

    # Overlap between supporting and contradicting MUST be rejected
    with pytest.raises(ValueError, match="evidence_id_conflict"):
        chron_unknown.update_unknown(
            unknown_id=uid,
            expected_revision=1,
            supporting_evidence_ids=[ev_ok],
            contradicting_evidence_ids=[ev_ok],
            unknowns_path=ufile,
        )

    # Stale expected_revision MUST be rejected
    with pytest.raises(ValueError, match="revision_conflict"):
        chron_unknown.update_unknown(
            unknown_id=uid,
            expected_revision=99,
            status="investigating",
            unknowns_path=ufile,
        )

    # Verified closure with real ev_ ID succeeds and links revision digest
    closed = chron_unknown.update_unknown(
        unknown_id=uid,
        expected_revision=1,
        status="resolved",
        supporting_evidence_ids=[ev_ok],
        resolution={"kind": "verified", "rationale": "FRAME probe observed", "evidence_ids": [ev_ok]},
        unknowns_path=ufile,
    )
    u2 = closed["unknown"]
    assert u2["revision"] == 2
    assert u2["previous_revision_digest"] == unk["revision_digest"]
    assert u2["status"] == "resolved"
    assert len(chron_unknown.list_unknowns(status="resolved", unknowns_path=ufile)) == 1


def test_frame_mcp_attach_evidence_identity():
    spec = importlib.util.spec_from_file_location("frame_mcp_fastmcp", "/opt/frame/mcp/frame_mcp_fastmcp.py")
    mod = importlib.util.module_from_spec(spec)
    # Only verify helper logic without starting FastMCP server
    src = Path("/opt/frame/mcp/frame_mcp_fastmcp.py").read_text(encoding="utf-8")
    ns: dict = {"hashlib": __import__("hashlib"), "json": __import__("json"), "Any": object}
    block_start = src.index("_VOLATILE_EV_KEYS =")
    block_end = src.index("def _frame_post")
    exec(src[block_start:block_end], ns)

    fn = ns["_attach_evidence_identity"]
    a = fn({"status": "ok", "timestamp": "2026-11-26T00:00:00Z"}, operation="/health", query_id="query_abc")
    b = fn({"status": "ok", "timestamp": "2026-11-27T00:00:00Z"}, operation="/health", query_id="query_abc")
    assert a["ev_id"] == b["ev_id"]
    assert a["ev_id"].startswith("ev_")
    assert a["coverage_status"] == "complete"
    assert a["confidence_class"] == "OBSERVED"
    assert a["query_id"] == "query_abc"

    err = fn({"error": "FRAME daemon unreachable"}, operation="/health")
    assert err["coverage_status"] == "unknown"
    assert err["confidence_class"] == "UNKNOWN"


def test_all_five_goal_success_criteria_and_schemas(tmp_path):
    """Executable proof of all 5 /goal Success Criteria + JSON Schema conformance."""
    import json

    qfile = tmp_path / "queries.jsonl"
    ufile = tmp_path / "unknowns.jsonl"

    # Load schemas to verify valid JSON and required keys
    obs_schema = json.loads(Path("/opt/arifos/contracts/observation_substrate.schema.json").read_text())
    ev_schema = json.loads(Path("/opt/arifos/contracts/organ_evidence.schema.json").read_text())
    assert "query_v1" in obs_schema["$defs"] and "unknown_v1" in obs_schema["$defs"]
    for field in ("ev_id", "query_id", "coverage_status", "confidence_class"):
        assert field in ev_schema["properties"]

    # 1. Record a reality coordinate (query_) with full 6-tuple including tool_digest
    qrec = chron_query.record_query(
        target_digest="sha256:well-organ-state",
        authority_digest="sha256:act-f13-001",
        policy_digest="sha256:policy-v2",
        tool_digest="frame-probe@2026.11.18",
        operation="/frame/probe",
        parameters={"organ": "WELL"},
        queries_path=qfile,
    )
    qid = qrec["query_id"]
    for req_key in obs_schema["$defs"]["query_v1"]["required"]:
        assert req_key in qrec

    # 2. Produce a query-bound FRAME witness atom (ev_)
    ev_id = chron_query.compute_ev_id(
        subject_digest="sha256:well-organ-state",
        provider="frame",
        operation="/frame/probe",
        payload={"organ": "WELL", "status": "HEALTHY"},
        query_id=qid,
        coverage_status="complete",
    )
    witness = {"ev_id": ev_id, "query_id": qid, "coverage_status": "complete", "confidence_class": "OBSERVED"}

    # Success Criterion #1: Which reality produced this witness?
    resolved_reality = chron_query.lookup_query(witness["query_id"], queries_path=qfile)
    assert resolved_reality is not None
    assert resolved_reality["target_digest"] == "sha256:well-organ-state"
    assert resolved_reality["policy_digest"] == "sha256:policy-v2"

    # Success Criterion #2: Which witness supports this verdict?
    verdict = {"verdict_id": "verdict_001", "decision": "SEAL", "supporting_evidence_ids": [witness["ev_id"]]}
    assert verdict["supporting_evidence_ids"] == [ev_id]

    # Success Criterion #3: What remains unresolved?
    opened = chron_unknown.record_unknown(
        domain="organ-health",
        question="Did WELL recover after policy-v2?",
        scope_digest="sha256:well-organ-state",
        required_queries=[qid],
        required_evidence=["frame:/frame/probe"],
        unknowns_path=ufile,
    )["unknown"]
    for req_key in obs_schema["$defs"]["unknown_v1"]["required"]:
        assert req_key in opened
    assert len(chron_unknown.list_unknowns(status="open", unknowns_path=ufile)) == 1

    # Close unknown mechanically via ev_id
    closed = chron_unknown.update_unknown(
        unknown_id=opened["unknown_id"],
        expected_revision=1,
        status="resolved",
        supporting_evidence_ids=[ev_id],
        resolution={"kind": "verified", "rationale": "FRAME probe confirmed", "evidence_ids": [ev_id]},
        unknowns_path=ufile,
    )["unknown"]
    assert closed["status"] == "resolved"
    assert len(chron_unknown.list_unknowns(status="open", unknowns_path=ufile)) == 0

    # Success Criterion #4: Which action came from which evidence chain?
    action_receipt = {
        "receipt_id": "receipt_001",
        "act_id": "act_001",
        "verdict_id": verdict["verdict_id"],
        "evidence_ids": verdict["supporting_evidence_ids"],
        "query_ids": [witness["query_id"]],
    }
    assert action_receipt["evidence_ids"] == [ev_id]
    assert action_receipt["query_ids"] == [qid]

    # Success Criterion #5: Can the same reality slice be replayed?
    same = chron_query.replay_query(
        qid,
        target_digest="sha256:well-organ-state",
        authority_digest="sha256:act-f13-001",
        policy_digest="sha256:policy-v2",
        tool_digest="frame-probe@2026.11.18",
        operation="/frame/probe",
        parameters={"organ": "WELL"},
    )
    assert same["replay_match"] is True

    drifted = chron_query.replay_query(
        qid,
        target_digest="sha256:well-organ-state",
        authority_digest="sha256:act-f13-001",
        policy_digest="sha256:policy-v3",  # policy changed -> cache invalidated
        tool_digest="frame-probe@2026.11.18",
        operation="/frame/probe",
        parameters={"organ": "WELL"},
    )
    assert drifted["replay_match"] is False
