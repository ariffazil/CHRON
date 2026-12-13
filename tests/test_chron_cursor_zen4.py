"""Negative and positive falsification tests for ZEN-4 fail-closed CHRON cursor."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
import chron_store as store  # noqa: E402


def _reset_memory_cursor() -> None:
    store._scan_cursor = {"inode": None, "offset": 0, "count": 0, "functions": {}}


def _oracle_count(path: Path) -> int:
    return sum(1 for ln in path.read_text().splitlines() if ln.strip())


def test_cold_persist_append_and_fail_closed_invalidation() -> None:
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        ep_path = td_path / "episodes.jsonl"
        initial = [
            {"episode_id": "ep-1", "function": "observe", "valid_time": "2026-12-14T00:00:00Z"},
            {"episode_id": "ep-2", "function": "predict", "valid_time": "2026-12-14T00:01:00Z"},
            {"episode_id": "ep-3", "function": "verify", "valid_time": "2026-12-14T00:02:00Z"},
        ]
        ep_path.write_text("".join(json.dumps(r) + "\n" for r in initial))

        old_ep = store.EPISODES_FILE
        old_idx = store.INDEX_FILE
        old_store = store._store
        try:
            store.EPISODES_FILE = ep_path
            store.INDEX_FILE = td_path / "index.json"
            store._store = None
            _reset_memory_cursor()

            c1 = store._count_jsonl_lines()
            f1 = store._functions_from_jsonl()
            assert c1 == _oracle_count(ep_path) == 3
            assert f1 == {"observe": 1, "predict": 1, "verify": 1}
            cursor_file = store._cursor_file_for(ep_path)
            assert cursor_file.exists(), "cursor file must persist"

            _reset_memory_cursor()
            st_before = ep_path.stat()
            loaded = store._load_persisted_cursor(ep_path, st_before)
            assert loaded is not None and loaded["count"] == 3
            assert store._count_jsonl_lines() == 3

            with open(ep_path, "a") as f:
                f.write(json.dumps({"episode_id": "ep-4", "function": "learn", "valid_time": "2026-12-14T00:03:00Z"}) + "\n")
                f.write(json.dumps({"episode_id": "ep-5", "function": "observe", "valid_time": "2026-12-14T00:04:00Z"}) + "\n")
            _reset_memory_cursor()
            assert store._count_jsonl_lines() == _oracle_count(ep_path) == 5
            assert store._functions_from_jsonl() == {"observe": 2, "predict": 1, "verify": 1, "learn": 1}

            raw = bytearray(ep_path.read_bytes())
            idx = raw.rfind(b'"observe"')
            assert idx != -1
            raw[idx:idx + 9] = b'"invalid"'
            assert len(raw) == ep_path.stat().st_size
            ep_path.write_bytes(bytes(raw))
            _reset_memory_cursor()
            assert store._load_persisted_cursor(ep_path, ep_path.stat()) is None
            assert store._functions_from_jsonl() == {"observe": 1, "predict": 1, "verify": 1, "learn": 1, "invalid": 1}

            raw2 = bytearray(ep_path.read_bytes())
            idx2 = raw2.rfind(b'"invalid"')
            assert idx2 != -1
            raw2[idx2:idx2 + 9] = b'"observe"'
            st_cur = ep_path.stat()
            ep_path.write_bytes(bytes(raw2))
            os.utime(ep_path, ns=(st_cur.st_atime_ns, st_cur.st_mtime_ns))
            _reset_memory_cursor()
            assert store._load_persisted_cursor(ep_path, ep_path.stat()) is None
            assert store._functions_from_jsonl() == {"observe": 2, "predict": 1, "verify": 1, "learn": 1}

            ep_path.write_text(json.dumps(initial[0]) + "\n")
            _reset_memory_cursor()
            assert store._load_persisted_cursor(ep_path, ep_path.stat()) is None
            assert store._count_jsonl_lines() == 1
            assert store._functions_from_jsonl() == {"observe": 1}

            cursor_file.write_text("{corrupt-json")
            _reset_memory_cursor()
            assert store._load_persisted_cursor(ep_path, ep_path.stat()) is None
            assert store._count_jsonl_lines() == 1

            cs = store.ChronStore(td_path)
            assert cs._index_loaded is False
            cs.append({"episode_id": "ep-z", "function": "learn", "valid_time": "2026-12-14T00:05:00Z"})
            rows = cs.query(function="learn", limit=5)
            assert len(rows) == 1 and rows[0]["episode_id"] == "ep-z"
            assert cs._index_loaded is True
        finally:
            store.EPISODES_FILE = old_ep
            store.INDEX_FILE = old_idx
            store._store = old_store
            _reset_memory_cursor()
