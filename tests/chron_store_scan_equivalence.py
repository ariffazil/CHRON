#!/usr/bin/env python3
"""Equivalence + performance test for the chron_store scan rewrite.

Proves the new _count_jsonl_lines() and _functions_from_jsonl() return
IDENTICAL results to the original implementations on the real 530 MB store,
and measures the speedup.

The original implementations are reproduced verbatim here as the oracle.
"""
import json
import os
import sys
import time

sys.path.insert(0, "/root/worktrees/qwen/CHRON")
import chron_store as NEW  # noqa: E402

EPISODES = NEW.EPISODES_FILE


# ── ORACLE: the original implementations, verbatim ─────────────────────────
def oracle_count() -> int:
    if not EPISODES.exists():
        return 0
    try:
        return sum(1 for line in EPISODES.read_text().splitlines() if line.strip())
    except OSError:
        return 0


def oracle_functions() -> dict:
    counts = {}
    if not EPISODES.exists():
        return counts
    try:
        with open(EPISODES) as f:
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


print(f"store: {EPISODES}  ({EPISODES.stat().st_size/1e6:.1f} MB)")
print()

print("=== 1. oracle (original) timings ===")
t0 = time.monotonic(); oc = oracle_count(); t_count = time.monotonic() - t0
print(f"  oracle count()      {t_count:7.3f}s -> {oc}")
t0 = time.monotonic(); of = oracle_functions(); t_func = time.monotonic() - t0
print(f"  oracle functions()  {t_func:7.3f}s -> {of}")
print(f"  oracle TOTAL        {t_count+t_func:7.3f}s")

print()
print("=== 2. new implementation timings ===")
t0 = time.monotonic(); nc = NEW._count_jsonl_lines(); t_count2 = time.monotonic() - t0
print(f"  new count()         {t_count2:7.3f}s -> {nc}")
t0 = time.monotonic(); nf = NEW._functions_from_jsonl(); t_func2 = time.monotonic() - t0
print(f"  new functions()     {t_func2:7.3f}s -> {nf}")
print(f"  new TOTAL           {t_count2+t_func2:7.3f}s")

print()
print("=== 3. EQUIVALENCE (the assertion that matters) ===")
ok = True
if oc != nc:
    print(f"  FAIL count: oracle={oc} new={nc}")
    ok = False
else:
    print(f"  PASS count identical: {nc}")
if of != nf:
    print(f"  FAIL functions: oracle={of} new={nf}")
    ok = False
else:
    print(f"  PASS functions identical: {nf}")
if sum(of.values()) != sum(nf.values()):
    print(f"  FAIL totals differ: {sum(of.values())} vs {sum(nf.values())}")
    ok = False

print()
print("=== 4. second call (incremental cursor warm) ===")
t0 = time.monotonic(); nf2 = NEW._functions_from_jsonl(); t_warm = time.monotonic() - t0
print(f"  new functions() warm {t_warm:7.3f}s -> same={nf2 == nf}")

print()
print("=== 5. append visibility (does a new record show up?) ===")
before = NEW._functions_from_jsonl()
print(f"  before: {before}")
print("  (append tested separately in the lane test with a temp store)")

print()
if ok:
    print("VERDICT: EQUIVALENT — the rewrite changes speed, not results")
else:
    print("VERDICT: DIVERGENCE — the rewrite changes results")
