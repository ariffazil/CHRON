<!-- SOT-MANIFEST
owner: Muhammad Arif bin Fazil (F13 SOVEREIGN)
federation_release: v2026.11.21
last_verified: 2026-11-21T13:16:00Z
organ: CHRON
role: The Measure (Time) — temporal_consequence_tracker
doctrine: "Demi masa. Time is the witness. CHRON predicts, verifies, calibrates, and tracks attention debt. Never a scheduler. Never a memory owner."
authority_ceiling: 555_COMPUTE_ONLY
port: 18102
unit: chron-mcp.service
tools_live: 24 (reconciled on main + host :18102; 8 resources, 4 prompts)
public_health: https://chron.arif-fazil.com/health
public_mcp: https://chron.arif-fazil.com/mcp
public_llms: https://chron.arif-fazil.com/llms.txt
truth_rule: live :18102/health + MCP tools/list beat any static count in prose
-->

<p align="center">
  <img src="docs/assets/chron-hero.png" alt="CHRON — prediction, verification, and calibration along the arrow of time" width="100%">
</p>

# CHRON

### Predict. Verify. Calibrate. · *Demi masa.*

**CHRON is the temporal consequence tracker of the arifOS agentic federation.** It records falsifiable predictions with explicit verification horizons, checks outcomes against reality once windows close, scores empirical calibration (Brier score + Wilson 95% CI), and tracks unresolved attention debt (`AD`).

When agents execute without waiting for outcomes, confidence detaches from reality. CHRON anchors the federation to the arrow of time: *did what we expected actually happen?*

**Declared role** [![Authority](https://img.shields.io/badge/authority-555__COMPUTE__ONLY-d4a853?style=flat-square)](#role-invariant) [![License](https://img.shields.io/github/license/ariffazil/CHRON?style=flat-square)](./LICENSE) [![Python](https://img.shields.io/badge/dynamic/toml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fariffazil/CHRON%2Fmain%2Fpyproject.toml&query=%24.project.requires-python&label=python&style=flat-square)](./pyproject.toml)

**Checked by machines** [![CI](https://img.shields.io/github/actions/workflow/status/ariffazil/CHRON/ci.yml?branch=main&label=CI&style=flat-square)](https://github.com/ariffazil/CHRON/actions/workflows/ci.yml) [![Public health](https://img.shields.io/website?url=https%3A%2F%2Fchron.arif-fazil.com%2Fhealth&label=public%20health&style=flat-square)](https://chron.arif-fazil.com/health) [![Issues](https://img.shields.io/github/issues/ariffazil/CHRON?style=flat-square)](https://github.com/ariffazil/CHRON/issues) [![Pull requests](https://img.shields.io/github/issues-pr/ariffazil/CHRON?style=flat-square)](https://github.com/ariffazil/CHRON/pulls)

**Repository activity** [![Last commit](https://img.shields.io/github/last-commit/ariffazil/CHRON/main?style=flat-square)](https://github.com/ariffazil/CHRON/commits/main) [![Commits per month](https://img.shields.io/github/commit-activity/m/ariffazil/CHRON?style=flat-square)](https://github.com/ariffazil/CHRON/commits/main) [![Top language](https://img.shields.io/github/languages/top/ariffazil/CHRON?style=flat-square)](https://github.com/ariffazil/CHRON) [![Repo size](https://img.shields.io/github/repo-size/ariffazil/CHRON?style=flat-square)](https://github.com/ariffazil/CHRON) [![Contributors](https://img.shields.io/github/contributors/ariffazil/CHRON?style=flat-square)](https://github.com/ariffazil/CHRON/graphs/contributors) [![Forks](https://img.shields.io/github/forks/ariffazil/CHRON?style=flat-square)](https://github.com/ariffazil/CHRON/forks)

<sub>The authority badge states a design limit, not a measurement. The rest are read live from GitHub or the public health endpoint. Red and grey stay visible on purpose. Live counts are in [Current verified state](#current-verified-state), not in badges.</sub>

## In 30 seconds

| | |
|---|---|
| **The problem** | Agents move on before consequences land, so confidence drifts away from what actually happened. |
| **What CHRON does** | Records dated predictions, checks them when the window closes, and scores how often the system was right. |
| **Who decides** | arifOS judges. CHRON only measures; it never approves, executes or seals. |
| **Try it** | `curl -s https://chron.arif-fazil.com/health` (read-only). |
| **What is not proven yet** | That the scores improve decisions. See [Evidence and known gaps](#evidence--known-gaps). |

<!-- ═══════════════════════════════════════════════════════════════════════ -->
<!-- LANE 1: THE 60-SECOND HUMAN HORIZON                                     -->
<!-- ═══════════════════════════════════════════════════════════════════════ -->

## What is this?
CHRON tracks events, dated predictions, outcome verifications, empirical calibration scores, and attention debt (`AD`) across the arifOS system over HTTP/MCP on port `18102`.

## Why does it exist?
AI agents optimize for immediate plausibility and move on before consequences land. Without dated falsifiers, reality checks, and honest error tracking, systems mistake activity for accuracy.

## Who bears the consequence if this fails?
The human operator and institutional truth. Unchecked overconfidence and unclosed loops accumulate hidden risk until real-world deadlines fail.

## What does it protect?
Temporal honesty, epistemic humility, and calibration grounded in measured outcomes rather than narrative self-report.

## What CHRON will never do
* **NEVER self-authorize or judge:** Verdict authority (`SEAL` / `HOLD` / `VOID` / `SABAR`) belongs strictly to [`arifOS`](https://github.com/ariffazil/arifOS).
* **NEVER execute external mutations:** Execution belongs to [`A-FORGE`](https://github.com/ariffazil/A-FORGE).
* **NEVER own canonical sovereign memory:** Permanent sealed ledgers belong to VAULT999.
* **NEVER invent confidence when data is absent:** Missing confidence stays `null` / `INSUFFICIENT` (`BL02` fail-closed contract in [`tests/test_bl02_failclosed.py`](./tests/test_bl02_failclosed.py)).
* **NEVER publish private human event stores:** Runtime event files and ledgers stay excluded from public GitHub `main`.

## Human First
This system exists to serve humans. Humans remain sovereign.  
CHRON may record forecasts, measure error, and surface due checks.  
**The system may never become authority over a human.**

---

<!-- ═══════════════════════════════════════════════════════════════════════ -->
<!-- LANE 2: MACHINE-EXECUTABLE CONTRACT                                     -->
<!-- ═══════════════════════════════════════════════════════════════════════ -->

```yaml
organ:
  name: CHRON
  purpose: temporal-consequence-and-calibration
  repository: https://github.com/ariffazil/CHRON

authority:
  owner: Muhammad Arif bin Fazil (F13 SOVEREIGN)
  ceiling: 555_COMPUTE_ONLY
  can_propose: yes
  can_verify: yes
  can_authorize: no
  can_execute: no
  can_witness: yes
  can_record: temporal_ledgers_only

boundaries:
  self_authorization: prohibited
  constitutional_judgment: prohibited
  infrastructure_mutation: prohibited
  synthetic_confidence_backfill: prohibited

truth:
  local_health: http://127.0.0.1:18102/health
  public_health: https://chron.arif-fazil.com/health
  mcp_endpoint: https://chron.arif-fazil.com/mcp
  freshness_rule: live_probe_beats_static_prose
  unknown_behavior: fail_closed

status:
  proven: prediction_verification_brier_scoring_and_attention_debt
  partial: lesson_to_policy_causal_uptake
  target: independent_external_calibration_audit
```

---

> ### Role invariant
> **Time is the witness.** CHRON computes and verifies along the arrow of time; it never judges, never executes, and never seals.
> *CHRON measures time. [`FRAME`](https://github.com/ariffazil/FRAME) observes fleet posture. [`arifFlow`](https://github.com/ariffazil/arifFLOW) gates execution tempo. [`arifOS`](https://github.com/ariffazil/arifOS) judges. [`A-FORGE`](https://github.com/ariffazil/A-FORGE) acts.*

[30-second proof](#30-second-proof) · [Agentic federation role](#agentic-federation-role) · [MCP surface](#mcp-surface) · [Current verified state](#current-verified-state) · [Known gaps & upgrade queue](#evidence--known-gaps) · [`llms.txt`](./llms.txt) · [`LICENSE`](./LICENSE)

| Audience | What you get |
|---|---|
| **Human** | Honest accountability over time — did predictions come true, how well-calibrated is the system, and what open loops are accruing debt? |
| **Agent / MCP** | Streamable HTTP MCP on `:18102` (`chron.arif-fazil.com/mcp`) for session temporal briefings, prediction filing, due verification, Brier calibration, and `AD` queries |
| **Developer** | Modular Python temporal engine ([`server.py`](./server.py), [`chron_prediction.py`](./chron_prediction.py), [`chron_learn.py`](./chron_learn.py), [`chron_loop_close.py`](./chron_loop_close.py)) backed by FastMCP + systemd timers |
| **Auditor** | [Current verified state](#current-verified-state) · [Known gaps & upgrade queue](#evidence--known-gaps) · [BL02 fail-closed contract](./tests/test_bl02_failclosed.py) |

Live: `https://chron.arif-fazil.com` · MCP `https://chron.arif-fazil.com/mcp` · [`llms.txt`](./llms.txt)

Sister organs: [arifOS](https://github.com/ariffazil/arifOS) · [A-FORGE](https://github.com/ariffazil/A-FORGE) · [AAA](https://github.com/ariffazil/AAA) · [FRAME](https://github.com/ariffazil/FRAME) · [arifFlow](https://github.com/ariffazil/arifFLOW) · [WELL](https://github.com/ariffazil/WELL) · [WEALTH](https://github.com/ariffazil/WEALTH) · [GEOX](https://github.com/ariffazil/GEOX) · [arif-fazil.com](https://github.com/ariffazil/arif-fazil.com)

---

## Where CHRON sits in the loop

CHRON is the "did what we expected actually happen" step: after [arifOS](https://github.com/ariffazil/arifOS#how-the-federation-works) judges and [A-FORGE](https://github.com/ariffazil/A-FORGE#the-loop-with-arifos) executes, CHRON compares the expectation with the outcome. [FRAME](https://github.com/ariffazil/FRAME#where-frame-sits-in-the-loop) separately checks that organs are alive and unchanged.

Observed on the host, 2026-12-13 (`/health`): 339 prediction records, of which 93 active, 109 verified, 56 closed as untestable and 2 unverifiable. These are record counts, not an accuracy score. Whether the verifications changed any later decision is not measured here.

## Agentic federation role

```mermaid
flowchart LR
    HERMES["HERMES / Agents<br/>Inbound claims & session start"] --> CHRON["CHRON :18102<br/>Predictions · Verifications · Brier · AD"]
    CHRON -->|"chron_temporal_briefing · AD"| AAA["AAA Control Plane<br/>Attention prioritization"]
    CHRON -->|"loop metrics · receipts"| FLOW["arifFlow :7073<br/>Metabolism pulse"]
    FRAME["FRAME :18085<br/>Independent fleet observer"] <-->|"chron_frame_witness"| CHRON
    AAA --> ARIFOS["arifOS Kernel :8088<br/>Constitutional judgment"]
    CHRON -->|"empirical F2 calibration"| ARIFOS
    ARIFOS -->|"SEAL'd verdict"| FORGE["A-FORGE :7071/:7072<br/>Governed execution"]
```

CHRON feeds live across the federation:
- **`AAA` / Harnesses:** Session startup briefings (`chron_temporal_briefing`), attention-debt weighting, and cross-agent prediction attribution (`per_actor` calibration in [`chron_attribution.py`](./chron_attribution.py)).
- **`arifFlow` ([`chron_ariflow_bridge.py`](./chron_ariflow_bridge.py) / [`bridge_flow.py`](./bridge_flow.py)):** Consumes receipt streams and connects temporal loop closure back to federation flow state.
- **`FRAME` ([`chron_frame.py`](./chron_frame.py)):** Probed as 1 of 14 active organs by `FRAME :18085/frame/probe` and bridged via `chron_frame_witness` on the live host.
- **`arifOS` Kernel:** Provides empirical temporal calibration weights while `arifOS` retains constitutional judgment authority.

---

## 30-second proof

Public read-only probe (no credentials):

```bash
curl -s https://chron.arif-fazil.com/health | jq .
curl -s https://chron.arif-fazil.com/llms.txt
```

On the production host:

```bash
curl -s http://127.0.0.1:18102/health | jq '{status, episodes, predictions, calibration, attention_debt}'
```

---

## What CHRON does

1. **Register falsifiable anchors (`chron_create_event`, `chron_generate_predictions`):** Every expectation carries a target window, measurable claim, verifier method, and falsifier condition.
2. **Surface due checks (`chron_predictions_due`, `verify_due.py`):** Identifies open predictions whose verification date has arrived.
3. **Close against observed reality (`chron_record_verification`, `chron_resolve_unverifiable`):** Records `VERIFIED_TRUE`, `VERIFIED_FALSE`, or `UNVERIFIABLE` without erasing prior records.
4. **Score empirical calibration (`chron_learn.py`, `chron_calibration_state`):** Computes mean Brier score, accuracy with Wilson 95% CI, and per-actor overconfidence bias without inventing synthetic `0.5`/`0.25` priors.
5. **Track attention debt & loop closures (`chron_attention_debt.py`, `chron_loop_close.py`):** Quantifies unresolved temporal backlog (`AD`) and summarizes completed verify-to-learn loops.

---

## MCP surface

CHRON serves Streamable HTTP MCP via [`mcp_server.py`](./mcp_server.py) and [`server.py`](./server.py) on `:18102`, exposing **24** annotated tools (1:1 parity in [`mcp_annotations.py`](./mcp_annotations.py)), **8** resources, and **4** prompts.

| Category | Tools (`24` total) | Primary module |
|---|---|---|
| **Prediction & Verification** | `chron_predictions_due`, `chron_active_predictions`, `chron_verified_predictions`, `chron_generate_predictions`, `chron_record_verification`, `chron_resolve_unverifiable`, `chron_amend_verification` | [`chron_prediction.py`](./chron_prediction.py) · [`chron_verify.py`](./chron_verify.py) |
| **Calibration & Learning** | `chron_calibration_state`, `chron_lessons`, `chron_episodes` | [`chron_learn.py`](./chron_learn.py) · [`chron_episode.py`](./chron_episode.py) |
| **Events, Debt & Timing** | `chron_create_event`, `chron_active_events`, `chron_temporal_briefing`, `chron_attention_debt`, `chron_reconcile_state`, `chron_timing_audit`, `chron_resolve_event` | [`chron_attention_debt.py`](./chron_attention_debt.py) · [`chron_briefing.py`](./chron_briefing.py) |
| **Proxy-Reality, Witness & Clock** | `chron_proxy_reality_register`, `chron_proxy_reality_observe`, `chron_proxy_reality_state`, `chron_frame_witness`, `chron_time_now` | [`chron_proxy_reality.py`](./chron_proxy_reality.py) · [`chron_frame.py`](./chron_frame.py) |
| **Store & Loop Diagnostics** | `chron_store_stats`, `chron_last_loop` | [`chron_store.py`](./chron_store.py) · [`chron_loop_close.py`](./chron_loop_close.py) |

**Resources (8):** `chron://state`, `chron://index`, `chron://predictions/active`, `chron://events/upcoming`, `chron://calibration`, `chron://lessons`, `chron://schema`, `chron://doctrine`.  
**Prompts (4):** `briefing_prompt`, `forecast_prompt`, `calibrate_prompt`, `audit_prompt`.

---

## Current verified state

**Observed at `2026-11-18T07:56:51Z`** via `http://127.0.0.1:18102/health`, `https://chron.arif-fazil.com/health`, and Streamable HTTP MCP `tools/list` on `:18102/mcp`:

| Metric | Live Measured Value |
|---|---|
| Service / Port | `ok` · `chron-mcp.service` on `:18102` (`https://chron.arif-fazil.com/health` HTTP `200`) |
| MCP Surface | **24** tools · 8 resources · 4 prompts (annotated 24/24 in `mcp_annotations.py`) |
| Episodes | `199,709` |
| Predictions | `230` total · `85` active · `85` verified · `2` unverifiable awaiting evidence · `11` closed untestable · `0` orphan verification records |
| Calibration | `84` verified · `48` correct · `32` incorrect · `4` mixed → 48/84 = `0.5714` · Wilson 95% CI `[0.4648, 0.6718]` · mean Brier `0.2244` · quality `SUFFICIENT`. ⚠ Open defect (2026-11-27): `chron_calibration_state` reports accuracy `0.6022` (and `0.5974` on the 83-record scope excluding one synthetic self-test); neither is derivable from its own counts, whose ratios are `0.5714` and `0.5663`. Do not quote the reported accuracy until its definition is fixed. |
| Attention Debt (`AD`) | `1,357.69` across `53` items (`+21.8127/day`) |
| Systemd Timers | `chron-edge-midday`, `chron-loop-closer`, `chron-prediction-verifier`, `chron-reality-impact-attestor`, `chron-task0-reconciliation` active |

If this snapshot conflicts with `:18102/health` or `tools/list`, the live endpoint wins.

---

## Architecture & core modules

| File | Purpose |
|---|---|
| [`server.py`](./server.py) · [`mcp_server.py`](./mcp_server.py) | FastMCP application, HTTP `/health`, `24` live tools (`19` on `main`), resources, prompts |
| [`chron_store.py`](./chron_store.py) · [`chron_episode.py`](./chron_episode.py) | Episode/ledger store access and schema helpers |
| [`chron_prediction.py`](./chron_prediction.py) · [`chron_verify.py`](./chron_verify.py) · [`verify_due.py`](./verify_due.py) | Prediction creation, due verification sweeps, resolution ledger |
| [`chron_learn.py`](./chron_learn.py) · [`chron_attribution.py`](./chron_attribution.py) | Brier calibration, Wilson intervals, fail-closed `BL02` actor attribution |
| [`chron_loop_close.py`](./chron_loop_close.py) | Full temporal loop closure (`outcome -> learning -> candidate`) |
| [`chron_attention_debt.py`](./chron_attention_debt.py) · [`chron_briefing.py`](./chron_briefing.py) | Attention-debt accumulation and session briefings |
| [`chron_proxy_reality.py`](./chron_proxy_reality.py) · [`chron_frame.py`](./chron_frame.py) | Proxy-vs-reality drift metrics and FRAME witness client |
| [`chron_ariflow_bridge.py`](./chron_ariflow_bridge.py) · [`bridge_flow.py`](./bridge_flow.py) | Receipt bridge to [`arifFlow`](https://github.com/ariffazil/arifFLOW) |

---

## Evidence & known gaps

| Item | Current State | Status |
|---|---|---|
| Code & test reconciliation | `24`-tool runtime modules, `lesson_uptake.py`, `chron_causal_contract.py`, `pyproject.toml`, `SECURITY.md`, `FEDERATION_CONTRACT.md`, and CI reconciled on `main` | **Closed** |
| Hermetic pytest + CI gate | `tests/test_bl02_failclosed.py` collection crash fixed; `tests/test_frame_witness_integration.py` covers `24` tools + mock/live FRAME witness | **Closed in CI** (host-fixture tests stay guarded to host stores) |
| Causal lesson attribution | `chron_causal_contract.py` discloses `MECHANISM_ABSENT` vs `MECHANISM_PRESENT`; policy-promotion gating awaits explicit owner verdict | **Open (by design)** |
| External audit | Calibration metrics are runtime self-report; no external auditor has independently certified the pipeline | **Open** |

---

## Development

```bash
git clone https://github.com/ariffazil/CHRON.git
cd CHRON
uv sync --frozen --extra dev
uv run pytest -q
# Live cross-organ probe on the production host:
CHRON_RUN_LIVE_TESTS=1 uv run pytest tests/test_frame_witness_integration.py -q
# On the production host (chron-mcp.service runs from /root/chron with PYTHONPATH=/root):
PYTHONPATH=/root CHRON_MCP_PORT=18102 python3 mcp_server.py
```

See [`SECURITY.md`](./SECURITY.md), [`FEDERATION_CONTRACT.md`](./FEDERATION_CONTRACT.md), [`AGENTS.md`](./AGENTS.md), and [`.github/workflows/ci.yml`](./.github/workflows/ci.yml).

Check live service & scheduled sweeps:

```bash
systemctl status chron-mcp.service
systemctl list-timers 'chron-*'
```

---

## License & federation identity

**AGPL-3.0** ([`LICENSE`](./LICENSE)) — DITEMPA BUKAN DIBERI — Forged, Not Given. Built by **Muhammad Arif bin Fazil** (`F13 SOVEREIGN`).

<!-- FEDERATION-STANDARD v2026-12-13 START :: 333-AGI federation alignment :: source: earlier audit rows kept as written + live probes 2026-12-13 :: previous: v2026-11-18 333-AGI audit :: source: live probes + git :: regenerate: re-run probe -->
## 🔗 Federation Identity (verified 2026-11-18)
| Field | Value |
|---|---|
| Organ | `chron` · METABOLISM · temporal_consequence_tracker |
| Ports | 18102 (`/health`, `/mcp`) |
| Unit | `chron-mcp.service` |
| Authority ceiling | `555_COMPUTE_ONLY` |
| Live (SOT probe @2026-11-18) | `UP` (`24` tools · `199,709` episodes · `230` predictions) |
| Branch alignment | `main` reconciled (`24` tools, `uv lock` + pytest CI) |
| Public Endpoint / MCP | `https://chron.arif-fazil.com/health` · `https://chron.arif-fazil.com/mcp` · `https://chron.arif-fazil.com/llms.txt` |
| Federation overview | The whole federation in plain language: [arifOS README](https://github.com/ariffazil/arifOS/blob/main/README.md), section "One federation, distinct responsibilities". The ratified boundaries are in [FEDERATION_CONTRACT.md](https://github.com/ariffazil/arifOS/blob/main/FEDERATION_CONTRACT.md). |
| Agent discovery (A2A) | https://aaa.arif-fazil.com/.well-known/agent.json - AAA owns the federation's single discovery card; no component publishes a competing copy |
| Flow graph | [FEDERATION_CONTRACT.md](https://github.com/ariffazil/arifOS/blob/main/FEDERATION_CONTRACT.md) section 4 authority chain and section 2 organ map (ratified, public). The older link to AAA's own mirror was not publicly readable (checked 2026-12-13). |
<!-- FEDERATION-STANDARD v2026-12-13 END -->

---

## External Footprint & Discovery

- **Discoverable:** YES (GitHub repository, public MCP door at `chron.arif-fazil.com/mcp`, [`llms.txt`](./llms.txt))
- **Authority Ceiling:** `555_COMPUTE_ONLY` (temporal prediction, verification, and calibration — never verdict or execution)
- **Inspectable & Forkable:** YES
- **Independent Validation:** NOT YET ESTABLISHED

Canonical Witness Ledger: [EXTERNAL_WITNESS_LEDGER.md](https://github.com/ariffazil/arifOS/blob/main/docs/EXTERNAL_WITNESS_LEDGER.md)
