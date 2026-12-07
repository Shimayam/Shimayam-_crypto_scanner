
import requests
import math
import time
import csv
import os
import threading

from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed


# ============================================================
#              SHIMAYAM CRYPTO SCANNER V4.2
#                 ADVANCED SIGNAL INTELLIGENCE
# ============================================================

VERSION = "4.2"

BASE_URLS = [
    "https://www.okx.com",
    "https://openapi.okx.com"
]

TOP_MARKETS = 50
MAX_SIGNALS = 5
MINIMUM_SCORE = 78

TIMEFRAMES = ["15m", "1H", "4H"]

CANDLE_LIMIT = 300
MINIMUM_CANDLES = 205

MAX_WORKERS = 3
REQUEST_TIMEOUT = 20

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


def fmt(value):

    if value is None:
        return "N/A"

    return f"{value:.8f}".rstrip("0").rstrip(".")


def get_session():

    if not hasattr(thread_local, "session"):

        session = requests.Session()

        session.headers.update({
            "User-Agent": "ShimayamCryptoScanner/4.2",
            "Accept": "application/json"
        })

        thread_local.session = session

    return thread_local.session


# ============================================================
#                    OKX API CONNECTION
# ============================================================

def okx_request(endpoint, params=None):

    session = get_session()
    last_error = None

    for base_url in BASE_URLS:

        url = base_url + endpoint

        for attempt in range(3):

            try:

                response = session.get(
                    url,
                    params=params,
                    timeout=REQUEST_TIMEOUT
                )

                response.raise_for_status()

                result = response.json()

                if str(result.get("code")) != "0":

                    raise Exception(
                        result.get("msg", "OKX API error")
                    )

                return result

            except Exception as error:

                last_error = error

                time.sleep(1.5 * (attempt + 1))

    raise Exception(str(last_error))


# ============================================================
#                    MARKET DISCOVERY
# ============================================================

def discover_markets():

    print("\nDISCOVERING OKX MARKETS")

    result = okx_request(
        "/api/v5/market/tickers",
        {"instType": "SWAP"}
    )

    markets = []

    for ticker in result.get("data", []):

        symbol = ticker.get("instId", "")

        if not symbol.endswith("-USDT-SWAP"):
            continue

        volume = number(
            ticker.get("volCcy24h")
        )

        if volume <= 0:

            volume = number(
                ticker.get("vol24h")
            )

        if volume <= 0:
            continue

        markets.append({
            "symbol": symbol,
            "volume": volume
        })

    markets.sort(
        key=lambda item: item["volume"],
        reverse=True
    )

    selected = markets[:TOP_MARKETS]

    print("TOTAL ELIGIBLE MARKETS:", len(markets))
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
            "limit": str(CANDLE_LIMIT)
        }
    )

    candles = []

    for row in result.get("data", []):

        if len(row) < 9:
            continue

        # Only use completed candles.
        if str(row[8]) != "1":
            continue

        candles.append({

            "time": int(row[0]),

            "open": number(row[1]),
            "high": number(row[2]),
            "low": number(row[3]),
            "close": number(row[4]),

            "volume": number(row[7])

        })

    candles.sort(
        key=lambda candle: candle["time"]
    )

    if len(candles) < MINIMUM_CANDLES:

        raise Exception(
            f"Insufficient completed candles: {len(candles)}"
        )

    return candles


# ============================================================
#                    EMA CALCULATION
# ============================================================

def ema_series(values, period):

    if len(values) < period:
        return []

    multiplier = 2 / (period + 1)

    initial = sum(values[:period]) / period

    output = [None] * (period - 1)

    output.append(initial)

    current = initial

    for value in values[period:]:

        current = (
            value * multiplier
            + current * (1 - multiplier)
        )

        output.append(current)

    return output


# ============================================================
#                    RSI CALCULATION
# ============================================================

def calculate_rsi(values, period=14):

    if len(values) <= period:
        return None

    gains = []
    losses = []

    for i in range(1, len(values)):

        difference = values[i] - values[i - 1]

        gains.append(max(difference, 0))

        losses.append(max(-difference, 0))

    average_gain = sum(gains[:period]) / period
    average_loss = sum(losses[:period]) / period

    for i in range(period, len(gains)):

        average_gain = (
            average_gain * (period - 1)
            + gains[i]
        ) / period

        average_loss = (
            average_loss * (period - 1)
            + losses[i]
        ) / period

    if average_loss == 0:
        return 100.0

    rs = average_gain / average_loss

    return 100 - (100 / (1 + rs))


# ============================================================
#                    MACD CALCULATION
# ============================================================

def calculate_macd(values):

    fast = ema_series(values, 12)
    slow = ema_series(values, 26)

    if not fast or not slow:
        return None, None

    macd_values = []

    for i in range(len(values)):

        if fast[i] is None or slow[i] is None:
            continue

        macd_values.append(
            fast[i] - slow[i]
        )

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


# ============================================================
#                    ATR CALCULATION
# ============================================================

def calculate_atr(candles, period=14):

    if len(candles) <= period:
        return None

    true_ranges = []

    for i in range(1, len(candles)):

        current = candles[i]
        previous = candles[i - 1]

        tr = max(

            current["high"] - current["low"],

            abs(
                current["high"] - previous["close"]
            ),

            abs(
                current["low"] - previous["close"]
            )

        )

        true_ranges.append(tr)

    return (
        sum(true_ranges[-period:]) / period
    )


# ============================================================
#                    MARKET ANALYSIS
# ============================================================

def analyze_timeframe(candles):

    closes = [
        candle["close"]
        for candle in candles
    ]

    highs = [
        candle["high"]
        for candle in candles
    ]

    lows = [
        candle["low"]
        for candle in candles
    ]

    volumes = [
        candle["volume"]
        for candle in candles
    ]

    ema20 = ema_series(closes, 20)
    ema50 = ema_series(closes, 50)
    ema200 = ema_series(closes, 200)

    if not ema20 or not ema50 or not ema200:
        return None

    price = closes[-1]

    current_ema20 = ema20[-1]
    current_ema50 = ema50[-1]
    current_ema200 = ema200[-1]

    rsi = calculate_rsi(closes)

    macd, macd_signal = calculate_macd(closes)

    atr = calculate_atr(candles)

    if any(
        value is None
        for value in [
            rsi,
            macd,
            macd_signal,
            atr
        ]
    ):
        return None

    if atr <= 0:
        return None

    # Use the previous 20 completed candles.
    previous_high = max(highs[-21:-1])
    previous_low = min(lows[-21:-1])

    current = candles[-1]

    bullish_bos = price > previous_high
    bearish_bos = price < previous_low

    bullish_sweep = (
        current["low"] < previous_low
        and price > previous_low
    )

    bearish_sweep = (
        current["high"] > previous_high
        and price < previous_high
    )

    average_volume = (
        sum(volumes[-21:-1]) / 20
    )

    if average_volume > 0:

        volume_ratio = (
            volumes[-1] / average_volume
        )

    else:

        volume_ratio = 0

    bullish_candle = (
        current["close"] > current["open"]
        and (
            current["close"] - current["open"]
        ) >= atr * 0.4
    )

    bearish_candle = (
        current["close"] < current["open"]
        and (
            current["open"] - current["close"]
        ) >= atr * 0.4
    )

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
        "bearish_trend": bearish_trend

    }


# ============================================================
#                    BTC MARKET FILTER
# ============================================================

def determine_btc_bias(data):

    one_hour = data.get(("BTC-USDT-SWAP", "1H"))
    four_hour = data.get(("BTC-USDT-SWAP", "4H"))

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

def calculate_score(direction, entry, one_hour, four_hour, btc_bias):

    score = 0

    if direction == "LONG":

        if entry["ema20"] > entry["ema50"]:
            score += 10

        if entry["ema50"] > entry["ema200"]:
            score += 10

        if 50 <= entry["rsi"] <= 68:
            score += 8

        if entry["macd"] > entry["macd_signal"]:
            score += 10

        if entry["bullish_bos"]:
            score += 12

        if entry["bullish_sweep"]:
            score += 12

        if entry["volume_ratio"] >= 1.2:
            score += 8

        if entry["bullish_candle"]:
            score += 5

        if one_hour["bullish_trend"]:
            score += 8

        if four_hour["bullish_trend"]:
            score += 8

        if btc_bias == "BULLISH":
            score += 9

        elif btc_bias == "NEUTRAL":
            score += 4

        elif btc_bias == "UNKNOWN":
            score += 2

    else:

        if entry["ema20"] < entry["ema50"]:
            score += 10

        if entry["ema50"] < entry["ema200"]:
            score += 10

        if 32 <= entry["rsi"] <= 50:
            score += 8

        if entry["macd"] < entry["macd_signal"]:
            score += 10

        if entry["bearish_bos"]:
            score += 12

        if entry["bearish_sweep"]:
            score += 12

        if entry["volume_ratio"] >= 1.2:
            score += 8

        if entry["bearish_candle"]:
            score += 5

        if one_hour["bearish_trend"]:
            score += 8

        if four_hour["bearish_trend"]:
            score += 8

        if btc_bias == "BEARISH":
            score += 9

        elif btc_bias == "NEUTRAL":
            score += 4

        elif btc_bias == "UNKNOWN":
            score += 2

    # Opposing BTC trend reduces confidence.
    if direction == "LONG" and btc_bias == "BEARISH":
        score -= 8

    if direction == "SHORT" and btc_bias == "BULLISH":
        score -= 8

    return max(0, min(score, 100))


# ============================================================
#                    ENTRY AND RISK MANAGEMENT
# ============================================================

def calculate_trade_levels(direction, entry):

    price = entry["price"]
    atr = entry["atr"]

    ema20 = entry["ema20"]

    previous_high = entry["previous_high"]
    previous_low = entry["previous_low"]

    if direction == "LONG":

        if entry["bullish_bos"]:
            reference = previous_high

        elif entry["bullish_sweep"]:
            reference = previous_low

        else:
            reference = ema20

        if abs(price - reference) > 1.5 * atr:
            reference = ema20

        entry_low = reference - (0.10 * atr)
        entry_high = reference + (0.15 * atr)

        stop_loss = min(

            previous_low - (0.10 * atr),

            entry_low - (0.80 * atr)

        )

        entry_mid = (
            entry_low + entry_high
        ) / 2

        risk = entry_mid - stop_loss

        if risk <= 0:
            return None

        take_profit_1 = entry_mid + (risk * 1.5)
        take_profit_2 = entry_mid + (risk * 2.5)

    else:

        if entry["bearish_bos"]:
            reference = previous_low

        elif entry["bearish_sweep"]:
            reference = previous_high

        else:
            reference = ema20

        if abs(price - reference) > 1.5 * atr:
            reference = ema20

        entry_low = reference - (0.15 * atr)
        entry_high = reference + (0.10 * atr)

        stop_loss = max(

            previous_high + (0.10 * atr),

            entry_high + (0.80 * atr)

        )

        entry_mid = (
            entry_low + entry_high
        ) / 2

        risk = stop_loss - entry_mid

        if risk <= 0:
            return None

        take_profit_1 = entry_mid - (risk * 1.5)
        take_profit_2 = entry_mid - (risk * 2.5)

    return {

        "entry_low": entry_low,
        "entry_high": entry_high,

        "stop_loss": stop_loss,

        "tp1": take_profit_1,
        "tp2": take_profit_2,

        "reference": reference

    }


# ============================================================
#                    SIGNAL GENERATION
# ============================================================

def generate_signal(symbol, data, btc_bias):

    fifteen = data.get((symbol, "15m"))
    one_hour = data.get((symbol, "1H"))
    four_hour = data.get((symbol, "4H"))

    if not fifteen or not one_hour or not four_hour:
        return None

    entry = analyze_timeframe(fifteen)
    one = analyze_timeframe(one_hour)
    four = analyze_timeframe(four_hour)

    if not entry or not one or not four:
        return None

    # Require agreement between higher timeframes.
    if (
        one["bullish_trend"]
        and four["bullish_trend"]
    ):

        direction = "LONG"

        if not (
            entry["bullish_bos"]
            or entry["bullish_sweep"]
        ):
            return None

    elif (
        one["bearish_trend"]
        and four["bearish_trend"]
    ):

        direction = "SHORT"

        if not (
            entry["bearish_bos"]
            or entry["bearish_sweep"]
        ):
            return None

    else:

        return None

    score = calculate_score(
        direction,
        entry,
        one,
        four,
        btc_bias
    )

    if score < MINIMUM_SCORE:
        return None

    levels = calculate_trade_levels(
        direction,
        entry
    )

    if not levels:
        return None

    return {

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

        "btc_bias": btc_bias

    }


# ============================================================
#                    CSV SIGNAL HISTORY
# ============================================================

def save_signals(signals):

    if not signals:
        return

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
        "btc_bias"

    ]

    file_exists = os.path.exists(CSV_FILE)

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

        for signal in signals:

            row = {
                key: signal.get(key)
                for key in fields
            }

            row["timestamp"] = datetime.now(
                timezone.utc
            ).isoformat()

            writer.writerow(row)


# ============================================================
#                    MAIN SCANNER
# ============================================================

def main():

    print("=" * 68)

    print("             SHIMAYAM CRYPTO SCANNER")

    print("                       V4.2")

    print("=" * 68)

    print("EXCHANGE: OKX")
    print("MARKETS: TOP 50 USDT PERPETUAL")
    print("TIMEFRAMES: 15M | 1H | 4H")

    print("INDICATORS: RSI | MACD | EMA | ATR")
    print("STRUCTURE: BOS | LIQUIDITY SWEEPS")

    print("INTELLIGENCE: VOLUME | BTC FILTER")
    print("RISK: ATR | STRUCTURE-BASED LEVELS")

    print("MINIMUM SCORE:", MINIMUM_SCORE)

    print(
        "SCAN TIME:",
        datetime.now(timezone.utc).isoformat()
    )

    print("\nDISCOVERING MARKETS...")

    try:

        symbols = discover_markets()

    except Exception as error:

        print("MARKET DISCOVERY FAILED:", error)
        return

    if not symbols:

        print("NO ELIGIBLE MARKETS FOUND.")
        return

    # Always collect BTC data for the market filter.
    all_symbols = list(symbols)

    if "BTC-USDT-SWAP" not in all_symbols:
        all_symbols.append("BTC-USDT-SWAP")

    tasks = []

    for symbol in all_symbols:

        for timeframe in TIMEFRAMES:

            tasks.append((symbol, timeframe))

    data = {}
    failures = []

    print("\nCOLLECTING MULTI-TIMEFRAME DATA")

    print("TOTAL REQUESTS:", len(tasks))

    completed = 0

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

                failures.append({

                    "symbol": symbol,
                    "timeframe": timeframe,
                    "error": str(error)

                })

            if completed % 10 == 0 or completed == len(tasks):

                print(
                    f"PROCESSED: {completed}/{len(tasks)}"
                )

    print("\nDATA COLLECTION COMPLETE")

    print("SUCCESSFUL:", len(data))
    print("FAILED:", len(failures))

    if failures:

        print("\nFAILED REQUEST DIAGNOSTICS")

        for failure in failures:

            print(
                failure["symbol"],
                "|",
                failure["timeframe"],
                "|",
                failure["error"]
            )

    print("\nANALYSING BTC MARKET TREND")

    btc_bias = determine_btc_bias(data)

    print("BTC BIAS:", btc_bias)

    print("\nANALYSING MARKET OPPORTUNITIES")

    signals = []

    for symbol in symbols:

        signal = generate_signal(
            symbol,
            data,
            btc_bias
        )

        if signal:
            signals.append(signal)

    signals.sort(
        key=lambda item: item["score"],
        reverse=True
    )

    signals = signals[:MAX_SIGNALS]

    print("\n" + "=" * 68)

    print("             TOP ACTIONABLE OPPORTUNITIES")

    print("=" * 68)

    if not signals:

        print("\nNO QUALIFIED SIGNALS FOUND.")

        print(
            "WAITING FOR STRONGER MARKET CONFIRMATION."
        )

    else:

        for index, signal in enumerate(
            signals,
            start=1
        ):

            print("\n----------------------------------------")

            print(
                f"OPPORTUNITY #{index}"
            )

            print(
                "COIN:",
                signal["symbol"]
            )

            print(
                "DIRECTION:",
                signal["direction"]
            )

            print(
                "CONFIDENCE SCORE:",
                str(signal["score"]) + "/100"
            )

            print(
                "CURRENT PRICE:",
                fmt(signal["price"])
            )

            print(
                "ENTRY ZONE:",
                fmt(signal["entry_low"]),
                "-",
                fmt(signal["entry_high"])
            )

            print(
                "STOP LOSS:",
                fmt(signal["stop_loss"])
            )

            print(
                "TAKE PROFIT 1:",
                fmt(signal["tp1"])
            )

            print(
                "TAKE PROFIT 2:",
                fmt(signal["tp2"])
            )

            print(
                "RSI:",
                round(signal["rsi"], 2)
            )

            print(
                "VOLUME RATIO:",
                round(signal["volume_ratio"], 2),
                "x"
            )

            print(
                "BTC BIAS:",
                signal["btc_bias"]
            )

    save_signals(signals)

    print("\n" + "=" * 68)

    print("                  SCAN SUMMARY")

    print("=" * 68)

    print("MARKETS SELECTED:", len(symbols))

    print("TIMEFRAMES PER MARKET:", len(TIMEFRAMES))

    print("SUCCESSFUL DATA REQUESTS:", len(data))

    print("FAILED REQUESTS:", len(failures))

    print("QUALIFIED SIGNALS:", len(signals))

    print("PUBLISHED SIGNALS:", len(signals))

    print("MINIMUM SCORE:", MINIMUM_SCORE)

    print("VERSION:", VERSION)

    print("\nSCAN COMPLETED.")

    print("=" * 68)


# ============================================================
#                    PROGRAM ENTRY POINT
# ============================================================

if __name__ == "__main__":

    main()
