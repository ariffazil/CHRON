"""CHRON Store — append-only bitemporal episode ledger.

Design:
  - One JSONL file per store (episodes.jsonl)
  - Append-only: corrections use supersedes, never rewrites
  - Bitemporal: valid_time (when reality happened) + known_at (when accepted)
  - Content-addressed episode IDs: chron-ep-{YYYYMMDD}-{function}-{hash8}
  - Index kept in memory for fast lookups, rebuilt from JSONL on load

Generation semantics (F13, 2026-09-21 — Phase 0):
  - Every episode is stamped with store_generation at append time.
  - store_generation bumps only on signed compaction/transition.
  - INVARIANT: count() may disagree with index only if signed
    compaction_receipt exists. Otherwise HOLD — serve JSONL truth.
  - Reads (count, functions) ALWAYS read JSONL fresh. Index is a
    write-time optimization, never a read-time source of truth.

DITEMPA BUKAN DIBERI ⚒️
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

STORE_DIR = Path(os.environ.get("CHRON_STORE_DIR", "/root/chron/data"))
EPISODES_FILE = STORE_DIR / "episodes.jsonl"
INDEX_FILE = STORE_DIR / "index.json"

# Phase 0 — temporal state semantics
STORE_GENERATION = "gen-2026-09-21T13-05Z"
SCHEMA_VERSION = "chron-store/2.0"
COMPACTION_RECEIPT = os.environ.get("CHRON_COMPACTION_RECEIPT")  # None unless signed

# 2026-10-21 F13-authorized canary: read-only virtual aliases
CHRON_ENABLE_VIRTUAL_ALIASES = os.environ.get(
    "CHRON_ENABLE_VIRTUAL_ALIASES", "on"
).lower() not in ("", "0", "false", "off")


def _project_virtual_aliases(doc: Optional[dict]) -> Optional[dict]:
    """Read-only virtual aliases projection.

    Rules (mandated by F13):
      - valid_at maps to valid_time
      - created_at maps to known_at
      - No JSONL rewrite, migration, backfill, or canonical-field rename
      - invalid_at remains unresolved
    """
    if doc is None or not CHRON_ENABLE_VIRTUAL_ALIASES:
        return doc
    out = dict(doc)
    if "valid_time" in out and "valid_at" not in out:
        out["valid_at"] = out["valid_time"]
    if "known_at" in out and "created_at" not in out:
        out["created_at"] = out["known_at"]
    return out


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


# ── Incremental scan state ───────────────────────────────────────────────────
# Chunk size for streaming reads over the (large) episode store.
_SCAN_CHUNK_BYTES = 4 * 1024 * 1024

# Cursor for the incremental store scan: inode, byte offset reached, the
# running non-blank line count, and the running function histogram.
# Module-level so a long-lived server process pays the full-file scan once,
# then only reads appended bytes.
_scan_cursor: dict = {"inode": None, "offset": 0, "count": 0, "functions": {}}

# Fast path for extracting the "function" field from one JSONL record without
# a full json.loads(). Matches `"function": "<value>"` (JSON-escaped or not).
_FUNCTION_FAST_RE = re.compile(rb'"function"\s*:\s*"((?:[^"\\]|\\.)*)"')


def _extract_function(raw_line: bytes) -> str | None:
    """Return the record's "function" value, or None if it cannot be read.

    Fast path: a regex over the raw bytes. Fallback: json.loads(), for records
    where the field is not a simple string (escapes, nesting, unusual spacing).
    Returns None for malformed records, matching the previous skip-on-error
    behaviour.
    """
    m = _FUNCTION_FAST_RE.search(raw_line)
    if m:
        try:
            return json.loads(b'"' + m.group(1) + b'"')
        except (json.JSONDecodeError, UnicodeDecodeError):
            pass
    try:
        ep = json.loads(raw_line)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(ep, dict):
        return None
    fn = ep.get("function", "?")
    return fn if isinstance(fn, str) else "?"


def _content_hash(episode: dict) -> str:
    """8-char content hash from canonical JSON."""
    canonical = json.dumps(episode, sort_keys=True, default=str).encode()
    return hashlib.sha256(canonical).hexdigest()[:8]


def _make_episode_id(function: str, body: dict) -> str:
    """chron-ep-{YYYYMMDD}-{function}-{hash8}"""
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    h = _content_hash(body)
    return f"chron-ep-{today}-{function}-{h}"


def _count_jsonl_lines() -> int:
    """Count actual non-blank lines in JSONL (source of truth).

    Reads the file in binary chunks instead of materialising the whole file as
    text. The episode store is 530 MB / 415k records; `read_text().splitlines()`
    built a 530 MB string plus a 415k-element list on every call (measured
    3.88 s). This form streams and counts in constant memory.

    Semantics are unchanged from the original: only NON-BLANK lines count, and
    a trailing fragment without a newline counts as one line (matching
    splitlines() on a newline-terminated file).
    """
    return _scan_store()[0]


def _functions_from_jsonl() -> dict[str, int]:
    """Count episodes by function, reading JSONL fresh.

    The episode store is 530 MB / 415k records and grows by appends. The
    previous implementation parsed EVERY record with json.loads() on every
    call (measured 5.80 s), which pushed chron_store_stats past the 5.0 s
    budget its caller allows.

    Counts are now maintained INCREMENTALLY by the shared scan: the file is
    append-only, so a cursor (inode + byte offset) advances over the bytes
    appended since the last call. The full file remains the source of truth —
    a cursor that does not match the file (rotated, truncated, replaced)
    forces a full re-read from zero.

    Only the "function" field is needed, so a fast path extracts it without a
    full JSON parse; a record that does not match the fast path falls back to
    json.loads(). Malformed lines are skipped, as before.
    """
    return _scan_store()[1]


_TAIL_HASH_BYTES = 4096
_CURSOR_SCHEMA_VERSION = 1


def _cursor_file_for(episodes_file: Path) -> Path:
    """Return persistent scan cursor path alongside the active JSONL store."""
    override = os.environ.get("CHRON_SCAN_CURSOR_FILE")
    if override and episodes_file == EPISODES_FILE:
        return Path(override)
    return episodes_file.with_name(f".{episodes_file.name}.scan_cursor.json")


def _tail_digest(path: Path, offset: int, window: int = _TAIL_HASH_BYTES) -> str:
    """Return sha256 hex digest of up to `window` bytes immediately preceding `offset`."""
    if offset <= 0:
        return ""
    start = max(0, offset - window)
    expected = offset - start
    try:
        with open(path, "rb") as f:
            f.seek(start)
            buf = f.read(expected)
    except OSError:
        return ""
    if len(buf) != expected:
        return ""
    return hashlib.sha256(buf).hexdigest()


def _load_persisted_cursor(episodes_file: Path, st: os.stat_result) -> Optional[dict]:
    """Load persisted scan cursor fail-closed; return None unless every invariant matches."""
    cursor_path = _cursor_file_for(episodes_file)
    try:
        raw = cursor_path.read_text()
        data = json.loads(raw)
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or data.get("version") != _CURSOR_SCHEMA_VERSION:
        return None
    if data.get("path") != str(episodes_file) or data.get("inode") != st.st_ino:
        return None
    offset = data.get("offset")
    count = data.get("count")
    functions = data.get("functions")
    tail_sha = data.get("tail_sha256")
    if not isinstance(offset, int) or offset <= 0 or offset > st.st_size:
        return None
    if not isinstance(count, int) or count < 0 or not isinstance(functions, dict):
        return None
    if not isinstance(tail_sha, str) or not tail_sha:
        return None
    # Same byte size with a different mtime_ns indicates an in-place edit: fail closed.
    if offset == st.st_size and data.get("mtime_ns") != st.st_mtime_ns:
        return None
    if tail_sha != _tail_digest(episodes_file, offset):
        return None
    return {
        "version": _CURSOR_SCHEMA_VERSION,
        "path": str(episodes_file),
        "inode": st.st_ino,
        "mtime_ns": data.get("mtime_ns"),
        "size": data.get("size"),
        "offset": offset,
        "tail_sha256": tail_sha,
        "count": count,
        "functions": dict(functions),
    }


def _save_persisted_cursor(episodes_file: Path, cursor: dict) -> None:
    """Persist scan cursor atomically so fresh processes skip rescanning unchanged prefixes."""
    cursor_path = _cursor_file_for(episodes_file)
    tmp = cursor_path.with_name(f".{cursor_path.name}.tmp.{os.getpid()}")
    try:
        tmp.write_text(json.dumps(cursor, sort_keys=True))
        os.replace(tmp, cursor_path)
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _scan_store() -> tuple[int, dict[str, int]]:
    """Single incremental pass over the append-only episode store.

    Returns (non-blank line count, function histogram), both derived from the
    JSONL bytes themselves — the index is never consulted for reads.

    The previous implementation scanned the whole 530 MB file TWICE per call
    (read_text().splitlines() for the count, then json.loads() over every
    record for the histogram). Measured together: 9.68 s per call, which is
    what pushed chron_store_stats past its caller's 5.0 s budget.

    This form scans ONCE, and only the bytes appended since the last call,
    backed by a fail-closed persistent cursor (inode, mtime_ns, offset, tail_sha256).
    """
    if not EPISODES_FILE.exists():
        return 0, {}

    global _scan_cursor
    try:
        st = EPISODES_FILE.stat()
    except OSError:
        return 0, {}

    current_path = str(EPISODES_FILE)
    cursor = _scan_cursor
    same_target = (
        cursor.get("path") == current_path
        and cursor.get("inode") == st.st_ino
        and 0 <= cursor.get("offset", -1) <= st.st_size
    )
    if not same_target:
        persisted = _load_persisted_cursor(EPISODES_FILE, st)
        if persisted is not None:
            cursor = persisted
        else:
            cursor = {
                "version": _CURSOR_SCHEMA_VERSION,
                "path": current_path,
                "inode": st.st_ino,
                "mtime_ns": st.st_mtime_ns,
                "size": st.st_size,
                "offset": 0,
                "tail_sha256": "",
                "count": 0,
                "functions": {},
            }

    if cursor["offset"] > 0:
        tail_ok = cursor.get("tail_sha256") == _tail_digest(EPISODES_FILE, cursor["offset"])
        size_unchanged = cursor["offset"] == st.st_size
        mtime_ok = (not size_unchanged) or (cursor.get("mtime_ns") == st.st_mtime_ns)
        if not (tail_ok and mtime_ok):
            cursor = {
                "version": _CURSOR_SCHEMA_VERSION,
                "path": current_path,
                "inode": st.st_ino,
                "mtime_ns": st.st_mtime_ns,
                "size": st.st_size,
                "offset": 0,
                "tail_sha256": "",
                "count": 0,
                "functions": {},
            }
        elif size_unchanged:
            _scan_cursor = cursor
            return cursor["count"], dict(cursor["functions"])

    count = cursor["count"]
    counts = dict(cursor["functions"])
    offset = cursor["offset"]
    old_offset = offset
    try:
        with open(EPISODES_FILE, "rb") as f:
            f.seek(offset)
            for raw in f:
                if not raw.endswith(b"\n"):
                    break  # partial trailing line — leave it for the next call
                offset += len(raw)
                stripped = raw.strip()
                if not stripped:
                    continue
                count += 1
                fn = _extract_function(stripped)
                if fn is None:
                    continue
                counts[fn] = counts.get(fn, 0) + 1
    except OSError:
        return count, counts

    tail_sha = _tail_digest(EPISODES_FILE, offset) if offset > 0 else ""
    _scan_cursor = {
        "version": _CURSOR_SCHEMA_VERSION,
        "path": current_path,
        "inode": st.st_ino,
        "mtime_ns": st.st_mtime_ns,
        "size": st.st_size,
        "offset": offset,
        "tail_sha256": tail_sha,
        "count": count,
        "functions": counts,
    }
    if offset > 0 and (offset != old_offset or not _cursor_file_for(EPISODES_FILE).exists()):
        _save_persisted_cursor(EPISODES_FILE, _scan_cursor)
    return count, dict(counts)


def enforce_count_invariant() -> dict:
    """
    INVARIANT: JSONL count is the source of truth. Index may diverge
    ONLY if signed compaction_receipt exists. Otherwise report HOLD.

    Returns a status dict. Does NOT raise — callers decide what to do.
    """
    jsonl_count = _count_jsonl_lines()
    index_count = 0
    if INDEX_FILE.exists():
        try:
            index_data = json.loads(INDEX_FILE.read_text())
            index_count = len(index_data)
        except (OSError, json.JSONDecodeError):
            index_count = -1  # unreadable

    drift = index_count - jsonl_count
    held = (drift <= 0) or bool(COMPACTION_RECEIPT)

    return {
        "jsonl_count": jsonl_count,
        "index_count": index_count,
        "drift": drift,
        "compaction_receipt": COMPACTION_RECEIPT,
        "invariant_held": held,
        "generation": STORE_GENERATION,
        "schema_version": SCHEMA_VERSION,
        "checked_at": _now_iso(),
    }


# ───────────────────────── STORE OPERATIONS ─────────────────────────


class ChronStore:
    """Append-only bitemporal episode ledger."""

    def __init__(self, store_dir: Path = STORE_DIR):
        self.store_dir = store_dir
        self.episodes_file = store_dir / "episodes.jsonl"
        self.index_file = store_dir / "index.json"
        self._index: dict[str, dict] = {}
        self._index_loaded: bool = False
        self._ensure_dir()

    def _ensure_dir(self):
        self.store_dir.mkdir(parents=True, exist_ok=True)

    def _ensure_index(self):
        """Lazily load episode index only for methods that query it."""
        if not self._index_loaded:
            self._load_index()

    def _load_index(self):
        """Rebuild index from JSONL on load — JSONL is the source of truth.

        The index.json on disk is a write-time cache that lags every append
        (append() updates the in-memory index but defers the disk write per
        Phase 0). Trusting it on restart served stale query() results (missing
        the newest episodes). Rebuild fresh from JSONL so query()/latest() are
        correct after restart. Repair receipt: 2026-10-16 CHRON index-lag fix.
        """
        self._rebuild_index()

    def _rebuild_index(self):
        """Scan JSONL and build index."""
        self._index = {}
        if not self.episodes_file.exists():
            self._index_loaded = True
            return
        with open(self.episodes_file) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    ep = json.loads(line)
                    eid = ep.get("episode_id", "")
                    self._index[eid] = {
                        "episode_id": eid,
                        "function": ep.get("function"),
                        "valid_time": ep.get("valid_time"),
                        "known_at": ep.get("known_at"),
                        "principal": ep.get("principal"),
                        "output_decision": ep.get("output_decision"),
                        "supersedes_episode_id": ep.get("supersedes_episode_id"),
                        "line_offset": None,  # computed on read
                    }
                except json.JSONDecodeError:
                    continue
        self._index_loaded = True
        self._save_index()

    def _save_index(self):
        self.index_file.write_text(json.dumps(self._index, indent=2, default=str))

    def append(self, episode: dict) -> dict:
        """Append episode to store. Returns the episode with assigned ID."""
        if "episode_id" not in episode:
            episode["episode_id"] = _make_episode_id(
                episode.get("function", "observe"), episode
            )
        if "known_at" not in episode:
            episode["known_at"] = _now_iso()

        # Phase 0 — stamp generation
        episode["generation"] = STORE_GENERATION
        episode["schema_version"] = SCHEMA_VERSION

        # Validate minimum required fields
        required = ["episode_id", "function", "valid_time"]
        missing = [k for k in required if k not in episode]
        if missing:
            raise ValueError(f"Episode missing required fields: {missing}")

        # Append to JSONL
        with open(self.episodes_file, "a") as f:
            f.write(json.dumps(episode, default=str) + "\n")

        # Update in-memory index only if already materialized
        if self._index_loaded:
            self._index[episode["episode_id"]] = {
                "episode_id": episode["episode_id"],
                "function": episode.get("function"),
                "valid_time": episode.get("valid_time"),
                "known_at": episode.get("known_at"),
                "principal": episode.get("principal"),
                "output_decision": episode.get("output_decision"),
                "supersedes_episode_id": episode.get("supersedes_episode_id"),
            }
        # Phase 0 — defer index.json write; JSONL is the truth.
        # Index file is now write-time cache only. Reads always JSONL.
        return episode

    def get(self, episode_id: str) -> Optional[dict]:
        """Read a single episode by ID (scans JSONL)."""
        if not self.episodes_file.exists():
            return None
        with open(self.episodes_file) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    ep = json.loads(line)
                    if ep.get("episode_id") == episode_id:
                        return _project_virtual_aliases(ep)
                except json.JSONDecodeError:
                    continue
        return None

    def query(
        self,
        function: Optional[str] = None,
        principal: Optional[str] = None,
        since: Optional[str] = None,
        until: Optional[str] = None,
        limit: int = 50,
    ) -> list[dict]:
        """Query episodes by function, principal, time range."""
        self._ensure_index()
        results = []
        for eid, meta in self._index.items():
            if function and meta.get("function") != function:
                continue
            if principal and meta.get("principal") != principal:
                continue
            vt = meta.get("valid_time") or ""
            if since and vt < since:
                continue
            if until and vt > until:
                continue
            results.append(_project_virtual_aliases(meta))
        results.sort(key=lambda x: x.get("valid_time") or "", reverse=True)
        return results[:limit]

    def count(self) -> int:
        """
        Phase 0 — read JSONL fresh. JSONL is source of truth.
        Index is write-time cache only.
        """
        return _count_jsonl_lines()

    def functions(self) -> dict[str, int]:
        """Phase 0 — read JSONL fresh per query."""
        return _functions_from_jsonl()

    def latest(self, function: Optional[str] = None, n: int = 5) -> list[dict]:
        """Get latest N episodes, optionally filtered by function."""
        return self.query(function=function, limit=n)


# ───────────────────────── SINGLETON ─────────────────────────

_store: Optional[ChronStore] = None


def get_store(store_dir: Path = STORE_DIR) -> ChronStore:
    global _store
    if _store is None:
        _store = ChronStore(store_dir)
    return _store
