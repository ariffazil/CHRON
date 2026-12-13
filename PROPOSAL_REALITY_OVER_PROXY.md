# REPAIR PROPOSAL: REALITY OVER PROXY

Worktree: `/root/worktrees/agy-cli/chron-reality-over-proxy`  
Branch: `agy-cli/reality-over-proxy-20261214` (base `main@bc2572f`)  
Mode: Bounded repair proposal in isolated worktree (**ZERO production mutations**, **0 new organs/DBs/aggregate metrics**)

---

## 1. Six Mission Requirements Addressed (`[OBS]` / `[DER]`)

| # | Mission Requirement | Implementation in Worktree |
|---|---|---|
| 1 | Separate `execution`, `technical`, `consequence`, `learning`, `human` value | Added 5-layer `success_layers` object in `lesson_uptake.py` (`check-range-snapshot` and `run`), never rolled into a single score. |
| 2 | Prevent stale/insufficient/duplicated/incompatible/single-source `HEALTHY` | Fail-closed gates in `chron_proxy_reality.py` (`COVERAGE_INSUFFICIENT`, `UNATTRIBUTED_OBSERVATION`, `INCOMPATIBLE_OR_MISSING_UNITS`, `STALE_OBSERVATIONS`, `SAME_SOURCE_NOT_INDEPENDENT`, `REALITY_BELOW_ADEQUACY_FLOOR`, `PROXY_RISING_REALITY_FLAT`, read-side deduplication, default `persist=False`). |
| 3 | Correct trend recovery (`[1.0, 0.75, 1.0]` != `"down"`) | Replaced split-half bias with OLS slope + explicit V-shape recovery guard in `_compute_trend()` + unit test proof (`[1.0, 0.75, 1.0] -> "flat"`). |
| 4 | Distinguish observation, verification, failed execution, repeated receipts, consequential outcomes | Added `classify_receipt_stream()` in `chron_proxy_reality.py` (5 mutually exclusive classes, zero double-counting). |
| 5 | Zero eligible observations never counted as `PASS` or `IMPROVED` | `check-range-snapshot` returns `result="NOT_YET_EVALUABLE"` (`run` sets `governance_verdict="ARMED_ZERO_ELIGIBLE_OBSERVATIONS"`); `chron_loop_close._measured_effect()` scopes `RANGE_STALE_AT_MINT` to numeric-range predictions and returns `NOT_YET_EVALUABLE` (`met=False`) when `eligible_after == 0`. |
| 6 | Preserve original timestamps, ZEN-4, HSI-001, Slice 2, historical receipts | Added `observed_at` override in `observe()` so draining keeps `computed_at`; raw JSONL files remain append-only; zero edits to `/root/chron`, `AAA-hsi-001`, or `arifFlow` Slice 2. |

---

## 2. Read-Only Replay on Live KVM8 Logs (`[OBS]`)

Replayed worktree logic read-only against production `/root/chron/data/`, `/var/lib/arifflow/receipts.jsonl`, and `/var/lib/aaa-a2a/a2a-outcomes.jsonl`:

- **CHRON Proxy–Reality (`25` pairs):**
  - **BEFORE:** `20 UNKNOWN`, `4 HEALTHY`, `1 FAILING`, `0 GAMING`
  - **AFTER:** **`0 HEALTHY`**, **`1 GAMING`** (`pr-arifflow-615a751b`: `fq_quotient=1.3964` vs `healthy_actor_fraction=0.3913`, blockers `SAME_SOURCE_NOT_INDEPENDENT`, `REALITY_BELOW_ADEQUACY_FLOOR`), **`24 UNKNOWN`** (`FED` unit drift; `CHRON` stale + same-source; `A-FORGE` unattributed `""` + unit missing + stale; `AAA` stale/same-source/missing-unit).
- **Policy Evaluation (`lesson-range_stale_at_mint-2`):**
  - **BEFORE:** `IMPROVED` (`0/26` across unrelated non-range claims).
  - **AFTER:** **`NOT_YET_EVALUABLE`** (`met=False`, `eligible_after=0` in `numeric_range_predictions` scope).
- **Live Receipt Stream Partition (`classify_receipt_stream`):**
  - `arifFlow` (`/var/lib/arifflow/receipts.jsonl`, `2,402` rows): `CONSEQUENTIAL_OUTCOME=7`, `VERIFICATION=11`, `OBSERVATION=38`, `FAILED_EXECUTION=227`, `REPEATED_RECEIPT=2,119` (`88.2%`).
  - `A2A` (`/var/lib/aaa-a2a/a2a-outcomes.jsonl`, `851` rows): `CONSEQUENTIAL_OUTCOME=16`, `REPEATED_RECEIPT=101`, `FAILED_EXECUTION=734` (`86.3%`).
