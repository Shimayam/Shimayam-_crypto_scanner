
import csv
import math
import os
import threading
import time

from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed

from trade_tracker import run_tracker

import requests


# ============================================================
#              SHIMAYAM CRYPTO SCANNER V4.9.1
#          ADVANCED MARKET STRUCTURE INTELLIGENCE
# ============================================================

VERSION = "4.9.1"

BASE_URLS = [
    "https://www.okx.com",
    "https://openapi.okx.com",
]

TOP_MARKETS = 50
MAX_SIGNALS = 5
MINIMUM_SCORE = 78

TIMEFRAMES = ["15m", "1H", "4H"]

CANDLE_LIMIT = 300
MINIMUM_CANDLES = 205

MAX_WORKERS = 3
REQUEST_TIMEOUT = 20
RETRIES = 2

STRUCTURE_LOOKBACK = 20

MAX_ENTRY_DISTANCE_ATR = 1.50
MAX_STOP_DISTANCE_ATR = 3.00

MIN_RR_TP1 = 1.50

CSV_FILE = "signals_history.csv"

thread_local = threading.local()


# ============================================================
#                    GENERAL UTILITIES
# ============================================================

def number(value, default=0.0):

    try:

        result = float(value)

        if math.isfinite(result):
            return result

        return default

    except (TypeError, ValueError):

        return default


def fmt_price(value, tick_size=None):

    if value is None:
        return "N/A"

    value = number(value, None)

    if value is None:
        return "N/A"

    if tick_size and tick_size > 0:

        decimals = max(
            0,
            min(12, int(math.ceil(-math.log10(tick_size))))
        )

        rounded = round(
            round(value / tick_size) * tick_size,
            decimals
        )

        return f"{rounded:.{decimals}f}"

    return f"{value:.10g}"


def get_session():

    if not hasattr(thread_local, "session"):

        session = requests.Session()

        session.headers.update({

            "User-Agent": f"ShimayamCryptoScanner/{VERSION}",

            "Accept": "application/json",

        })

        thread_local.session = session

    return thread_local.session


# ============================================================
#                    OKX API CONNECTION
# ============================================================

def okx_request(endpoint, params=None):

    session = get_session()

    last_error = "Unknown OKX API error"

    for base_url in BASE_URLS:

        url = base_url + endpoint

        for attempt in range(RETRIES + 1):

            try:

                response = session.get(
                    url,
                    params=params,
                    timeout=REQUEST_TIMEOUT,
                )

                response.raise_for_status()

                result = response.json()

                if str(result.get("code")) != "0":

                    raise RuntimeError(
                        result.get("msg", "OKX API error")
                    )

                return result

            except Exception as error:

                last_error = str(error)

                if attempt < RETRIES:

                    time.sleep(
                        1.0 * (attempt + 1)
                    )

    raise RuntimeError(last_error)


# ============================================================
#                    MARKET DISCOVERY
# ============================================================

def load_instrument_metadata():

    result = okx_request(
        "/api/v5/public/instruments",
        {"instType": "SWAP"},
    )

    metadata = {}

    for item in result.get("data", []):

        symbol = item.get("instId", "")

        if symbol.endswith("-USDT-SWAP"):

            metadata[symbol] = {

                "tick_size": number(
                    item.get("tickSz"), None
                ),

            }

    return metadata


def discover_markets():

    print("\nDISCOVERING OKX USDT PERPETUAL MARKETS")

    result = okx_request(
        "/api/v5/market/tickers",
        {"instType": "SWAP"},
    )

    markets = []

    for ticker in result.get("data", []):

        symbol = ticker.get("instId", "")

        if not symbol.endswith("-USDT-SWAP"):
            continue

        last_price = number(
            ticker.get("last")
        )

        base_volume = number(
            ticker.get("volCcy24h")
        )

        if last_price <= 0 or base_volume <= 0:
            continue

        # Estimate 24-hour USDT turnover.
        quote_turnover = (
            last_price * base_volume
        )

        markets.append({

            "symbol": symbol,

            "turnover": quote_turnover,

        })

    markets.sort(
        key=lambda item: item["turnover"],
        reverse=True
    )

    selected = markets[:TOP_MARKETS]

    print("ELIGIBLE MARKETS:", len(markets))

    print("SELECTED MARKETS:", len(selected))

    return [
        item["symbol"]
        for item in selected
    ]


# ============================================================
#                    CANDLE COLLECTION
# ============================================================

def fetch_candles(symbol, timeframe):

    result = okx_request(

        "/api/v5/market/candles",

        {

            "instId": symbol,

            "bar": timeframe,

            "limit": str(CANDLE_LIMIT),

        }

    )

    candles = []

    for row in result.get("data", []):

        if len(row) < 9:
            continue

        # Only use completed candles.
        if str(row[8]) != "1":
            continue

        candle = {

            "time": int(row[0]),

            "open": number(row[1]),

            "high": number(row[2]),

            "low": number(row[3]),

            "close": number(row[4]),

            "volume": number(row[7]),

        }

        if not all(

            math.isfinite(candle[key])

            for key in (
                "open",
                "high",
                "low",
                "close",
                "volume"
            )

        ):
            continue

        if (

            candle["open"] <= 0

            or candle["high"] <= 0

            or candle["low"] <= 0

            or candle["close"] <= 0

            or candle["volume"] < 0

            or candle["high"] < candle["low"]

            or candle["high"] < max(
                candle["open"],
                candle["close"]
            )

            or candle["low"] > min(
                candle["open"],
                candle["close"]
            )

        ):
            continue

        candles.append(candle)

    # Sort chronologically and remove duplicate timestamps.
    unique = {}

    for candle in candles:

        unique[candle["time"]] = candle

    candles = sorted(
        unique.values(),
        key=lambda item: item["time"]
    )

    if len(candles) < MINIMUM_CANDLES:

        raise RuntimeError(
            f"Insufficient completed candles: {len(candles)}"
        )

    return candles


# ============================================================
#                    TECHNICAL INDICATORS
# ============================================================

def ema_series(values, period):

    if len(values) < period:
        return []

    multiplier = 2.0 / (period + 1.0)

    current = sum(
        values[:period]
    ) / period

    output = (
        [None] * (period - 1)
        + [current]
    )

    for value in values[period:]:

        current = (

            value * multiplier

            + current * (1.0 - multiplier)

        )

        output.append(current)

    return output


def calculate_rsi(values, period=14):

    if len(values) <= period:
        return None

    changes = [

        values[i] - values[i - 1]

        for i in range(1, len(values))

    ]

    gains = [

        max(change, 0.0)

        for change in changes

    ]

    losses = [

        max(-change, 0.0)

        for change in changes

    ]

    average_gain = (
        sum(gains[:period]) / period
    )

    average_loss = (
        sum(losses[:period]) / period
    )

    for index in range(period, len(changes)):

        average_gain = (

            average_gain * (period - 1)

            + gains[index]

        ) / period

        average_loss = (

            average_loss * (period - 1)

            + losses[index]

        ) / period

    if average_loss == 0:
        return 100.0

    if average_gain == 0:
        return 0.0

    relative_strength = (
        average_gain / average_loss
    )

    return 100.0 - (
        100.0 / (1.0 + relative_strength)
    )


def calculate_macd(values):

    fast = ema_series(values, 12)

    slow = ema_series(values, 26)

    if not fast or not slow:
        return None, None

    macd_values = [

        fast[i] - slow[i]

        for i in range(len(values))

        if (
            fast[i] is not None
            and slow[i] is not None
        )

    ]

    signal_values = ema_series(
        macd_values,
        9
    )

    if not signal_values:
        return None, None

    return (
        macd_values[-1],
        signal_values[-1]
    )


def calculate_atr(candles, period=14):

    if len(candles) <= period:
        return None

    true_ranges = []

    for index in range(1, len(candles)):

        current = candles[index]

        previous = candles[index - 1]

        true_range = max(

            current["high"] - current["low"],

            abs(
                current["high"] - previous["close"]
            ),

            abs(
                current["low"] - previous["close"]
            ),

        )

        true_ranges.append(true_range)

    if len(true_ranges) < period:
        return None

    atr = (
        sum(true_ranges[:period]) / period
    )

    for true_range in true_ranges[period:]:

        atr = (

            atr * (period - 1)

            + true_range

        ) / period

    return atr


def classify_market_regime(efficiency_ratio, ema_separation_atr):
    """Classify price action without changing the hard trend qualification gate."""
    efficiency = max(0.0, min(1.0, number(efficiency_ratio)))
    separation = max(0.0, number(ema_separation_atr))
    if efficiency >= 0.35 and separation >= 0.15:
        return "TRENDING"
    if efficiency < 0.25 and separation < 0.15:
        return "RANGING"
    return "TRANSITIONAL"


def is_quality_liquidity_sweep(direction, candle, atr, raw_sweep=True):
    """Require meaningful rejection wick and close back through the swept level."""
    if not raw_sweep or atr <= 0:
        return False
    candle_range = candle["high"] - candle["low"]
    if candle_range <= 0:
        return False
    body = abs(candle["close"] - candle["open"])
    if direction == "LONG":
        wick = min(candle["open"], candle["close"]) - candle["low"]
        close_position = (candle["close"] - candle["low"]) / candle_range
        return close_position >= 0.60 and wick >= max(body * 0.50, candle_range * 0.15)
    wick = candle["high"] - max(candle["open"], candle["close"])
    close_position = (candle["close"] - candle["low"]) / candle_range
    return close_position <= 0.40 and wick >= max(body * 0.50, candle_range * 0.15)


# ============================================================
#                 ADVANCED MARKET STRUCTURE
# ============================================================

def analyze_timeframe(candles):

    if len(candles) < MINIMUM_CANDLES:
        return None

    closes = [
        item["close"]
        for item in candles
    ]

    highs = [
        item["high"]
        for item in candles
    ]

    lows = [
        item["low"]
        for item in candles
    ]

    volumes = [
        item["volume"]
        for item in candles
    ]

    ema20 = ema_series(closes, 20)

    ema50 = ema_series(closes, 50)

    ema200 = ema_series(closes, 200)

    if not ema20 or not ema50 or not ema200:
        return None

    rsi = calculate_rsi(closes)

    macd, macd_signal = calculate_macd(closes)

    atr = calculate_atr(candles)

    if any(

        value is None

        for value in (
            rsi,
            macd,
            macd_signal,
            atr
        )

    ):
        return None

    if atr <= 0:
        return None

    current = candles[-1]

    previous = candles[-2]

    price = current["close"]

    # Reference structure excludes the last two candles.
    # This avoids using the previous breakout candle
    # as part of its own breakout reference.

    reference_highs = highs[
        -(STRUCTURE_LOOKBACK + 2):-2
    ]

    reference_lows = lows[
        -(STRUCTURE_LOOKBACK + 2):-2
    ]

    if not reference_highs or not reference_lows:
        return None

    previous_high = max(reference_highs)

    previous_low = min(reference_lows)

    # Confirmed close-through structure breaks.
    bullish_bos = (

        previous["close"] <= previous_high

        and price > previous_high

    )

    bearish_bos = (

        previous["close"] >= previous_low

        and price < previous_low

    )

    # Wick through a reference level,
    # followed by a close back inside.

    raw_bullish_sweep = (
        current["low"] < previous_low
        and price > previous_low
        and not bullish_bos
    )

    raw_bearish_sweep = (
        current["high"] > previous_high
        and price < previous_high
        and not bearish_bos
    )

    # Reject weak wick-throughs that do not show a convincing close
    # back inside the prior liquidity range.
    bullish_sweep = is_quality_liquidity_sweep(
        "LONG", current, atr, raw_bullish_sweep
    )
    bearish_sweep = is_quality_liquidity_sweep(
        "SHORT", current, atr, raw_bearish_sweep
    )

    average_volume = (
        sum(volumes[-21:-1]) / 20
    )

    volume_ratio = (

        volumes[-1] / average_volume

        if average_volume > 0

        else 0.0

    )

    candle_body = (
        current["close"] - current["open"]
    )

    bullish_candle = (

        candle_body > 0

        and candle_body >= atr * 0.25

    )

    bearish_candle = (

        candle_body < 0

        and abs(candle_body) >= atr * 0.25

    )

    current_ema20 = ema20[-1]

    current_ema50 = ema50[-1]

    current_ema200 = ema200[-1]

    bullish_trend = (

        price > current_ema20

        and current_ema20 > current_ema50

        and current_ema50 > current_ema200

    )

    bearish_trend = (

        price < current_ema20

        and current_ema20 < current_ema50

        and current_ema50 < current_ema200

    )

    # Separate the three structural EMA conditions from the EMA50 slope.
    bullish_core_alignment = sum((
        price > current_ema20,
        current_ema20 > current_ema50,
        current_ema50 > current_ema200,
    ))
    bearish_core_alignment = sum((
        price < current_ema20,
        current_ema20 < current_ema50,
        current_ema50 < current_ema200,
    ))
    bullish_slope = current_ema50 > ema50[-6]
    bearish_slope = current_ema50 < ema50[-6]
    bullish_alignment = bullish_core_alignment + int(bullish_slope)
    bearish_alignment = bearish_core_alignment + int(bearish_slope)

    recent_closes = closes[-21:]
    directional_path = sum(
        abs(recent_closes[i] - recent_closes[i - 1])
        for i in range(1, len(recent_closes))
    )
    efficiency_ratio = (
        abs(recent_closes[-1] - recent_closes[0]) / directional_path
        if directional_path > 0 else 0.0
    )
    ema_separation_atr = abs(current_ema20 - current_ema50) / atr
    market_regime = classify_market_regime(
        efficiency_ratio, ema_separation_atr
    )

    return {

        "price": price,

        "ema20": current_ema20,

        "ema50": current_ema50,

        "ema200": current_ema200,

        "rsi": rsi,

        "macd": macd,

        "macd_signal": macd_signal,

        "atr": atr,

        "previous_high": previous_high,

        "previous_low": previous_low,

        "bullish_bos": bullish_bos,

        "bearish_bos": bearish_bos,

        "bullish_sweep": bullish_sweep,

        "bearish_sweep": bearish_sweep,

        "volume_ratio": volume_ratio,

        "bullish_candle": bullish_candle,

        "bearish_candle": bearish_candle,

        "bullish_trend": bullish_trend,

        "bearish_trend": bearish_trend,

        "bullish_alignment": bullish_alignment,

        "bearish_alignment": bearish_alignment,

        "bullish_core_alignment": bullish_core_alignment,

        "bearish_core_alignment": bearish_core_alignment,

        "bullish_slope": bullish_slope,

        "bearish_slope": bearish_slope,

        "efficiency_ratio": efficiency_ratio,

        "ema_separation_atr": ema_separation_atr,

        "market_regime": market_regime,

    }


# ============================================================
#                    BITCOIN MARKET FILTER
# ============================================================

def determine_btc_bias(data):

    one_hour = data.get(
        ("BTC-USDT-SWAP", "1H")
    )

    four_hour = data.get(
        ("BTC-USDT-SWAP", "4H")
    )

    if not one_hour or not four_hour:
        return "UNKNOWN"

    one = analyze_timeframe(one_hour)

    four = analyze_timeframe(four_hour)

    if not one or not four:
        return "UNKNOWN"

    if (

        one["bullish_trend"]

        and four["bullish_trend"]

    ):
        return "BULLISH"

    if (

        one["bearish_trend"]

        and four["bearish_trend"]

    ):
        return "BEARISH"

    return "NEUTRAL"


# ============================================================
#                    SIGNAL SCORING
# ============================================================

def calculate_score(
    direction,
    entry,
    one_hour,
    four_hour,
    btc_bias
):

    score = 0

    if direction == "LONG":

        score += (
            10 if entry["ema20"] > entry["ema50"] else 0
        )

        score += (
            10 if entry["ema50"] > entry["ema200"] else 0
        )

        score += (
            8 if 50 <= entry["rsi"] <= 68 else 0
        )

        score += (
            10 if entry["macd"] > entry["macd_signal"] else 0
        )

        if (
            entry["bullish_bos"]
            or entry["bullish_sweep"]
        ):
            score += 12

        score += (
            8 if entry["volume_ratio"] >= 1.2 else 0
        )

        score += (
            5 if entry["bullish_candle"] else 0
        )

        score += (
            8 if one_hour["bullish_trend"] else 0
        )

        score += (
            8 if four_hour["bullish_trend"] else 0
        )

        if btc_bias == "BULLISH":
            score += 9

        elif btc_bias == "NEUTRAL":
            score += 4

        elif btc_bias == "UNKNOWN":
            score += 2

        elif btc_bias == "BEARISH":
            score -= 8

    else:

        score += (
            10 if entry["ema20"] < entry["ema50"] else 0
        )

        score += (
            10 if entry["ema50"] < entry["ema200"] else 0
        )

        score += (
            8 if 32 <= entry["rsi"] <= 50 else 0
        )

        score += (
            10 if entry["macd"] < entry["macd_signal"] else 0
        )

        if (
            entry["bearish_bos"]
            or entry["bearish_sweep"]
        ):
            score += 12

        score += (
            8 if entry["volume_ratio"] >= 1.2 else 0
        )

        score += (
            5 if entry["bearish_candle"] else 0
        )

        score += (
            8 if one_hour["bearish_trend"] else 0
        )

        score += (
            8 if four_hour["bearish_trend"] else 0
        )

        if btc_bias == "BEARISH":
            score += 9

        elif btc_bias == "NEUTRAL":
            score += 4

        elif btc_bias == "UNKNOWN":
            score += 2

        elif btc_bias == "BULLISH":
            score -= 8

    # Regime-aware scoring adjusts ranking, not eligibility.
    if entry.get("market_regime") == "TRENDING":
        score += 4
    elif entry.get("market_regime") == "TRANSITIONAL":
        score += 1
    elif entry.get("market_regime") == "RANGING":
        score -= 4

    if direction == "LONG":
        score += 2 * int(one_hour.get("bullish_slope", False))
        score += 2 * int(four_hour.get("bullish_slope", False))
    else:
        score += 2 * int(one_hour.get("bearish_slope", False))
        score += 2 * int(four_hour.get("bearish_slope", False))

    return max(
        0,
        min(score, 100)
    )


# ============================================================
#                    ENTRY AND RISK MANAGEMENT
# ============================================================

def calculate_trade_levels(direction, entry):

    price = entry["price"]

    atr = entry["atr"]

    if direction == "LONG":

        if entry["bullish_bos"]:

            reference = entry["previous_high"]

        elif entry["bullish_sweep"]:

            reference = entry["previous_low"]

        else:

            return None

        if (
            price - reference
            > MAX_ENTRY_DISTANCE_ATR * atr
        ):
            return None

        entry_low = reference - 0.05 * atr

        entry_high = reference + 0.15 * atr

        entry_mid = (
            entry_low + entry_high
        ) / 2

        structural_stop = (
            entry["previous_low"] - 0.10 * atr
        )

        volatility_stop = (
            entry_low - 0.80 * atr
        )

        stop_loss = min(
            structural_stop,
            volatility_stop
        )

        risk = entry_mid - stop_loss

        if (
            risk <= 0
            or risk > MAX_STOP_DISTANCE_ATR * atr
        ):
            return None

        tp1 = entry_mid + risk * 1.5

        tp2 = entry_mid + risk * 2.5

    else:

        if entry["bearish_bos"]:

            reference = entry["previous_low"]

        elif entry["bearish_sweep"]:

            reference = entry["previous_high"]

        else:

            return None

        if (
            reference - price
            > MAX_ENTRY_DISTANCE_ATR * atr
        ):
            return None

        entry_low = reference - 0.15 * atr

        entry_high = reference + 0.05 * atr

        entry_mid = (
            entry_low + entry_high
        ) / 2

        structural_stop = (
            entry["previous_high"] + 0.10 * atr
        )

        volatility_stop = (
            entry_high + 0.80 * atr
        )

        stop_loss = max(
            structural_stop,
            volatility_stop
        )

        risk = stop_loss - entry_mid

        if (
            risk <= 0
            or risk > MAX_STOP_DISTANCE_ATR * atr
        ):
            return None

        tp1 = entry_mid - risk * 1.5

        tp2 = entry_mid - risk * 2.5

    if not all(

        math.isfinite(value) and value > 0

        for value in (
            entry_low,
            entry_high,
            stop_loss,
            tp1,
            tp2
        )

    ):
        return None

    if entry_low >= entry_high:
        return None

    if direction == "LONG":

        if not (
            stop_loss < entry_mid < tp1 < tp2
        ):
            return None

    else:

        if not (
            tp2 < tp1 < entry_mid < stop_loss
        ):
            return None

    actual_rr = (

        abs(tp1 - entry_mid)

        / abs(entry_mid - stop_loss)

    )

    if actual_rr < MIN_RR_TP1:
        return None

    return {

        "entry_low": entry_low,

        "entry_high": entry_high,

        "entry_mid": entry_mid,

        "stop_loss": stop_loss,

        "tp1": tp1,

        "tp2": tp2,

        "reference": reference,

        "risk_percent": (

            abs(entry_mid - stop_loss)
            / entry_mid

        ) * 100,

        "rr_tp1": actual_rr,

    }


# ============================================================
#             SIGNAL EVALUATION AND DIAGNOSTICS
# ============================================================

WATCHLIST_MIN_SCORE = 65


def shadow_alignment_direction(one, four):
    """Return a research-only direction when both HTFs have >=2/3 core EMA conditions."""
    if one["bullish_core_alignment"] >= 2 and four["bullish_core_alignment"] >= 2:
        return "LONG"
    if one["bearish_core_alignment"] >= 2 and four["bearish_core_alignment"] >= 2:
        return "SHORT"
    return None


def evaluate_setup(symbol, data, btc_bias, shadow_mode=False):

    fifteen = data.get((symbol, "15m"))
    one_hour = data.get((symbol, "1H"))
    four_hour = data.get((symbol, "4H"))

    if not fifteen or not one_hour or not four_hour:
        return None, "REJECTED", "Missing timeframe data"

    entry = analyze_timeframe(fifteen)
    one = analyze_timeframe(one_hour)
    four = analyze_timeframe(four_hour)

    if not entry or not one or not four:
        return None, "REJECTED", "Indicator calculation unavailable"

    if one["bullish_trend"] and four["bullish_trend"]:
        direction = "LONG"
        if not (entry["bullish_bos"] or entry["bullish_sweep"]):
            return None, "REJECTED", "No 15m bullish BOS or liquidity sweep"
        if entry["rsi"] > 72:
            return None, "REJECTED", "Long setup overbought (RSI > 72)"
        if not (entry["bullish_candle"] or entry["bullish_sweep"]):
            return None, "REJECTED", "No bullish candle confirmation"
    elif one["bearish_trend"] and four["bearish_trend"]:
        direction = "SHORT"
        if not (entry["bearish_bos"] or entry["bearish_sweep"]):
            return None, "REJECTED", "No 15m bearish BOS or liquidity sweep"
        if entry["rsi"] < 28:
            return None, "REJECTED", "Short setup oversold (RSI < 28)"
        if not (entry["bearish_candle"] or entry["bearish_sweep"]):
            return None, "REJECTED", "No bearish candle confirmation"
    else:
        shadow_direction = shadow_alignment_direction(one, four) if shadow_mode else None
        if shadow_direction:
            direction = shadow_direction
        else:
            return None, "REJECTED", (
                "1H/4H strict trend alignment missing | "
                f"1H core bull {one['bullish_core_alignment']}/3 "
                f"bear {one['bearish_core_alignment']}/3 "
                f"(slope +{int(one['bullish_slope'])}/-{int(one['bearish_slope'])}) | "
                f"4H core bull {four['bullish_core_alignment']}/3 "
                f"bear {four['bearish_core_alignment']}/3 "
                f"(slope +{int(four['bullish_slope'])}/-{int(four['bearish_slope'])}) | "
                f"15m regime {entry['market_regime']} "
                f"(ER {entry['efficiency_ratio']:.2f}, "
                f"EMA gap {entry['ema_separation_atr']:.2f} ATR)"
            )

    score = calculate_score(direction, entry, one, four, btc_bias)

    levels = calculate_trade_levels(direction, entry)
    if not levels:
        return None, "REJECTED", "Entry/stop geometry failed risk validation"

    zone_distance = min(
        abs(entry["price"] - levels["entry_low"]),
        abs(entry["price"] - levels["entry_high"])
    )
    if zone_distance > MAX_ENTRY_DISTANCE_ATR * entry["atr"]:
        return None, "REJECTED", "Current price too far from entry zone"

    signal = {
        "symbol": symbol,
        "direction": direction,
        "score": score,
        "price": entry["price"],
        "entry_low": levels["entry_low"],
        "entry_high": levels["entry_high"],
        "stop_loss": levels["stop_loss"],
        "tp1": levels["tp1"],
        "tp2": levels["tp2"],
        "rsi": entry["rsi"],
        "volume_ratio": entry["volume_ratio"],
        "risk_percent": levels["risk_percent"],
        "rr_tp1": levels["rr_tp1"],
        "structure": (
            "BOS"
            if (
                entry["bullish_bos"]
                or entry["bearish_bos"]
            )
            else "LIQUIDITY SWEEP"
        ),
        "btc_bias": btc_bias,
    }

    if shadow_mode:
        signal["shadow_only"] = True
        signal["shadow_alignment"] = "2_OF_3_CORE_EMA_BOTH_HTFS"
        return signal, "SHADOW", "Research-only relaxed EMA alignment; not publishable"

    if score >= MINIMUM_SCORE:
        return signal, "QUALIFIED", "Passed all filters"

    if score >= WATCHLIST_MIN_SCORE:
        return signal, "WATCHLIST", (
            f"Score {score} is below publication threshold {MINIMUM_SCORE}"
        )

    return None, "REJECTED", (
        f"Quality score {score} is below watchlist threshold {WATCHLIST_MIN_SCORE}"
    )


# ============================================================
#                    CSV SIGNAL HISTORY
# ============================================================

def save_signals(signals):

    fields = [

        "timestamp",

        "symbol",

        "direction",

        "score",

        "price",

        "entry_low",

        "entry_high",

        "stop_loss",

        "tp1",

        "tp2",

        "rsi",

        "volume_ratio",

        "risk_percent",

        "rr_tp1",

        "structure",

        "btc_bias",

    ]

    file_exists = (

        os.path.exists(CSV_FILE)

        and os.path.getsize(CSV_FILE) > 0

    )

    with open(

        CSV_FILE,

        "a",

        newline="",

        encoding="utf-8"

    ) as file:

        writer = csv.DictWriter(

            file,

            fieldnames=fields

        )

        if not file_exists:

            writer.writeheader()

        timestamp = datetime.now(
            timezone.utc
        ).isoformat()

        for signal in signals:

            row = {

                key: signal.get(key)

                for key in fields

            }

            row["timestamp"] = timestamp

            writer.writerow(row)


def save_watchlist(watchlist):

    fields = [
        "timestamp", "symbol", "direction", "score", "price",
        "entry_low", "entry_high", "stop_loss", "tp1", "tp2",
        "rsi", "volume_ratio", "risk_percent", "rr_tp1",
        "structure", "btc_bias", "reason"
    ]

    with open("watchlist.csv", "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        timestamp = datetime.now(timezone.utc).isoformat()
        for item in watchlist:
            row = {key: item.get(key) for key in fields}
            row["timestamp"] = timestamp
            writer.writerow(row)


def save_diagnostics(rejection_counts):

    with open("scanner_diagnostics.csv", "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=["timestamp", "reason", "count"]
        )
        writer.writeheader()
        timestamp = datetime.now(timezone.utc).isoformat()
        for reason, count in sorted(
            rejection_counts.items(),
            key=lambda item: item[1],
            reverse=True
        ):
            writer.writerow({
                "timestamp": timestamp,
                "reason": reason,
                "count": count
            })


def save_alignment_audit(rows):
    fields = [
        "symbol", "btc_bias",
        "1h_bull_core", "1h_bear_core", "1h_bull_slope", "1h_bear_slope",
        "4h_bull_core", "4h_bear_core", "4h_bull_slope", "4h_bear_slope",
        "15m_regime", "15m_efficiency_ratio", "15m_ema_separation_atr",
        "rejection_reason",
    ]
    with open("alignment_audit.csv", "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

def save_shadow_signals(rows):
    """Save research-only candidates separately; never publish or track as live signals."""
    fields = [
        "scan_time_utc", "symbol", "direction", "score", "price",
        "entry_low", "entry_high", "stop_loss", "tp1", "tp2",
        "rsi", "volume_ratio", "btc_bias", "structure",
        "shadow_alignment", "strict_rejection_reason",
    ]
    with open("shadow_signals.csv", "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    print("SHADOW CANDIDATES SAVED:", len(rows))


# ============================================================
#                    MAIN SCANNER
# ============================================================

def main():

    print("=" * 72)

    print("                 SHIMAYAM CRYPTO SCANNER")

    print("                              V4.9.1")

    print("=" * 72)

    print("EXCHANGE: OKX")

    print("MARKETS: TOP 50 USDT PERPETUAL")

    print("TIMEFRAMES: 15M | 1H | 4H")

    print("INDICATORS: RSI | MACD | EMA | WILDER ATR")

    print("STRUCTURE: IMPROVED BOS | LIQUIDITY SWEEPS")

    print("FILTERS: BTC BIAS | VOLUME | OVEREXTENSION")

    print("RISK: VALIDATED SL | 1.5R / 2.5R TARGETS")

    print("MINIMUM QUALITY SCORE:", MINIMUM_SCORE)

    print(
        "SCAN TIME:",
        datetime.now(timezone.utc).isoformat()
    )

    # --------------------------------------------------------
    # INITIALIZATION
    # --------------------------------------------------------

    try:

        metadata = load_instrument_metadata()

        symbols = discover_markets()

    except Exception as error:

        print("\nINITIALIZATION FAILED:", error)

        return

    if not symbols:

        print("\nNO ELIGIBLE MARKETS FOUND.")

        return

    all_symbols = list(symbols)

    # BTC must always be included for market-bias analysis.
    if "BTC-USDT-SWAP" not in all_symbols:

        all_symbols.append("BTC-USDT-SWAP")

    tasks = [

        (symbol, timeframe)

        for symbol in all_symbols

        for timeframe in TIMEFRAMES

    ]

    data = {}

    failures = []

    print("\nCOLLECTING MULTI-TIMEFRAME DATA")

    print("TOTAL CANDLE REQUESTS:", len(tasks))

    completed = 0

    # --------------------------------------------------------
    # PARALLEL DATA COLLECTION
    # --------------------------------------------------------

    with ThreadPoolExecutor(

        max_workers=MAX_WORKERS

    ) as executor:

        future_map = {

            executor.submit(

                fetch_candles,

                symbol,

                timeframe

            ): (symbol, timeframe)

            for symbol, timeframe in tasks

        }

        for future in as_completed(future_map):

            symbol, timeframe = future_map[future]

            completed += 1

            try:

                data[(symbol, timeframe)] = future.result()

            except Exception as error:

                failures.append(

                    (symbol, timeframe, str(error))

                )

            if (

                completed % 10 == 0

                or completed == len(tasks)

            ):

                print(

                    f"PROCESSED: {completed}/{len(tasks)}"

                )

    # --------------------------------------------------------
    # COLLECTION SUMMARY
    # --------------------------------------------------------

    print("\nDATA COLLECTION COMPLETE")

    print("SUCCESSFUL:", len(data))

    print("FAILED:", len(failures))

    if failures:

        print("\nFAILED MARKET DIAGNOSTICS")

        for symbol, timeframe, error in failures:

            print(

                f"{symbol} | {timeframe} | {error}"

            )

    # --------------------------------------------------------
    # BTC MARKET BIAS
    # --------------------------------------------------------

    btc_bias = determine_btc_bias(data)

    print("\nBTC MARKET BIAS:", btc_bias)

    # --------------------------------------------------------
    # SIGNAL ANALYSIS
    # --------------------------------------------------------

    print("\nANALYSING QUALIFIED OPPORTUNITIES")

    signals = []
    watchlist = []
    rejection_counts = {}
    alignment_audit = []
    shadow_signals = []

    for symbol in symbols:
        try:
            signal, status, reason = evaluate_setup(
                symbol,
                data,
                btc_bias
            )

            if status == "QUALIFIED" and signal:
                signals.append(signal)
            elif status == "WATCHLIST" and signal:
                signal["reason"] = reason
                watchlist.append(signal)
            else:
                rejection_counts[reason] = (
                    rejection_counts.get(reason, 0) + 1
                )
                if reason.startswith("1H/4H strict trend alignment missing"):
                    shadow_signal, shadow_status, shadow_reason = evaluate_setup(
                        symbol, data, btc_bias, shadow_mode=True
                    )
                    if shadow_status == "SHADOW" and shadow_signal and shadow_signal["score"] >= WATCHLIST_MIN_SCORE:
                        shadow_signal["shadow_reason"] = shadow_reason
                        shadow_signal["strict_rejection_reason"] = reason
                        shadow_signal["scan_time_utc"] = datetime.now(timezone.utc).isoformat()
                        shadow_signals.append(shadow_signal)
                    one_a = analyze_timeframe(data.get((symbol, "1H"), []))
                    four_a = analyze_timeframe(data.get((symbol, "4H"), []))
                    fifteen_a = analyze_timeframe(data.get((symbol, "15m"), []))
                    if one_a and four_a and fifteen_a:
                        alignment_audit.append({
                            "symbol": symbol,
                            "btc_bias": btc_bias,
                            "1h_bull_core": one_a["bullish_core_alignment"],
                            "1h_bear_core": one_a["bearish_core_alignment"],
                            "1h_bull_slope": one_a["bullish_slope"],
                            "1h_bear_slope": one_a["bearish_slope"],
                            "4h_bull_core": four_a["bullish_core_alignment"],
                            "4h_bear_core": four_a["bearish_core_alignment"],
                            "4h_bull_slope": four_a["bullish_slope"],
                            "4h_bear_slope": four_a["bearish_slope"],
                            "15m_regime": fifteen_a["market_regime"],
                            "15m_efficiency_ratio": round(fifteen_a["efficiency_ratio"], 4),
                            "15m_ema_separation_atr": round(fifteen_a["ema_separation_atr"], 4),
                            "rejection_reason": reason,
                        })

        except Exception as error:
            reason = f"Analysis error: {type(error).__name__}"
            rejection_counts[reason] = (
                rejection_counts.get(reason, 0) + 1
            )
            print("SIGNAL ANALYSIS ERROR:", symbol, error)

    signals.sort(
        key=lambda item: item["score"],
        reverse=True
    )
    signals = signals[:MAX_SIGNALS]

    watchlist.sort(
        key=lambda item: item["score"],
        reverse=True
    )
    watchlist = watchlist[:10]

    print("\nREJECTION DIAGNOSTICS")
    if rejection_counts:
        for reason, count in sorted(
            rejection_counts.items(),
            key=lambda item: item[1],
            reverse=True
        ):
            print(f"{count:>3} | {reason}")
    else:
        print("No rejected setups recorded.")

    # --------------------------------------------------------
    # SIGNAL DISPLAY
    # --------------------------------------------------------

    print("\n" + "=" * 72)
    print("                  TOP QUALIFIED OPPORTUNITIES")
    print("=" * 72)

    if not signals:
        print("\nNO QUALIFIED SIGNALS AT THIS SCAN.")
    else:
        for index, signal in enumerate(signals, start=1):
            tick = metadata.get(signal["symbol"], {}).get("tick_size")
            print("\n" + "-" * 54)
            print(f"OPPORTUNITY #{index}: {signal['symbol']}")
            print("DIRECTION:", signal["direction"])
            print("QUALITY SCORE:", f"{signal['score']}/100")
            print("STRUCTURE:", signal["structure"])
            print("CURRENT PRICE:", fmt_price(signal["price"], tick))
            print(
                "ENTRY ZONE:",
                fmt_price(signal["entry_low"], tick),
                "-",
                fmt_price(signal["entry_high"], tick)
            )
            print("STOP LOSS:", fmt_price(signal["stop_loss"], tick))
            print("TAKE PROFIT 1:", fmt_price(signal["tp1"], tick))
            print("TAKE PROFIT 2:", fmt_price(signal["tp2"], tick))
            print("RSI:", round(signal["rsi"], 2))
            print("VOLUME RATIO:", round(signal["volume_ratio"], 2), "x")
            print("ESTIMATED STOP RISK:", round(signal["risk_percent"], 2), "%")
            print("TP1 RISK/REWARD:", f"1:{signal['rr_tp1']:.2f}")
            print("BTC BIAS:", signal["btc_bias"])

    print("\n" + "=" * 72)
    print("                 NEAR-QUALIFIED WATCHLIST")
    print("=" * 72)
    if not watchlist:
        print("No setups scored between", WATCHLIST_MIN_SCORE, "and", MINIMUM_SCORE - 1)
    else:
        for item in watchlist:
            tick = metadata.get(item["symbol"], {}).get("tick_size")
            print(
                item["symbol"],
                "|", item["direction"],
                "| SCORE:", f"{item['score']}/100",
                "| PRICE:", fmt_price(item["price"], tick),
                "| REASON:", item["reason"]
            )

    # --------------------------------------------------------
    # SAVE SIGNAL HISTORY
    # --------------------------------------------------------

    try:

        save_signals(signals)

        print(

            "\nSIGNAL HISTORY: saved to",

            CSV_FILE

        )

        save_watchlist(watchlist)
        save_diagnostics(rejection_counts)
        save_alignment_audit(alignment_audit)
        save_shadow_signals(shadow_signals)

        print("WATCHLIST: saved to watchlist.csv")
        print("DIAGNOSTICS: saved to scanner_diagnostics.csv")
        print("ALIGNMENT AUDIT: saved to alignment_audit.csv")

    except Exception as error:

        print(

            "\nCSV HISTORY WARNING:",

            error

        )

    # --------------------------------------------------------
    # HISTORICAL TRADE OUTCOME TRACKER
    # --------------------------------------------------------

    print("\nUPDATING HISTORICAL TRADE OUTCOMES")
    try:
        run_tracker(signals)
    except Exception as error:
        print("TRADE TRACKER WARNING:", type(error).__name__, error)

    # --------------------------------------------------------
    # FINAL SUMMARY
    # --------------------------------------------------------

    print("\n" + "=" * 72)

    print("                       SCAN SUMMARY")

    print("=" * 72)

    print("MARKETS SELECTED:", len(symbols))

    print("TIMEFRAMES PER MARKET:", len(TIMEFRAMES))

    print("SUCCESSFUL CANDLE SETS:", len(data))

    print("FAILED CANDLE SETS:", len(failures))

    print("QUALIFIED SIGNALS:", len(signals))

    print("NEAR-QUALIFIED WATCHLIST:", len(watchlist))

    print("REJECTED SETUP REASONS:", sum(rejection_counts.values()))

    print("PUBLISHED SIGNALS:", len(signals))

    print("MINIMUM QUALITY SCORE:", MINIMUM_SCORE)

    print("WATCHLIST ELIGIBILITY BAND:", f"{WATCHLIST_MIN_SCORE}-{MINIMUM_SCORE - 1}", "(thresholds only; not a count of detected setups)")

    print("VERSION:", VERSION)

    print("\nSCAN COMPLETED.")

    print("=" * 72)

    print(

        "NOTICE: Quality scores are rule-based, not win probabilities."

    )

    print(

        "Confirm live price, liquidity, fees and execution before trading."

    )


# ============================================================
#                    PROGRAM ENTRY POINT
# ============================================================

if __name__ == "__main__":

    main()


        

