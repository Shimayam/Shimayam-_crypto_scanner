"""Walk-forward validation plus isolated shadow evaluation for Shimayam Scanner V4.9.1.

Uses only completed candles. Signals are evaluated at the close of each 15m
bar with 1H/4H candles that had already closed at that moment. Results are
gross price-R outcomes (fees, funding and slippage are not included).
"""
import csv
import json
import time
from datetime import datetime, timezone, timedelta

import requests

import Scanner_V4_6 as scanner

BASE = "https://www.okx.com"
BAR_MS = {"15m": 15 * 60 * 1000, "1H": 60 * 60 * 1000, "4H": 4 * 60 * 60 * 1000}
MARKETS_TO_TEST = 8
HISTORY_LIMITS = {"15m": 1700, "1H": 300, "4H": 300}
SIGNAL_WINDOW_DAYS = 7
MATURITY_LAG_DAYS = 7
ENTRY_TIMEOUT_HOURS = 24
MAX_HOLD_DAYS = 7
REQUEST_TIMEOUT = 20
MIN_SCORE = scanner.MINIMUM_SCORE
TRADE_FILE = "historical_backtest_trades.csv"
SHADOW_TRADE_FILE = "shadow_backtest_trades.csv"
SUMMARY_FILE = "historical_backtest_summary.json"

def fetch_history(symbol, bar):
    rows_by_time = {}
    cursor = None
    oldest_seen = None
    history_limit = HISTORY_LIMITS[bar]
    for _ in range((history_limit + 99) // 100):
        params = {"instId": symbol, "bar": bar, "limit": "100"}
        if cursor is not None:
            params["after"] = str(cursor)
        response = requests.get(
            BASE + "/api/v5/market/history-candles",
            params=params,
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        payload = response.json()
        if str(payload.get("code")) != "0":
            raise RuntimeError(payload.get("msg", "OKX history-candles error"))
        page = [
            row for row in payload.get("data", [])
            if len(row) >= 9 and str(row[8]) == "1"
        ]
        if not page:
            break
        page.sort(key=lambda row: int(row[0]))
        for row in page:
            stamp = int(row[0])
            rows_by_time[stamp] = {
                "time": stamp,
                "open": float(row[1]),
                "high": float(row[2]),
                "low": float(row[3]),
                "close": float(row[4]),
                "volume": float(row[7]),
            }
        page_oldest = min(int(row[0]) for row in page)
        if oldest_seen is not None and page_oldest >= oldest_seen:
            break
        oldest_seen = page_oldest
        if len(rows_by_time) >= history_limit or page_oldest <= 0:
            break
        cursor = page_oldest
        time.sleep(0.15)
    candles = [rows_by_time[key] for key in sorted(rows_by_time)]
    return candles[-history_limit:]

def slice_asof(candles, bar, close_time_ms, limit=300):
    duration = BAR_MS[bar]
    eligible = [c for c in candles if c["time"] + duration <= close_time_ms]
    return eligible[-limit:]

def simulate_signal(signal, future_candles, signal_close_ms):
    direction = signal["direction"]
    entry_low = float(signal["entry_low"])
    entry_high = float(signal["entry_high"])
    entry_mid = (entry_low + entry_high) / 2.0
    stop = float(signal["stop_loss"])
    tp1 = float(signal["tp1"])
    tp2 = float(signal["tp2"])
    entry_deadline = signal_close_ms + ENTRY_TIMEOUT_HOURS * 60 * 60 * 1000
    expiry = signal_close_ms + MAX_HOLD_DAYS * 24 * 60 * 60 * 1000
    observed_rows = [c for c in future_candles if c["time"] <= expiry]
    observed_through_ms = max(
        (c["time"] + BAR_MS["15m"] for c in observed_rows),
        default=signal_close_ms,
    )
    entered = False
    tp1_seen = False
    entry_time = ""
    for candle in observed_rows:
        stamp = candle["time"]
        if stamp <= signal_close_ms:
            continue
        high, low = candle["high"], candle["low"]
        if not entered:
            if stamp > entry_deadline:
                return {"outcome": "NO_ENTRY", "r_multiple": None, "entry_time": ""}
            touched = low <= entry_high and high >= entry_low
            if not touched:
                continue
            entered = True
            entry_time = datetime.fromtimestamp(stamp / 1000, timezone.utc).isoformat()
            stop_hit = low <= stop if direction == "LONG" else high >= stop
            tp1_hit = high >= tp1 if direction == "LONG" else low <= tp1
            tp2_hit = high >= tp2 if direction == "LONG" else low <= tp2
            if stop_hit or tp1_hit or tp2_hit:
                return {"outcome": "AMBIGUOUS_ENTRY_CANDLE", "r_multiple": None, "entry_time": entry_time}
            continue
        stop_hit = low <= stop if direction == "LONG" else high >= stop
        tp1_hit = high >= tp1 if direction == "LONG" else low <= tp1
        tp2_hit = high >= tp2 if direction == "LONG" else low <= tp2
        if stop_hit and (tp1_hit or tp2_hit):
            return {"outcome": "AMBIGUOUS_STOP_TARGET_SAME_CANDLE", "r_multiple": None, "entry_time": entry_time}
        if stop_hit:
            if tp1_seen:
                return {"outcome": "STOP_AFTER_TP1_UNMODELED", "r_multiple": None, "entry_time": entry_time}
            return {"outcome": "STOP_BEFORE_TP1", "r_multiple": -1.0, "entry_time": entry_time}
        if tp2_hit:
            return {"outcome": "TP2", "r_multiple": 2.5, "entry_time": entry_time}
        if tp1_hit:
            tp1_seen = True
    if not entered:
        outcome = (
            "NO_ENTRY"
            if observed_through_ms >= entry_deadline
            else "RIGHT_CENSORED_ENTRY_WINDOW"
        )
        return {"outcome": outcome, "r_multiple": None, "entry_time": ""}
    if observed_through_ms < expiry:
        outcome = "RIGHT_CENSORED_TP1_ONLY" if tp1_seen else "RIGHT_CENSORED_OPEN_POSITION"
    else:
        outcome = "TP1_ONLY_AT_EXPIRY" if tp1_seen else "OPEN_AT_EXPIRY"
    return {"outcome": outcome, "r_multiple": None, "entry_time": entry_time}

def main():
    print("=" * 68)
    print("SHIMAYAM V4.9.1 WALK-FORWARD + SHADOW EVALUATION")
    print("Completed candles only | 15m signal | 1H/4H as-of alignment")
    print("Gross R only: fees, funding and slippage excluded")
    print("=" * 68)

    symbols = scanner.discover_markets()[:MARKETS_TO_TEST]
    if "BTC-USDT-SWAP" not in symbols:
        symbols.append("BTC-USDT-SWAP")
    print("MARKETS INCLUDING BTC:", len(symbols))

    histories = {}
    for symbol in symbols:
        histories[symbol] = {}
        for bar in ("15m", "1H", "4H"):
            candles = fetch_history(symbol, bar)
            histories[symbol][bar] = candles
            print("HISTORY", symbol, bar, len(candles))
            if len(candles) < 220:
                raise RuntimeError(f"Insufficient {bar} history for {symbol}: {len(candles)}")

    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    start_ms = now_ms - (SIGNAL_WINDOW_DAYS + MATURITY_LAG_DAYS) * 24 * 60 * 60 * 1000
    signal_end_ms = now_ms - MATURITY_LAG_DAYS * 24 * 60 * 60 * 1000
    trades = []
    shadow_trades = []
    last_signal_close = {}
    last_shadow_close = {}
    # Match the live workflow's 30-minute schedule and five-signal cap.
    scan_closes = sorted({
        candle["time"] + BAR_MS["15m"]
        for symbol in symbols if symbol != "BTC-USDT-SWAP"
        for candle in histories[symbol]["15m"]
        if candle["time"] >= start_ms
        and candle["time"] + BAR_MS["15m"] <= signal_end_ms
        and (candle["time"] + BAR_MS["15m"]) % (30 * 60 * 1000) == 0
    })
    for close_time in scan_closes:
        candidates = []
        for symbol in symbols:
            if symbol == "BTC-USDT-SWAP":
                continue
            if close_time - last_signal_close.get(symbol, 0) < 4 * BAR_MS["15m"]:
                continue
            bars15 = histories[symbol]["15m"]
            index = next(
                (i for i, candle in enumerate(bars15)
                 if candle["time"] + BAR_MS["15m"] == close_time),
                None,
            )
            if index is None:
                continue
            fifteen = bars15[max(0, index - 299):index + 1]
            one = slice_asof(histories[symbol]["1H"], "1H", close_time)
            four = slice_asof(histories[symbol]["4H"], "4H", close_time)
            btc_one = slice_asof(histories["BTC-USDT-SWAP"]["1H"], "1H", close_time)
            btc_four = slice_asof(histories["BTC-USDT-SWAP"]["4H"], "4H", close_time)
            if min(len(fifteen), len(one), len(four), len(btc_one), len(btc_four)) < 205:
                continue
            btc_bias = scanner.determine_btc_bias({
                ("BTC-USDT-SWAP", "1H"): btc_one,
                ("BTC-USDT-SWAP", "4H"): btc_four,
            })
            market_data = {
                (symbol, "15m"): fifteen,
                (symbol, "1H"): one,
                (symbol, "4H"): four,
            }
            signal, status, reason = scanner.evaluate_setup(
                symbol, market_data, btc_bias,
            )
            if status == "QUALIFIED" and signal and signal["score"] >= MIN_SCORE:
                candidates.append((signal, btc_bias, index))
            elif (
                reason.startswith("1H/4H strict trend alignment missing")
                and close_time - last_shadow_close.get(symbol, 0) >= 4 * BAR_MS["15m"]
            ):
                shadow, shadow_status, _ = scanner.evaluate_setup(
                    symbol, market_data, btc_bias, shadow_mode=True,
                )
                if shadow_status == "SHADOW" and shadow and shadow["score"] >= scanner.WATCHLIST_MIN_SCORE:
                    future_shadow = [
                        candle for candle in histories[symbol]["15m"][index + 1:]
                        if candle["time"] <= close_time + MAX_HOLD_DAYS * 86400000
                    ]
                    shadow_result = simulate_signal(shadow, future_shadow, close_time)
                    shadow_trades.append({
                        "symbol": symbol,
                        "direction": shadow["direction"],
                        "score": shadow["score"],
                        "signal_time": datetime.fromtimestamp(close_time / 1000, timezone.utc).isoformat(),
                        "entry_low": shadow["entry_low"],
                        "entry_high": shadow["entry_high"],
                        "stop_loss": shadow["stop_loss"],
                        "tp1": shadow["tp1"],
                        "tp2": shadow["tp2"],
                        "btc_bias": btc_bias,
                        "shadow_alignment": shadow["shadow_alignment"],
                        "outcome": shadow_result["outcome"],
                        "r_multiple": shadow_result["r_multiple"] if shadow_result["r_multiple"] is not None else "",
                        "entry_time": shadow_result["entry_time"],
                    })
                    last_shadow_close[symbol] = close_time
        candidates.sort(key=lambda item: item[0]["score"], reverse=True)
        for signal, btc_bias, index in candidates[:scanner.MAX_SIGNALS]:
            symbol = signal["symbol"]
            future = [
                candle for candle in histories[symbol]["15m"][index + 1:]
                if candle["time"] <= close_time + MAX_HOLD_DAYS * 86400000
            ]
            result = simulate_signal(signal, future, close_time)
            trades.append({
                "symbol": symbol,
                "direction": signal["direction"],
                "score": signal["score"],
                "signal_time": datetime.fromtimestamp(close_time / 1000, timezone.utc).isoformat(),
                "entry_low": signal["entry_low"],
                "entry_high": signal["entry_high"],
                "stop_loss": signal["stop_loss"],
                "tp1": signal["tp1"],
                "tp2": signal["tp2"],
                "btc_bias": btc_bias,
                "outcome": result["outcome"],
                "r_multiple": result["r_multiple"] if result["r_multiple"] is not None else "",
                "entry_time": result["entry_time"],
            })
            last_signal_close[symbol] = close_time
        if candidates:
            print("BACKTEST SCAN", datetime.fromtimestamp(close_time / 1000, timezone.utc).isoformat(),
                  "| candidates:", len(candidates), "| selected:", min(len(candidates), scanner.MAX_SIGNALS))
    fields = [
        "symbol", "direction", "score", "signal_time", "entry_low", "entry_high",
        "stop_loss", "tp1", "tp2", "btc_bias", "outcome", "r_multiple", "entry_time"
    ]
    with open(TRADE_FILE, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(trades)

    shadow_fields = [
        "symbol", "direction", "score", "signal_time", "entry_low", "entry_high",
        "stop_loss", "tp1", "tp2", "btc_bias", "shadow_alignment",
        "outcome", "r_multiple", "entry_time"
    ]
    with open(SHADOW_TRADE_FILE, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=shadow_fields)
        writer.writeheader()
        writer.writerows(shadow_trades)

    shadow_resolved = [
        t for t in shadow_trades
        if t["outcome"] in ("TP2", "STOP_BEFORE_TP1")
    ]
    shadow_wins = [t for t in shadow_resolved if t["outcome"] == "TP2"]
    shadow_losses = [t for t in shadow_resolved if t["outcome"] == "STOP_BEFORE_TP1"]
    shadow_profit_r = sum(float(t["r_multiple"]) for t in shadow_wins)
    shadow_loss_r = abs(sum(float(t["r_multiple"]) for t in shadow_losses))

    resolved = [t for t in trades if t["outcome"] in ("TP2", "STOP_BEFORE_TP1")]
    wins = [t for t in resolved if t["outcome"] == "TP2"]
    losses = [t for t in resolved if t["outcome"] == "STOP_BEFORE_TP1"]
    gross_profit_r = sum(float(t["r_multiple"]) for t in wins)
    gross_loss_r = abs(sum(float(t["r_multiple"]) for t in losses))
    summary = {
        "version": "4.9.1",
        "run_time_utc": datetime.now(timezone.utc).isoformat(),
        "markets_tested_excluding_btc": len(symbols) - 1,
        "signal_window_days": SIGNAL_WINDOW_DAYS,
        "maturity_lag_days": MATURITY_LAG_DAYS,
        "maximum_trade_observation_days": MAX_HOLD_DAYS,
        "qualified_signals": len(trades),
        "shadow_candidates": len(shadow_trades),
        "shadow_resolved_unambiguous_trades": len(shadow_resolved),
        "shadow_tp2_wins": len(shadow_wins),
        "shadow_stops_before_tp1": len(shadow_losses),
        "shadow_win_rate_percent_of_resolved": round(100 * len(shadow_wins) / len(shadow_resolved), 2) if shadow_resolved else None,
        "shadow_gross_profit_factor": round(shadow_profit_r / shadow_loss_r, 4) if shadow_loss_r else (None if not shadow_wins else "NO_LOSSES_IN_SAMPLE"),
        "shadow_gross_expectancy_r_per_resolved_trade": round(sum(float(t["r_multiple"]) for t in shadow_resolved) / len(shadow_resolved), 4) if shadow_resolved else None,
        "resolved_unambiguous_trades": len(resolved),
        "tp2_wins": len(wins),
        "stops_before_tp1": len(losses),
        "win_rate_percent_of_resolved": round(100 * len(wins) / len(resolved), 2) if resolved else None,
        "gross_profit_factor": round(gross_profit_r / gross_loss_r, 4) if gross_loss_r else (None if not wins else "NO_LOSSES_IN_SAMPLE"),
        "gross_expectancy_r_per_resolved_trade": round(sum(float(t["r_multiple"]) for t in resolved) / len(resolved), 4) if resolved else None,
        "no_entry": sum(t["outcome"] == "NO_ENTRY" for t in trades),
        "right_censored": sum(t["outcome"].startswith("RIGHT_CENSORED") for t in trades),
        "ambiguous": sum(t["outcome"].startswith("AMBIGUOUS") for t in trades),
        "tp1_only_or_open": sum(t["outcome"] in (
            "TP1_ONLY_AT_EXPIRY", "OPEN_AT_EXPIRY",
            "RIGHT_CENSORED_TP1_ONLY", "RIGHT_CENSORED_OPEN_POSITION"
        ) for t in trades),
        "stop_after_tp1_unmodeled": sum(t["outcome"] == "STOP_AFTER_TP1_UNMODELED" for t in trades),
        "assumptions": [
            "Signals evaluated at completed 15m candle close only.",
            "1H and 4H candles are included only after their close time; no future candle data is used.",
            "Entry is a hypothetical midpoint estimate after price touches the entry zone, not a confirmed executable fill.",
            "A same-candle entry/exit or stop/target collision is classified ambiguous.",
            "Only TP2 (+2.5R) and stop-before-TP1 (-1R) are included in resolved-trade win rate and expectancy.",
            "TP1 partial exits are not assigned a realized R because position-sizing and stop-management rules are not defined.",
            "Results are gross of trading fees, funding, spread and slippage.",
            "Universe uses the current top liquid OKX markets, creating survivorship/universe-selection bias.",
            "Signals are sampled from a seven-day window ending seven days before the run, so the full seven-day outcome window can mature.",
            "A 60-minute same-symbol cooldown prevents overlapping hypothetical positions.",
            "Current top-eight liquid markets are tested, not the complete historical top-50 universe.",
            "Shadow candidates require at least 2/3 core EMA conditions in the same direction on both 1H and 4H, plus all other existing entry, structure, risk and score checks.",
            "Shadow candidates are research-only, are not published, and are evaluated separately from strict live signals.",
            "Shadow and strict samples are not directly randomized or matched; candidate counts and outcomes are descriptive, not proof of improved profitability."

        ],
    }
    with open(SUMMARY_FILE, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print("BACKTEST SUMMARY:", json.dumps(summary, sort_keys=True))
    print("SHADOW BACKTEST CANDIDATES:", len(shadow_trades))
    print("SHADOW TRADE REPORT:", SHADOW_TRADE_FILE)
    print("TRADE REPORT:", TRADE_FILE)
    print("SUMMARY REPORT:", SUMMARY_FILE)

if __name__ == "__main__":
    main()
