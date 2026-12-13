"""Tests for rotation-safe streaming and Rust FlowReceipt filtering in chron_ariflow_bridge."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from chron import chron_ariflow_bridge as cab


class _FakeStore:
    def __init__(self) -> None:
        self.items: list[dict] = []

    def append(self, episode: dict) -> None:
        self.items.append(episode)

    def count(self) -> int:
        return len(self.items)


def _write_lines(path: Path, records: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(r) + "\n" for r in records),
        encoding="utf-8",
    )


def test_rust_flow_receipt_high_signal_emits_episode() -> None:
    cases = [
        (
            {
                "receipt_id": "r-hold-1",
                "created_at": "2026-12-13T14:00:00Z",
                "actor_id": "333-agi",
                "step_type": "Execute",
                "risk_class": "T1Mutate",
                "floor_verdict": "Hold",
                "routed_organ": "A-FORGE",
            },
            "arifflow:FLOOR_HOLD",
            "HIGH",
        ),
        (
            {
                "receipt_id": "r-void-1",
                "created_at": "2026-12-13T14:01:00Z",
                "actor_id": "a-forge",
                "step_type": "Execute",
                "risk_class": "T1Mutate",
                "floor_verdict": "Void",
            },
            "arifflow:FLOOR_VOID",
            "HIGH",
        ),
        (
            {
                "receipt_id": "r-seal-1",
                "created_at": "2026-12-13T14:02:00Z",
                "actor_id": "hermes-asi",
                "step_type": "Seal",
                "risk_class": "T0Observe",
                "floor_verdict": "Pass",
            },
            "arifflow:SEAL_COMPLETE",
            "HIGH",
        ),
        (
            {
                "receipt_id": "r-deploy-1",
                "created_at": "2026-12-13T14:03:00Z",
                "actor_id": "fi-008",
                "step_type": "Execute",
                "risk_class": "T2Deploy",
                "floor_verdict": "Pass",
            },
            "arifflow:DEPLOY_COMPLETE",
            "HIGH",
        ),
        (
            {
                "receipt_id": "r-scar-1",
                "created_at": "2026-12-13T14:04:00Z",
                "actor_id": "333-agi",
                "step_type": "Verify",
                "risk_class": "T0Observe",
                "floor_verdict": "Pass",
                "payload": {"scar_binding": {"policy_slug": "deployment-theater"}},
            },
            "arifflow:SCAR_BINDING",
            "HIGH",
        ),
        (
            {
                "receipt_id": "r-fail-1",
                "created_at": "2026-12-13T14:05:00Z",
                "actor_id": "agy",
                "step_type": "Verify",
                "risk_class": "T1Mutate",
                "floor_verdict": "Pass",
                "payload": {"consequence": "FAILED"},
            },
            "arifflow:CONSEQUENCE_FAILED",
            "MEDIUM",
        ),
    ]
    for rec, expected_src, expected_conseq in cases:
        ep = cab.receipt_to_episode(rec)
        assert ep is not None, f"expected episode for {rec}"
        assert ep["principal"] == "federation"
        assert ep["valid_time"] == rec["created_at"]
        assert ep["observations"][0]["source"] == expected_src
        assert ep["selected_signals"][0]["consequence"] == expected_conseq


def test_rust_flow_receipt_routine_noise_skipped() -> None:
    noise = {
        "receipt_id": "r-noise-1",
        "created_at": "2026-12-13T14:00:00Z",
        "actor_id": "333-agi",
        "step_type": "Execute",
        "risk_class": "T0Observe",
        "floor_verdict": "Pass",
        "payload": {"consequence": "VERIFIED_EXIT"},
    }
    assert cab.receipt_to_episode(noise) is None


def test_legacy_offset_migration_initializes_at_eof(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    receipts = tmp_path / "receipts.jsonl"
    offset = tmp_path / "arifflow_offset.txt"
    store = _FakeStore()

    _write_lines(
        receipts,
        [
            {"receipt_id": "old-1", "step_type": "Execute", "floor_verdict": "Hold", "created_at": "2026-12-13T10:00:00Z"},
            {"receipt_id": "old-2", "step_type": "Seal", "floor_verdict": "Pass", "created_at": "2026-12-13T10:01:00Z"},
        ],
    )
    offset.write_text("2", encoding="utf-8")

    monkeypatch.setattr(cab, "RECEIPTS_FILE", receipts)
    monkeypatch.setattr(cab, "OFFSET_FILE", offset)
    monkeypatch.setattr(cab, "get_store", lambda: store)

    res1 = cab.run_bridge()
    assert res1["status"] == "OK"
    assert res1["migration_initialized_at_eof"] is True
    assert res1["episodes_created"] == 0
    assert store.count() == 0

    saved = json.loads(offset.read_text(encoding="utf-8"))
    assert saved["path"] == str(receipts)
    assert saved["byte_offset"] == receipts.stat().st_size

    with receipts.open("a", encoding="utf-8") as f:
        f.write(
            json.dumps(
                {
                    "receipt_id": "new-hold-1",
                    "step_type": "Execute",
                    "floor_verdict": "Hold",
                    "actor_id": "agy",
                    "created_at": "2026-12-13T14:10:00Z",
                }
            )
            + "\n"
        )

    res2 = cab.run_bridge()
    assert res2["status"] == "OK"
    assert res2["new_receipts"] == 1
    assert res2["episodes_created"] == 1
    assert res2["rotated"] is False
    assert store.count() == 1


def test_rotation_and_truncation_reset_to_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    receipts = tmp_path / "receipts.jsonl"
    offset = tmp_path / "arifflow_offset.txt"
    store = _FakeStore()

    _write_lines(
        receipts,
        [
            {"receipt_id": "a1", "step_type": "Execute", "floor_verdict": "Pass", "risk_class": "T0Observe", "created_at": "2026-12-13T14:00:00Z"},
            {"receipt_id": "a2", "step_type": "Execute", "floor_verdict": "Pass", "risk_class": "T0Observe", "created_at": "2026-12-13T14:01:00Z"},
        ],
    )
    monkeypatch.setattr(cab, "RECEIPTS_FILE", receipts)
    monkeypatch.setattr(cab, "OFFSET_FILE", offset)
    monkeypatch.setattr(cab, "get_store", lambda: store)

    res1 = cab.run_bridge()
    assert res1["status"] == "OK"
    assert res1["new_receipts"] == 2
    assert res1["episodes_created"] == 0

    # Simulate logrotate (new file -> new inode, smaller size)
    rotated_tmp = tmp_path / "receipts.jsonl.new"
    _write_lines(
        rotated_tmp,
        [
            {"receipt_id": "rot-1", "step_type": "Execute", "floor_verdict": "Hold", "actor_id": "333-agi", "created_at": "2026-12-13T14:20:00Z"},
        ],
    )
    rotated_tmp.replace(receipts)

    res_rot = cab.run_bridge()
    assert res_rot["status"] == "OK"
    assert res_rot["rotated"] is True
    assert res_rot["new_receipts"] == 1
    assert res_rot["episodes_created"] == 1
    assert store.count() == 1

    # Simulate same-inode truncation smaller than previous byte_offset
    _write_lines(
        receipts,
        [
            {"receipt_id": "trunc-1", "step_type": "Seal", "floor_verdict": "Pass", "actor_id": "hermes-asi", "created_at": "2026-12-13T14:25:00Z"},
        ],
    )
    # Pad first run offset higher by appending then truncating cleanly:
    with receipts.open("w", encoding="utf-8") as f:
        f.write(json.dumps({"receipt_id": "t-short", "step_type": "Execute", "floor_verdict": "Void", "created_at": "2026-12-13T14:26:00Z"}) + "\n")
    # Ensure size < previous byte_offset (which had longer line)
    res_trunc = cab.run_bridge()
    assert res_trunc["status"] == "OK"
    assert res_trunc["rotated"] is True
    assert res_trunc["episodes_created"] == 1
    assert store.count() == 2
