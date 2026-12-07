import requests
import math
import time
import csv
import os
import threading

from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed


# ============================================================
#           SHIMAYAM CRYPTO SCANNER V4.1
#              ADVANCED MARKET INTELLIGENCE
# ============================================================

VERSION = "4.1"

BASE_URLS = [
    "https://www.okx.com",
    "https://openapi.okx.com"
]

TICKERS_ENDPOINT = "/api/v5/market/tickers"
CANDLES_ENDPOINT = "/api/v5/market/candles"

MAX_MARKETS = 50
MAX_SIGNALS = 5
MIN_SCORE = 90

CANDLE_LIMIT = 250

REQUEST_TIMEOUT = 25
MAX_RETRIES = 3
MAX_WORKERS = 3

HISTORY_FILE = "signals_history.csv"

TIMEFRAMES = ["15m", "1H", "4H"]

thread_local = threading.local()


# ============================================================
# DISPLAY
# ============================================================

def banner():

    print("\n" + "=" * 72)
    print("             SHIMAYAM CRYPTO SCANNER")
    print("                       V4.1")
    print("=" * 72)

    print("EXCHANGE: OKX")
    print("MARKETS: TOP 50 USDT PERPETUAL")
    print("TIMEFRAMES: 15M | 1H | 4H")

    print("INDICATORS: RSI | MACD | EMA | ATR")

    print("STRUCTURE: BOS | LIQUIDITY SWEEPS")

    print("INTELLIGENCE: VOLUME | BTC FILTER")

    print("RELIABILITY: RETRIES | ERROR DIAGNOSTICS")

    print("=" * 72)


def section(title):

    print("\n" + "-" * 72)
    print(title)
    print("-" * 72)


# ============================================================
# HTTP SESSION
# ============================================================

def get_session():

    if not hasattr(thread_local, "session"):

        thread_local.session = requests.Session()

        thread_local.session.headers.update({

            "User-Agent": "Shimayam-Crypto-Scanner/4.1",
            "Accept": "application/json"

        })

    return thread_local.session


# ============================================================
# API CONNECTION WITH AUTOMATIC RETRIES
# ============================================================

def api_request(endpoint, params):

    last_error = None

    for attempt in range(MAX_RETRIES):

        for base in BASE_URLS:

            try:

                response = get_session().get(

                    base + endpoint,

                    params=params,

                    timeout=REQUEST_TIMEOUT

                )

                response.raise_for_status()

                result = response.json()

                if result.get("code") != "0":

                    raise Exception(

                        "OKX ERROR: "
                        + str(result.get("code"))
                        + " "
                        + str(result.get("msg"))

                    )

                return result.get("data", [])

            except Exception as error:

                last_error = error

        if attempt < MAX_RETRIES - 1:

            delay = 2 ** attempt

            print(
                f"API RETRY {attempt + 1}/{MAX_RETRIES}"
                f" | WAITING {delay}s"
            )

            time.sleep(delay)

    raise Exception(str(last_error))


# ============================================================
# MARKET DISCOVERY
# ============================================================

def discover_markets():

    section("DISCOVERING OKX MARKETS")

    tickers = api_request(

        TICKERS_ENDPOINT,

        {"instType": "SWAP"}

    )

    markets = []

    for ticker in tickers:

        symbol = ticker.get("instId", "")

        if not symbol.endswith("-USDT-SWAP"):
            continue

        try:

            price = float(ticker.get("last", 0))

            volume = float(
                ticker.get("volCcy24h", 0)
            )

            open_price = float(
                ticker.get("open24h", 0)
            )

            if price <= 0 or volume <= 0:
                continue

            change = 0

            if open_price > 0:

                change = (
                    (price - open_price)
                    / open_price
                ) * 100

            markets.append({

                "symbol": symbol,
                "price": price,
                "volume": volume,
                "change": change

            })

        except (ValueError, TypeError):

            continue

    markets.sort(

        key=lambda x: x["volume"],

        reverse=True

    )

    selected = markets[:MAX_MARKETS]

    print("TOTAL ELIGIBLE:", len(markets))
    print("SELECTED MARKETS:", len(selected))

    return selected


# ============================================================
# CANDLE DATA
# ============================================================

def get_candles(symbol, timeframe):

    data = api_request(

        CANDLES_ENDPOINT,

        {

            "instId": symbol,

            "bar": timeframe,

            "limit": str(CANDLE_LIMIT)

        }

    )

    data = list(reversed(data))

    candles = []

    for row in data:

        try:

            if len(row) < 9:
                continue

            # Completed candles only.

            if row[8] != "1":
                continue

            candle = {

                "timestamp": int(row[0]),

                "open": float(row[1]),

                "high": float(row[2]),

                "low": float(row[3]),

                "close": float(row[4]),

                "volume": float(row[5])

            }

            if candle["close"] > 0:

                candles.append(candle)

        except (ValueError, TypeError, IndexError):

            continue

    if len(candles) < 205:

        raise Exception(

            f"Insufficient candles: {len(candles)}"

        )

    return candles


# ============================================================
# EMA
# ============================================================

def ema(values, period):

    if len(values) < period:
        return None

    multiplier = 2 / (period + 1)

    current = sum(values[:period]) / period

    for value in values[period:]:

        current = (

            value * multiplier

            + current * (1 - multiplier)

        )

    return current


def ema_series(values, period):

    result = [None] * len(values)

    if len(values) < period:
        return result

    multiplier = 2 / (period + 1)

    current = sum(values[:period]) / period

    result[period - 1] = current

    for i in range(period, len(values)):

        current = (

            values[i] * multiplier

            + current * (1 - multiplier)

        )

        result[i] = current

    return result


# ============================================================
# RSI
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

        return 100.0 if average_gain > 0 else 50.0

    rs = average_gain / average_loss

    return 100 - (100 / (1 + rs))


# ============================================================
# MACD
# ============================================================

def calculate_macd(values):

    if len(values) < 50:
        return None

    fast = ema_series(values, 12)

    slow = ema_series(values, 26)

    macd_values = []

    for i in range(len(values)):

        if fast[i] is not None and slow[i] is not None:

            macd_values.append(

                fast[i] - slow[i]

            )

    signal = ema_series(macd_values, 9)

    if not signal or signal[-1] is None:
        return None

    macd_line = macd_values[-1]

    signal_line = signal[-1]

    return {

        "macd": macd_line,

        "signal": signal_line,

        "histogram": macd_line - signal_line

    }


# ============================================================
# ATR
# ============================================================

def calculate_atr(candles, period=14):

    if len(candles) <= period:
        return None

    true_ranges = []

    for i in range(1, len(candles)):

        high = candles[i]["high"]

        low = candles[i]["low"]

        previous_close = candles[i - 1]["close"]

        tr = max(

            high - low,

            abs(high - previous_close),

            abs(low - previous_close)

        )

        true_ranges.append(tr)

    current = sum(true_ranges[:period]) / period

    for value in true_ranges[period:]:

        current = (

            current * (period - 1)

            + value

        ) / period

    return current


# ============================================================
# MARKET STRUCTURE AND LIQUIDITY
# ============================================================

def detect_structure(candles):

    recent = candles[-1]

    previous = candles[-21:-1]

    previous_high = max(

        x["high"] for x in previous

    )

    previous_low = min(

        x["low"] for x in previous

    )

    bullish_bos = (

        recent["close"] > previous_high

    )

    bearish_bos = (

        recent["close"] < previous_low

    )

    bullish_sweep = (

        recent["low"] < previous_low

        and recent["close"] > previous_low

    )

    bearish_sweep = (

        recent["high"] > previous_high

        and recent["close"] < previous_high

    )

    return {

        "bullish_bos": bullish_bos,

        "bearish_bos": bearish_bos,

        "bullish_sweep": bullish_sweep,

        "bearish_sweep": bearish_sweep,

        "previous_high": previous_high,

        "previous_low": previous_low

    }


# ============================================================
# VOLUME ANALYSIS
# ============================================================

def analyze_volume(candles):

    volumes = [

        x["volume"] for x in candles

    ]

    if len(volumes) < 21:
        return None

    average_volume = sum(

        volumes[-21:-1]

    ) / 20

    current_volume = volumes[-1]

    if average_volume <= 0:
        return None

    ratio = current_volume / average_volume

    return {

        "confirmed": ratio >= 1.2,

        "ratio": ratio,

        "average": average_volume,

        "current": current_volume

    }


# ============================================================
# TIMEFRAME ANALYSIS
# ============================================================

def analyze_timeframe(candles):

    closes = [

        x["close"] for x in candles

    ]

    price = closes[-1]

    ema20 = ema(closes, 20)

    ema50 = ema(closes, 50)

    ema200 = ema(closes, 200)

    rsi = calculate_rsi(closes)

    macd = calculate_macd(closes)

    atr = calculate_atr(candles)

    structure = detect_structure(candles)

    volume = analyze_volume(candles)

    if any(

        x is None

        for x in [

            ema20,

            ema50,

            ema200,

            rsi,

            macd,

            atr,

            volume

        ]

    ):

        return None

    bullish = (

        price > ema20

        and ema20 > ema50

        and ema50 > ema200

    )

    bearish = (

        price < ema20

        and ema20 < ema50

        and ema50 < ema200

    )

    return {

        "price": price,

        "ema20": ema20,

        "ema50": ema50,

        "ema200": ema200,

        "rsi": rsi,

        "macd": macd,

        "atr": atr,

        "bullish": bullish,

        "bearish": bearish,

        "volume": volume,

        "structure": structure

    }


# ============================================================
# BITCOIN FILTER
# ============================================================

def get_btc_direction(results):

    btc = results.get("BTC-USDT-SWAP")

    if not btc:

        return "UNKNOWN"

    h1 = btc.get("1H")

    h4 = btc.get("4H")

    if not h1 or not h4:

        return "UNKNOWN"

    if h1["bullish"] and h4["bullish"]:

        return "BULLISH"

    if h1["bearish"] and h4["bearish"]:

        return "BEARISH"

    return "NEUTRAL"


# ============================================================
# SIGNAL SCORING
# ============================================================

def calculate_signal(symbol, data, btc_direction):

    m15 = data.get("15m")

    h1 = data.get("1H")

    h4 = data.get("4H")

    if not all((m15, h1, h4)):

        return None

    price = m15["price"]

    long_score = 0

    short_score = 0

    long_reasons = []

    short_reasons = []

    # ---------------- LONG ----------------

    if h4["bullish"]:

        long_score += 20

        long_reasons.append("4H bullish trend")

    if h1["bullish"]:

        long_score += 20

        long_reasons.append("1H bullish trend")

    if price > m15["ema20"]:

        long_score += 10

        long_reasons.append("Price above EMA20")

    if 50 <= m15["rsi"] <= 68:

        long_score += 10

        long_reasons.append("Bullish RSI")

    if m15["macd"]["histogram"] > 0:

        long_score += 10

        long_reasons.append("Bullish MACD")

    if m15["volume"]["confirmed"]:

        long_score += 10

        long_reasons.append("Volume confirmation")

    if (

        m15["structure"]["bullish_bos"]

        or m15["structure"]["bullish_sweep"]

    ):

        long_score += 10

        long_reasons.append("Bullish structure confirmation")

    if btc_direction == "BULLISH":

        long_score += 10

        long_reasons.append("BTC bullish filter")

    elif btc_direction == "BEARISH":

        long_score -= 15

    # ---------------- SHORT ----------------

    if h4["bearish"]:

        short_score += 20

        short_reasons.append("4H bearish trend")

    if h1["bearish"]:

        short_score += 20

        short_reasons.append("1H bearish trend")

    if price < m15["ema20"]:

        short_score += 10

        short_reasons.append("Price below EMA20")

    if 32 <= m15["rsi"] <= 50:

        short_score += 10

        short_reasons.append("Bearish RSI")

    if m15["macd"]["histogram"] < 0:

        short_score += 10

        short_reasons.append("Bearish MACD")

    if m15["volume"]["confirmed"]:

        short_score += 10

        short_reasons.append("Volume confirmation")

    if (

        m15["structure"]["bearish_bos"]

        or m15["structure"]["bearish_sweep"]

    ):

        short_score += 10

        short_reasons.append("Bearish structure confirmation")

    if btc_direction == "BEARISH":

        short_score += 10

        short_reasons.append("BTC bearish filter")

    elif btc_direction == "BULLISH":

        short_score -= 15

    # ---------------- DIRECTION ----------------

    if long_score >= short_score:

        direction = "LONG"

        score = long_score

        reasons = long_reasons

    else:

        direction = "SHORT"

        score = short_score

        reasons = short_reasons

    if score < MIN_SCORE:

        return None

    # Higher-timeframe confirmation.

    if direction == "LONG":

        if not (h1["bullish"] and h4["bullish"]):

            return None

        if price <= m15["ema20"]:

            return None

        if btc_direction == "BEARISH":

            return None

        if m15["atr"] <= 0:

            return None

        atr = m15["atr"]

        stop_loss = price - (atr * 1.5)

        tp1 = price + (atr * 2)

        tp2 = price + (atr * 3)

    else:

        if not (h1["bearish"] and h4["bearish"]):

            return None

        if price >= m15["ema20"]:

            return None

        if btc_direction == "BULLISH":

            return None

        if m15["atr"] <= 0:

            return None

        atr = m15["atr"]

        stop_loss = price + (atr * 1.5)

        tp1 = price - (atr * 2)

        tp2 = price - (atr * 3)

    entry_low = price - (atr * 0.2)

    entry_high = price + (atr * 0.2)

    return {

        "symbol": symbol,

        "direction": direction,

        "score": min(score, 100),

        "entry": price,

        "entry_low": entry_low,

        "entry_high": entry_high,

        "stop_loss": stop_loss,

        "tp1": tp1,

        "tp2": tp2,

        "rsi": m15["rsi"],

        "volume_ratio": m15["volume"]["ratio"],

        "btc": btc_direction,

        "reasons": reasons

    }


# ============================================================
# DATA COLLECTION WITH DIAGNOSTICS
# ============================================================

def fetch_market_data(symbol, timeframe):

    try:

        candles = get_candles(symbol, timeframe)

        analysis = analyze_timeframe(candles)

        if analysis is None:

            raise Exception("Indicator calculation incomplete")

        return symbol, timeframe, analysis, None

    except Exception as error:

        return symbol, timeframe, None, str(error)


def collect_all_data(markets):

    section("COLLECTING MULTI-TIMEFRAME DATA")

    results = {}

    tasks = []

    failures = []

    symbols = [

        market["symbol"] for market in markets

    ]

    if "BTC-USDT-SWAP" not in symbols:

        symbols.append("BTC-USDT-SWAP")

    for symbol in symbols:

        results[symbol] = {}

        for timeframe in TIMEFRAMES:

            tasks.append((symbol, timeframe))

    completed = 0

    with ThreadPoolExecutor(

        max_workers=MAX_WORKERS

    ) as executor:

        futures = {

            executor.submit(

                fetch_market_data,

                symbol,

                timeframe

            ): (symbol, timeframe)

            for symbol, timeframe in tasks

        }

        for future in as_completed(futures):

            symbol, timeframe, data, error = future.result()

            completed += 1

            if data is not None:

                results[symbol][timeframe] = data

            else:

                failures.append({

                    "symbol": symbol,

                    "timeframe": timeframe,

                    "error": error

                })

            if completed % 10 == 0:

                print(

                    f"PROCESSED: {completed}/{len(tasks)}"

                )

    print("\nDATA COLLECTION COMPLETE")

    print("TOTAL REQUESTS:", len(tasks))

    print("SUCCESSFUL:", len(tasks) - len(failures))

    print("FAILED:", len(failures))

    if failures:

        section("FAILED REQUEST DIAGNOSTICS")

        for item in failures:

            print(

                item["symbol"],

                "|",

                item["timeframe"],

                "|",

                item["error"]

            )

    return results


# ============================================================
# CSV HISTORY
# ============================================================

def save_history(signals):

    fields = [

        "timestamp",

        "symbol",

        "direction",

        "score",

        "entry",

        "entry_low",

        "entry_high",

        "stop_loss",

        "tp1",

        "tp2",

        "rsi",

        "volume_ratio",

        "btc"

    ]

    if not signals:

        return

    exists = os.path.exists(HISTORY_FILE)

    try:

        with open(

            HISTORY_FILE,

            "a",

            newline="",

            encoding="utf-8"

        ) as file:

            writer = csv.DictWriter(

                file,

                fieldnames=fields

            )

            if not exists:

                writer.writeheader()

            for signal in signals:

                writer.writerow({

                    "timestamp": datetime.now(

                        timezone.utc

                    ).isoformat(),

                    "symbol": signal["symbol"],

                    "direction": signal["direction"],

                    "score": signal["score"],

                    "entry": signal["entry"],

                    "entry_low": signal["entry_low"],

                    "entry_high": signal["entry_high"],

                    "stop_loss": signal["stop_loss"],

                    "tp1": signal["tp1"],

                    "tp2": signal["tp2"],

                    "rsi": signal["rsi"],

                    "volume_ratio": signal["volume_ratio"],

                    "btc": signal["btc"]

                })

        print("CSV HISTORY SAVED")

    except Exception as error:

        print("CSV ERROR:", error)


# ============================================================
# SIGNAL DISPLAY
# ============================================================

def display_signals(signals, btc_direction):

    section("BITCOIN MARKET DIRECTION")

    print("BTC BIAS:", btc_direction)

    section("TOP ACTIONABLE OPPORTUNITIES")

    if not signals:

        print("\nNO QUALIFIED SIGNALS FOUND.")

        print("WAITING FOR STRONGER CONFIRMATION.")

        return

    for index, signal in enumerate(signals, 1):

        print("\n" + "=" * 65)

        print("RANK:", index)

        print("COIN:", signal["symbol"])

        print("DIRECTION:", signal["direction"])

        print("TECHNICAL SCORE:", signal["score"], "/100")

        print(

            "ENTRY ZONE:",

            signal["entry_low"],

            "-",

            signal["entry_high"]

        )

        print("REFERENCE PRICE:", signal["entry"])

        print("STOP LOSS:", signal["stop_loss"])

        print("TAKE PROFIT 1:", signal["tp1"])

        print("TAKE PROFIT 2:", signal["tp2"])

        print("RSI:", round(signal["rsi"], 2))

        print(

            "VOLUME RATIO:",

            round(signal["volume_ratio"], 2),

            "x"

        )

        print("BTC FILTER:", signal["btc"])

        print("CONFIRMATIONS:")

        for reason in signal["reasons"]:

            print(" -", reason)

    print("\n" + "=" * 65)


# ============================================================
# MAIN ENGINE
# ============================================================

def main():

    banner()

    print(

        "SCAN TIME:",

        datetime.now(timezone.utc).isoformat()

    )

    try:

        # 1. DISCOVER MARKETS

        markets = discover_markets()

        if not markets:

            print("NO ELIGIBLE MARKETS FOUND.")

            return

        # 2. COLLECT DATA

        market_data = collect_all_data(markets)

        # 3. BTC FILTER

        btc_direction = get_btc_direction(

            market_data

        )

        # 4. ANALYSE SIGNALS

        section("ANALYSING MARKET OPPORTUNITIES")

        signals = []

        for market in markets:

            symbol = market["symbol"]

            data = market_data.get(symbol)

            if not data:

                continue

            signal = calculate_signal(

                symbol,

                data,

                btc_direction

            )

            if signal:

                signals.append(signal)

        # 5. RANK SIGNALS

        signals.sort(

            key=lambda x: x["score"],

            reverse=True

        )

        top_signals = signals[:MAX_SIGNALS]

        # 6. DISPLAY

        display_signals(

            top_signals,

            btc_direction

        )

        # 7. SAVE HISTORY

        save_history(top_signals)

        # 8. SUMMARY

        section("SCAN SUMMARY")

        print("MARKETS ANALYSED:", len(markets))

        print("QUALIFIED SIGNALS:", len(signals))

        print("PUBLISHED SIGNALS:", len(top_signals))

        print("MINIMUM SCORE:", MIN_SCORE)

        print("VERSION:", VERSION)

        print("\nSCAN COMPLETED SUCCESSFULLY.")

    except Exception as error:

        print("\nFATAL SCANNER ERROR:", error)

        raise


# ============================================================
# EXECUTION
# ============================================================

if __name__ == "__main__":

    main()
