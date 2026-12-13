#!/usr/bin/env python3
"""
CHRON Verification Loop — closes predictions against observed reality.
Runs daily via cron. Queries predictions due, verifies against live data,
and records outcomes via chron_record_verification.

Uses FastMCP 3.x Streamable HTTP with session management.

FIRST TEST: 23 Sept 2026 (RON95 + Brent crude predictions).
"""

import json
import sys
import urllib.request
from datetime import datetime, timezone, timedelta

CHRON_URL = "http://127.0.0.1:18102/mcp"
WEALTH_URL = "http://127.0.0.1:18082/mcp"
LOG_FILE = "/root/chron/verify_log.jsonl"
MYT = timezone(timedelta(hours=8))

_session_ids = {}  # base_url → session_id


def _mcp_raw(base_url, payload, session_id=None):
    """Raw JSON-RPC call with optional session ID. Returns (headers, body_dict).
    Handles both SSE (text/event-stream) and plain JSON responses."""
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    req = urllib.request.Request(
        base_url,
        data=json.dumps(payload).encode(),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        resp_headers = dict(resp.getheaders())
        raw = resp.read().decode()
    # Try SSE format first (data: lines)
    body = None
    for line in raw.split("\n"):
        if line.startswith("data: "):
            body = json.loads(line[6:])
            break
    # Fallback to plain JSON (WEALTH uses this format)
    if body is None and raw.strip():
        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            body = {}
    return resp_headers, body or {}


def _get_session(base_url):
    """Get or create a FastMCP 3.x session for a server."""
    if base_url in _session_ids:
        return _session_ids[base_url]
    payload = {
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "chron-verify", "version": "1.0"},
        },
    }
    headers, _ = _mcp_raw(base_url, payload)
    sid = headers.get("mcp-session-id") or headers.get("Mcp-Session-Id")
    if not sid:
        return None
    _session_ids[base_url] = sid
    # Send initialized notification
    _mcp_raw(base_url, {"jsonrpc": "2.0", "method": "notifications/initialized"}, session_id=sid)
    return sid


def mcp_call(base_url, tool_name, arguments):
    """Call an MCP tool with automatic session management."""
    sid = _get_session(base_url)
    payload = {
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": tool_name, "arguments": arguments},
    }
    _, body = _mcp_raw(base_url, payload, session_id=sid)
    return body


def chron_call(tool_name, arguments):
    try:
        return mcp_call(CHRON_URL, tool_name, arguments)
    except Exception as e:
        # Local direct module fallback when standalone HTTP endpoint is offline
        try:
            import sys
            sys.path.insert(0, '/root')
            sys.path.insert(0, '/root/chron')
            if tool_name == "chron_predictions_due":
                from chron.chron_prediction import get_due
                due = get_due()
                return {"result": {"content": [{"type": "text", "text": json.dumps({"due": due, "count": len(due)})}]}}
            elif tool_name == "chron_record_verification":
                from chron.chron_prediction import load_predictions, verify_prediction, VERIFICATION_LOG, compute_calibration, save_calibration
                preds = {p["prediction_id"]: p for p in load_predictions()}
                pid = arguments.get("prediction_id")
                if pid in preds:
                    v = verify_prediction(
                        preds[pid],
                        observed_outcome=arguments.get("observed_outcome", ""),
                        correct=arguments.get("correct", False),
                        error_class=arguments.get("error_class"),
                    )
                    with open(VERIFICATION_LOG, "a") as f:
                        f.write(json.dumps(v, default=str) + "\n")
                    calib = compute_calibration()
                    save_calibration(calib)
                    return {"result": {"content": [{"type": "text", "text": json.dumps({"status": "OK", "verification": v})}]}}
        except Exception as inner_e:
            pass
        raise e


def wealth_call(tool_name, arguments):
    return mcp_call(WEALTH_URL, tool_name, arguments)


def parse_content(result):
    """Extract text content from MCP tool result."""
    if not result:
        return ""
    content = (result.get("result", {}) or {}).get("content", [])
    for c in content:
        if c.get("type") == "text":
            return c["text"]
    return ""


def parse_json(result):
    """Parse JSON content from MCP result.
    Handles nested JSON: result.content[0].text may itself be a JSON string."""
    text = parse_content(result)
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def extract_price_from_wealth(result, price_keys=("price", "last", "close", "current")):
    """Extract a price from WEALTH's nested response structure.
    WEALTH wraps data as: result.content[0].text = JSON string with
    result.snapshot.ticker.price structure."""
    data = parse_json(result)
    if not data:
        return None
    # Navigate WEALTH's nested structure
    snapshot = data.get("result", {}).get("snapshot", data.get("snapshot", {}))
    ticker = snapshot.get("ticker", {})
    # Try ticker first (WEALTH commodity format)
    for key in price_keys:
        val = ticker.get(key)
        if isinstance(val, (int, float)):
            return val
    # Try snapshot level
    for key in price_keys:
        val = snapshot.get(key)
        if isinstance(val, (int, float)):
            return val
    # Try top-level
    for key in price_keys:
        val = data.get(key)
        if isinstance(val, (int, float)):
            return val
    return None


def extract_price_evidence_from_wealth(result, price_keys=("price", "last", "close", "current")):
    """Return a price TOGETHER WITH the moment it describes.

    WHY (2026-12-13): WEALTH already carries snapshot.ticker.timestamp and the
    staleness class, but the old extractor dropped both and returned a bare number.
    A bare number cannot say WHICH moment it describes, so a price fetched during
    verification could be scored against a resolution window that had already closed.
    """
    data = parse_json(result)
    if not data:
        return None
    snapshot = data.get("result", {}).get("snapshot", data.get("snapshot", {}))
    ticker = snapshot.get("ticker", {})
    price = None
    for key in price_keys:
        val = ticker.get(key)
        if isinstance(val, (int, float)):
            price = val
            break
    if price is None:
        for key in price_keys:
            val = snapshot.get(key)
            if isinstance(val, (int, float)):
                price = val
                break
    if price is None:
        for key in price_keys:
            val = data.get(key)
            if isinstance(val, (int, float)):
                price = val
                break
    if price is None:
        return None
    freshness = data.get("_freshness") or (data.get("result") or {}).get("_freshness") or {}
    return {
        "price": price,
        "observed_at": ticker.get("timestamp") or snapshot.get("timestamp") or data.get("timestamp"),
        "instrument": ticker.get("symbol"),
        "staleness_class": freshness.get("staleness_class"),
        "cache_age_seconds": freshness.get("cache_age_seconds"),
        "evidence_class": "LIVE_FETCH",
    }


def _resolution_window(prediction):
    """The resolution window a price observation must fall into, as (start, end).

    CHRON stores the moment a prediction became due as `verify_at` (verified live
    2026-12-13 on pred-5004749ee139 / pred-a1210fe9e53c / pred-xau-001-up4250).
    Newer `chron_price_predictions` rows also carry `check_window_max`, which widens
    the tolerance for multi-session claims. If no due moment exists, the window is
    None and the verifier must fail closed — a price with no declared window cannot
    be shown to belong to it.
    """
    due = None
    for key in ("verify_at", "resolves", "resolve_at", "resolution_at", "resolves_at"):
        if prediction.get(key):
            due = prediction.get(key)
            break
    if not due:
        return None
    try:
        start = datetime.fromisoformat(str(due).replace("Z", "+00:00"))
    except Exception:
        return None
    hours = 24.0
    if prediction.get("check_window_max"):
        try:
            hours = float(prediction.get("check_window_max"))
        except Exception:
            hours = 24.0
    return start, start + timedelta(hours=hours)


def _observed_in_window(observed_at, window):
    """True when the observation timestamp falls inside the declared window."""
    if not observed_at or not window:
        return False
    try:
        obs = datetime.fromisoformat(str(observed_at).replace("Z", "+00:00"))
    except Exception:
        return False
    start, end = window
    return start <= obs <= end


HUMAN_QUEUE = "/root/chron/data/human_verify_queue.jsonl"


def _queue_human_verification(pred, pid, claim):
    """Give the human-witness backlog a durable queue with an age and an ask.

    WHY (2026-11-30): the skip branch already escalated to verify_log.txt, but
    nothing reads that file, so 205 of 207 ACTIVE predictions (HUMAN_WITNESS /
    arif-audience, minted legitimately by bind-before-attention) aged in silence
    from 2026-09-23 while the promoter waited for decisive outcomes it could
    never see. A skip is not an escalation unless something consumes it.
    Idempotent by prediction_id so a daily run does not duplicate rows.
    """
    try:
        seen = set()
        try:
            with open(HUMAN_QUEUE) as fh:
                for line in fh:
                    line = line.strip()
                    if line:
                        try:
                            seen.add(json.loads(line).get("prediction_id"))
                        except Exception:
                            pass
        except FileNotFoundError:
            pass
        if pid in seen:
            return
        now = datetime.now(MYT)
        verify_at = pred.get("verify_at") or ""
        age_days = None
        try:
            age_days = (now - datetime.fromisoformat(str(verify_at))).days
        except Exception:
            pass
        record = {
            "prediction_id": pid,
            "claim": claim,
            "verify_at": verify_at,
            "age_days": age_days,
            "binding": pred.get("binding") or "NO_MACHINE_PROBE",
            "evidence_ask": pred.get("verifier_method") or pred.get("success_rule") or "",
            "queued_at": now.isoformat(),
            "closer": "agent_follow_up",
        }
        with open(HUMAN_QUEUE, "a") as fh:
            fh.write(json.dumps(record, default=str) + "\n")
    except Exception:
        pass


def log_entry(entry):
    """Append to verification log."""
    entry["logged_at"] = datetime.now(MYT).isoformat()
    with open(LOG_FILE, "a") as f:
        f.write(json.dumps(entry) + "\n")


# ── Verification methods ─────────────────────────────────────────────

def verify_ron95_price(prediction):
    """Check RON95 price from WEALTH fuel commodity data."""
    try:
        result = wealth_call("capital_market", {"mode": "commodity", "commodity": "fuel"})
        ev = extract_price_evidence_from_wealth(result)
        if ev is not None:
            price = ev["price"]
            threshold = prediction.get("threshold", 2.05)
            window = _resolution_window(prediction)
            if not _observed_in_window(ev.get("observed_at"), window):
                return None, ("point_in_time_unbound: observed_at=%s window=%s — no score written"
                              % (ev.get("observed_at"), window))
            LAST_EVIDENCE[prediction.get("prediction_id")] = ev
            return price <= threshold, (f"RON95=RM{price:.2f}/litre (threshold ≤ RM{threshold:.2f}) "
                                        f"[observed_at={ev.get('observed_at')} evidence_class={ev.get('evidence_class')}]")
        data = parse_json(result)
        return None, f"ron95_price_not_extracted: {json.dumps(data)[:400]}" if data else "wealth_commodity_no_data"
    except Exception as e:
        return None, f"wealth_error: {e}"


def verify_brent_range(prediction):
    """Check Brent crude from WEALTH commodity data."""
    try:
        result = wealth_call("capital_market", {"mode": "oil"})
        ev = extract_price_evidence_from_wealth(result)
        if ev is not None:
            price = ev["price"]
            low = prediction.get("threshold_low", 65)
            high = prediction.get("threshold_high", 75)
            window = _resolution_window(prediction)
            if not _observed_in_window(ev.get("observed_at"), window):
                return None, ("point_in_time_unbound: observed_at=%s window=%s — no score written"
                              % (ev.get("observed_at"), window))
            LAST_EVIDENCE[prediction.get("prediction_id")] = ev
            return low <= price <= high, (f"Brent=USD{price:.2f}/bbl (range USD{low}-{high}) "
                                          f"[observed_at={ev.get('observed_at')} evidence_class={ev.get('evidence_class')}]")
        data = parse_json(result)
        return None, f"brent_price_not_extracted: {json.dumps(data)[:400]}" if data else "wealth_commodity_no_data"
    except Exception as e:
        return None, f"wealth_error: {e}"


def verify_gdp(prediction):
    """GDP requires web check — flag for agent follow-up."""
    return None, "requires_web_check: DOSM advance GDP Q3"


def verify_ron95_subsidy(prediction):
    """Budget speech requires web check — flag for agent follow-up."""
    return None, "requires_web_check: budget speech transcript"


# ── Event → verifier mapping ─────────────────────────────────────────

LAST_EVIDENCE = {}

VERIFIERS = {
    "pred-5004749ee139": (verify_ron95_price, "fuel-price-window"),
    "pred-a1210fe9e53c": (verify_brent_range, "fuel-price-window"),
    "pred-6c2e5880d66b": (verify_gdp, "my-003-gdp-q3-2026"),
    "pred-fdb40342252b": (None, "budget-2027"),  # PETRONAS dividen — manual
    "pred-e3808eff19ee": (verify_ron95_subsidy, "budget-2027"),
}


# ── Main ─────────────────────────────────────────────────────────────

def main():
    now = datetime.now(MYT)
    print(f"CHRON verify_due.py — {now.strftime('%Y-%m-%d %H:%M MYT')}")

    # 1. Get predictions due
    due_data = parse_json(chron_call("chron_predictions_due", {}))
    if not due_data or due_data.get("count", 0) == 0:
        next_at = due_data.get("next_verify_at", "unknown") if due_data else "unknown"
        log_entry({"event": "check", "due_count": 0, "next_verify": next_at})
        print(f"No predictions due. Next verify: {next_at}")
        return

    predictions = due_data.get("due", [])
    print(f"Found {len(predictions)} predictions due")

    verified = skipped = errors = 0

    for pred in predictions:
        pid = pred.get("prediction_id", "unknown")
        claim = pred.get("claim", "")[:80]
        verifier_entry = VERIFIERS.get(pid)
        verifier_fn = verifier_entry[0] if verifier_entry else None

        if verifier_fn is None:
            _queue_human_verification(pred, pid, claim)
            log_entry({"event": "skip", "prediction_id": pid, "reason": "no_automated_verifier", "claim": claim})
            print(f"  SKIP {pid}: no automated verifier — needs agent follow-up")
            skipped += 1
            continue

        correct, observed = verifier_fn(pred)

        if correct is None:
            log_entry({"event": "error", "prediction_id": pid, "observed": observed})
            print(f"  ERROR {pid}: {observed}")
            errors += 1
            continue

        # Record verification
        vr = chron_call("chron_record_verification", {
            "prediction_id": pid,
            "observed_outcome": observed,
            "correct": correct,
        })
        vr_data = parse_json(vr)

        log_entry({
            "event": "verified", "prediction_id": pid,
            "correct": correct, "observed": observed, "chron_response": vr_data,
            "evidence": LAST_EVIDENCE.get(pid),
            "evidence_class": (LAST_EVIDENCE.get(pid) or {}).get("evidence_class"),
            "observed_at": (LAST_EVIDENCE.get(pid) or {}).get("observed_at"),
        })
        LAST_EVIDENCE.pop(pid, None)
        print(f"  {'CORRECT' if correct else 'INCORRECT'} {pid}: {observed}")
        verified += 1

    # If no automated verifiers could fire, log for agent follow-up
    if verified == 0 and skipped > 0:
        log_entry({
            "event": "agent_followup_needed",
            "prediction_ids": [p.get("prediction_id") for p in predictions],
            "reason": "all_verifiers_missing_or_manual",
        })

    log_entry({"event": "run_complete", "verified": verified, "skipped": skipped, "errors": errors})
    print(f"\nDone: {verified} verified, {skipped} skipped, {errors} errors")


if __name__ == "__main__":
    main()
