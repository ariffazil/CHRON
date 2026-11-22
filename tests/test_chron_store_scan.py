"""
Regression test for the incremental episode-store scan.

Incident (2026-11-22, FI-003 lane 333-AGI): canary/9
(AAA-ATTENTION-CONVERGENCE) failed intermittently — ~17% of runs. The cause
was NOT an attention regression: AAA's TemporalAdapter calls CHRON's
chron_store_stats under a 5.0 s budget, and that tool scanned the whole
530 MB / 415k-record episode store TWICE per call (read_text().splitlines()
for the count, then json.loads() over every record for the histogram).
Measured 6.5-9.7 s per call. The MCP path therefore timed out on EVERY
call and silently degraded to a /health fallback; when even the fallback
missed its budget, the canary reported "attention pivot regressed".

The fix scans ONCE, incrementally. These tests pin the two properties that
matter: the results are IDENTICAL to the original implementation, and an
append is visible immediately.

DITEMPA BUKAN DIBERI.
"""

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import chron_store as store  # noqa: E402


# ── The original implementations, verbatim — the oracle ──────────────────────
def oracle_count(path: Path) -> int:
    if not path.exists():
        return 0
    try:
        return sum(1 for line in path.read_text().splitlines() if line.strip())
    except OSError:
        return 0


def oracle_functions(path: Path) -> dict:
    counts: dict = {}
    if not path.exists():
        return counts
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    ep = json.loads(line)
                    fn = ep.get("function", "?")
                    counts[fn] = counts.get(fn, 0) + 1
                except json.JSONDecodeError:
                    continue
    except OSError:
        pass
    return counts


def _write_store(path: Path, records: list[dict]) -> None:
    with open(path, "w") as f:
        for rec in records:
            f.write(json.dumps(rec) + "\n")


def _point_store_at(path: Path) -> None:
    """Point the module at a temporary store and reset the scan cursor."""
    store.EPISODES_FILE = path
    store._scan_cursor = {"inode": None, "offset": 0, "count": 0, "functions": {}}


def test_count_matches_oracle_on_mixed_records():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "episodes.jsonl"
        records = [
            {"episode_id": "a", "function": "observe"},
            {"episode_id": "b", "function": "verify"},
            {"episode_id": "c", "function": "observe"},
            {"episode_id": "d", "function": "learn"},
        ]
        _write_store(p, records)
        _point_store_at(p)
        assert store._count_jsonl_lines() == oracle_count(p) == 4


def test_functions_match_oracle_on_mixed_records():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "episodes.jsonl"
        records = [
            {"episode_id": "a", "function": "observe"},
            {"episode_id": "b", "function": "verify"},
            {"episode_id": "c", "function": "observe"},
        ]
        _write_store(p, records)
        _point_store_at(p)
        assert store._functions_from_jsonl() == oracle_functions(p)


def test_record_without_function_field_is_counted_as_question_mark():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "episodes.jsonl"
        records = [
            {"episode_id": "a", "function": "observe"},
            {"episode_id": "b"},  # no function field
        ]
        _write_store(p, records)
        _point_store_at(p)
        assert store._functions_from_jsonl() == oracle_functions(p) == {"observe": 1, "?": 1}


def test_malformed_line_is_skipped_identically():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "episodes.jsonl"
        p.write_text(
            json.dumps({"episode_id": "a", "function": "observe"}) + "\n"
            + "{not valid json\n"
            + json.dumps({"episode_id": "b", "function": "verify"}) + "\n"
        )
        _point_store_at(p)
        assert store._functions_from_jsonl() == oracle_functions(p)
        # count() counts non-blank lines, including the malformed one
        assert store._count_jsonl_lines() == oracle_count(p)


def test_blank_lines_are_excluded_from_both():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "episodes.jsonl"
        p.write_text(
            json.dumps({"episode_id": "a", "function": "observe"}) + "\n"
            + "\n"
            + "   \n"
            + json.dumps({"episode_id": "b", "function": "verify"}) + "\n"
        )
        _point_store_at(p)
        assert store._count_jsonl_lines() == oracle_count(p) == 2
        assert store._functions_from_jsonl() == oracle_functions(p)


def test_append_is_visible_immediately():
    """The incremental cursor must not hide a record appended after the scan."""
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "episodes.jsonl"
        _write_store(p, [{"episode_id": "a", "function": "observe"}])
        _point_store_at(p)

        assert store._count_jsonl_lines() == 1
        assert store._functions_from_jsonl() == {"observe": 1}

        with open(p, "a") as f:
            f.write(json.dumps({"episode_id": "b", "function": "verify"}) + "\n")

        assert store._count_jsonl_lines() == 2
        assert store._functions_from_jsonl() == {"observe": 1, "verify": 1}


def test_trailing_fragment_without_newline_is_not_counted_until_complete():
    """A partially written record must not be counted as a whole record.

    DELIBERATE DIVERGENCE from the original implementation, and the reason the
    incremental scan is safe at all:

      The original `read_text().splitlines()` counted a trailing fragment with
      no newline as a line. The incremental scan cannot: the fragment may be a
      record still being written, and counting it now would DOUBLE-count it
      once the append completes the line.

      Not counting it is also the CORRECT reading for the consumer that
      matters. enforce_count_invariant() compares the JSONL count against the
      index, and the index is updated only after a whole record is written. If
      count() counted a torn fragment, the two would differ by one during
      every write and the invariant would report a false drift.

      So: a torn record is not an episode until it is complete. Both counts
      agree again the moment the newline lands.
    """
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "episodes.jsonl"
        _write_store(p, [{"episode_id": "a", "function": "observe"}])
        _point_store_at(p)
        assert store._count_jsonl_lines() == 1

        with open(p, "a") as f:
            f.write('{"episode_id": "b", "funct')  # torn write, no newline

        # The fragment is not a complete record, so it is not counted, and the
        # function histogram must not claim it either.
        assert store._count_jsonl_lines() == 1
        assert store._functions_from_jsonl() == {"observe": 1}

        with open(p, "a") as f:
            f.write('ion": "verify"}\n')

        # Once complete, it counts exactly once — and now matches the oracle.
        assert store._count_jsonl_lines() == oracle_count(p) == 2
        assert store._functions_from_jsonl() == oracle_functions(p)


def test_truncation_invalidates_the_cursor():
    """A shrunken file must force a full re-read, not a stale cursor read."""
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "episodes.jsonl"
        _write_store(p, [{"episode_id": f"e{i}", "function": "observe"} for i in range(5)])
        _point_store_at(p)
        assert store._count_jsonl_lines() == 5

        # Truncate to 2 records.
        _write_store(p, [{"episode_id": "e0", "function": "observe"},
                          {"episode_id": "e1", "function": "observe"}])
        assert store._count_jsonl_lines() == oracle_count(p) == 2
        assert store._functions_from_jsonl() == oracle_functions(p)


def test_missing_file_returns_zeros():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "does-not-exist.jsonl"
        _point_store_at(p)
        assert store._count_jsonl_lines() == 0
        assert store._functions_from_jsonl() == {}


if __name__ == "__main__":
    import traceback

    failures = 0
    for name, fn in sorted(globals().items()):
        if not name.startswith("test_") or not callable(fn):
            continue
        try:
            fn()
            print(f"  PASS  {name}")
        except Exception:
            failures += 1
            print(f"  FAIL  {name}")
            traceback.print_exc()
    print(f"\n{'ALL PASS' if failures == 0 else str(failures) + ' FAILED'}")
    sys.exit(1 if failures else 0)
