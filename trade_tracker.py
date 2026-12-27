import csv
import json
import os
import time
import hashlib
from datetime import datetime, timezone, timedelta

import requests

STATE_DIR = "data"
STATE_FILE = os.path.join(STATE_DIR, "trade_state.json")
OUTCOMES_FILE = os.path.join(STATE_DIR, "trade_outcomes.csv")
SUMMARY_FILE = os.path.join(STATE_DIR, "performance_summary.csv")
API = "https://www.okx.com/api/v5/market/candles"
BAR = "15m"
ENTRY_TIMEOUT_HOURS = 24
MAX_TRACKING_DAYS = 7
REQUEST_TIMEOUT = 20

OUTCOME_FIELDS = [
    "signal_id", "symbol", "direction", "score", "signal_time",
    "entry_low", "entry_high", "entry_mid",
    "entry_time", "entry_price", "entry_price_basis", "stop_loss", "tp1", "tp2",
    "status", "tp1_time", "final_time", "final_result",
    "r_multiple", "resolution_note"
]

def utc_now():
    return datetime.now(timezone.utc)

def parse_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))

def candle_time(row):
    return datetime.fromtimestamp(int(row[0]) / 1000, timezone.utc)

def get_history(symbol, after_ms):
    # Walk backwards from the newest completed candles until the signal time.
    # OKX history-candles uses the 'after' cursor for older records.
    rows_by_time = {}
    cursor = None
    oldest_seen = None
    for _ in range(10):  # up to 1,000 candles; more than the 7-day tracking window
        params = {"instId": symbol, "bar": BAR, "limit": "100"}
        if cursor is not None:
            params["after"] = str(cursor)
        response = requests.get(
            "https://www.okx.com/api/v5/market/history-candles",
            params=params,
            timeout=REQUEST_TIMEOUT
        )
        response.raise_for_status()
        payload = response.json()
        if str(payload.get("code")) != "0":
            raise RuntimeError(payload.get("msg", "OKX history candles error"))
        page = [r for r in payload.get("data", []) if len(r) >= 9 and str(r[8]) == "1"]
        if not page:
            break
        page.sort(key=lambda r: int(r[0]))
        for row in page:
            stamp = int(row[0])
            if stamp >= after_ms:
                rows_by_time[stamp] = row
        page_oldest = min(int(r[0]) for r in page)
        if oldest_seen is not None and page_oldest >= oldest_seen:
            break
        oldest_seen = page_oldest
        if page_oldest <= after_ms:
            break
        cursor = page_oldest
        time.sleep(0.08)
    return [rows_by_time[k] for k in sorted(rows_by_time)]

def load_state():
    os.makedirs(STATE_DIR, exist_ok=True)
    if not os.path.exists(STATE_FILE):
        return {"signals": {}}
    with open(STATE_FILE, encoding="utf-8") as f:
        state = json.load(f)
    if not isinstance(state.get("signals"), dict):
        raise ValueError("Invalid tracker state format")
    return state

def save_state(state):
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, sort_keys=True)
    os.replace(tmp, STATE_FILE)

def signal_id(signal):
    raw = "|".join(str(signal.get(k, "")) for k in
                   ("symbol", "direction", "score", "entry_low", "entry_high",
                    "stop_loss", "tp1", "tp2"))
    return hashlib.sha256(raw.encode()).hexdigest()[:20]

def make_record(signal, now):
    sid = signal_id(signal)
    return {
        "signal_id": sid,
        "symbol": signal["symbol"],
        "direction": signal["direction"],
        "score": int(signal["score"]),
        "signal_time": now.isoformat(),
        "entry_low": float(signal["entry_low"]),
        "entry_high": float(signal["entry_high"]),
        "entry_mid": (float(signal["entry_low"]) + float(signal["entry_high"])) / 2,
        "stop_loss": float(signal["stop_loss"]),
        "tp1": float(signal["tp1"]),
        "tp2": float(signal["tp2"]),
        "status": "WAITING_ENTRY",
        "entry_time": "",
        "entry_price": "",
        "entry_price_basis": "",
        "tp1_time": "",
        "final_time": "",
        "final_result": "",
        "r_multiple": "",
        "resolution_note": ""
    }

def hit_levels(direction, high, low, stop, tp1, tp2):
    if direction == "LONG":
        return low <= stop, high >= tp1, high >= tp2
    return high >= stop, low <= tp1, low <= tp2

def process_record(record, rows, now):
    terminal = (
        "TP2", "STOP_BEFORE_TP1", "STOP_AFTER_TP1",
        "EXPIRED_NO_ENTRY", "EXPIRED_AFTER_ENTRY", "AMBIGUOUS"
    )
    if record["status"] in terminal:
        return

    signal_time = parse_time(record["signal_time"])
    entry_deadline = signal_time + timedelta(hours=ENTRY_TIMEOUT_HOURS)
    expiry = signal_time + timedelta(days=MAX_TRACKING_DAYS)

    for row in rows:
        ts = candle_time(row)
        if ts <= signal_time or ts > now:
            continue

        # On later runs, ignore candles at or before the recorded
        # hypothetical entry touch. They occurred before the position
        # was considered open and must never be scored as exits.
        if record["status"] != "WAITING_ENTRY" and record["entry_time"]:
            if ts <= parse_time(record["entry_time"]):
                continue

        high, low = float(row[2]), float(row[3])
        direction = record["direction"]

        if record["status"] == "WAITING_ENTRY":
            if ts > entry_deadline:
                record["status"] = "EXPIRED_NO_ENTRY"
                record["final_time"] = ts.isoformat()
                record["final_result"] = "NO_FILL"
                record["resolution_note"] = "Entry zone not reached within 24 hours"
                return

            touched_entry = (
                low <= record["entry_high"]
                and high >= record["entry_low"]
            )
            if not touched_entry:
                continue

            # A candle's OHLC cannot prove an executable fill or the
            # sequence in which entry, stop and targets were touched.
            # Record this only as a hypothetical zone touch.
            record["entry_time"] = ts.isoformat()
            record["entry_price"] = record["entry_mid"]
            record["entry_price_basis"] = "ZONE_MID_ESTIMATE_NOT_CONFIRMED_FILL"

            stop_hit, tp1_hit, tp2_hit = hit_levels(
                direction, high, low,
                record["stop_loss"], record["tp1"], record["tp2"]
            )
            if stop_hit or tp1_hit or tp2_hit:
                record["status"] = "AMBIGUOUS"
                record["final_time"] = ts.isoformat()
                record["final_result"] = "AMBIGUOUS"
                touched = []
                if stop_hit:
                    touched.append("stop")
                if tp1_hit:
                    touched.append("TP1")
                if tp2_hit:
                    touched.append("TP2")
                record["resolution_note"] = (
                    "Entry zone and " + "/".join(touched)
                    + " touched in the same 15m candle; fill and price sequence unknown"
                )
                return

            record["status"] = "OPEN"
            # Do not evaluate exit levels on the entry candle. OHLC
            # cannot establish whether those prices occurred before
            # or after the hypothetical entry.
            continue

        stop_hit, tp1_hit, tp2_hit = hit_levels(
            direction, high, low,
            record["stop_loss"], record["tp1"], record["tp2"]
        )
        if stop_hit and (tp1_hit or tp2_hit):
            record["status"] = "AMBIGUOUS"
            record["final_time"] = ts.isoformat()
            record["final_result"] = "AMBIGUOUS"
            record["resolution_note"] = (
                "Stop and target touched in same 15m candle; order unknown"
            )
            return

        if stop_hit:
            prior_tp1 = bool(record["tp1_time"])
            record["status"] = (
                "STOP_AFTER_TP1" if prior_tp1 else "STOP_BEFORE_TP1"
            )
            record["final_time"] = ts.isoformat()
            record["final_result"] = record["status"]
            record["r_multiple"] = (
                "NOT_CALCULATED" if prior_tp1 else "-1R"
            )
            if prior_tp1:
                record["resolution_note"] = (
                    "TP1 was reached before stop; realized R depends on "
                    "partial-exit and stop-management rules"
                )
            return

        if tp2_hit:
            if not record["tp1_time"]:
                record["tp1_time"] = ts.isoformat()
            record["status"] = "TP2"
            record["final_time"] = ts.isoformat()
            record["final_result"] = "TP2"
            record["r_multiple"] = "2.5R"
            return

        if tp1_hit and not record["tp1_time"]:
            record["tp1_time"] = ts.isoformat()
            record["status"] = "TP1_REACHED"

    if now >= expiry and record["status"] in (
        "WAITING_ENTRY", "OPEN", "TP1_REACHED"
    ):
        if record["status"] == "WAITING_ENTRY":
            record["status"] = "EXPIRED_NO_ENTRY"
            record["final_result"] = "NO_FILL"
        else:
            record["status"] = "EXPIRED_AFTER_ENTRY"
            record["final_result"] = "OPEN_AT_EXPIRY"
        record["final_time"] = now.isoformat()
        record["resolution_note"] = "Seven-day observation window ended"

def write_csv(path, fields, rows):
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp, path)

def summarize(records):
    completed = [r for r in records if r["status"] in
                 ("TP2", "STOP_BEFORE_TP1", "STOP_AFTER_TP1")]
    filled = [r for r in records if r["entry_time"]]
    def rate(n, d):
        return round(100 * n / d, 2) if d else 0.0
    rows = []
    for label, group in [("ALL", completed),
                         ("LONG", [r for r in completed if r["direction"] == "LONG"]),
                         ("SHORT", [r for r in completed if r["direction"] == "SHORT"]),
                         ("78-84", [r for r in completed if 78 <= r["score"] <= 84]),
                         ("85-89", [r for r in completed if 85 <= r["score"] <= 89]),
                         ("90-100", [r for r in completed if 90 <= r["score"] <= 100])]:
        wins = sum(r["status"] == "TP2" for r in group)
        rows.append({
            "segment": label,
            "signals_total": len(records) if label == "ALL" else "",
            "zone_touched_total": len(filled) if label == "ALL" else "",
            "resolved_trades": len(group),
            "tp2_count": wins,
            "stop_before_tp1": sum(r["status"] == "STOP_BEFORE_TP1" for r in group),
            "stop_after_tp1": sum(r["status"] == "STOP_AFTER_TP1" for r in group),
            "tp2_rate_of_resolved": rate(wins, len(group)),
            "entry_zone_touch_rate": rate(len(filled), len(records)) if label == "ALL" else ""
        })
    write_csv(SUMMARY_FILE, list(rows[0].keys()), rows)

def run_tracker(new_signals):
    now = utc_now()
    state = load_state()
    records = state["signals"]

    for signal in new_signals:
        sid = signal_id(signal)
        if sid not in records:
            records[sid] = make_record(signal, now)

    errors = []
    active_by_symbol = {}
    for record in records.values():
        if record["status"] in (
            "TP2", "STOP_BEFORE_TP1", "STOP_AFTER_TP1",
            "EXPIRED_NO_ENTRY", "EXPIRED_AFTER_ENTRY", "AMBIGUOUS"
        ):
            continue
        active_by_symbol.setdefault(record["symbol"], []).append(record)

    # Fetch one shared candle history per symbol, not one request per
    # signal. The earliest active signal determines the history window.
    for symbol, symbol_records in active_by_symbol.items():
        try:
            earliest_signal_ms = min(
                int(parse_time(r["signal_time"]).timestamp() * 1000)
                for r in symbol_records
            )
            rows = get_history(symbol, earliest_signal_ms)
            for record in symbol_records:
                process_record(record, rows, now)
            time.sleep(0.12)
        except Exception as exc:
            errors.append(f"{symbol}: {type(exc).__name__}: {exc}")

    save_state(state)
    ordered = sorted(records.values(), key=lambda x: x["signal_time"])
    write_csv(OUTCOMES_FILE, OUTCOME_FIELDS, ordered)
    summarize(ordered)
    print("TRACKER SIGNALS:", len(ordered))
    print("TRACKER ACTIVE:", sum(
        r["status"] in ("WAITING_ENTRY", "OPEN", "TP1_REACHED")
        for r in ordered
    ))
    print("TRACKER RESOLVED:", sum(
        r["status"] in ("TP2", "STOP_BEFORE_TP1", "STOP_AFTER_TP1")
        for r in ordered
    ))
    print("TRACKER AMBIGUOUS:", sum(
        r["status"] == "AMBIGUOUS" for r in ordered
    ))
    print("TRACKER SYMBOL HISTORY REQUESTS:", len(active_by_symbol))
    print("TRACKER DATA ERRORS:", len(errors))
    for error in errors:
        print("TRACKER WARNING:", error)

if __name__ == "__main__":
    run_tracker([])
