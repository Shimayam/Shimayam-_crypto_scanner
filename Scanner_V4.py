import csv
import math
import os
import threading
import time
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests


# ============================================================
#              SHIMAYAM CRYPTO SCANNER V4.3
#          PROFESSIONAL MARKET-STRUCTURE INTELLIGENCE
# ============================================================

VERSION = "4.3"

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
        return result if math.isfinite(result) else default
    except (TypeError, ValueError):
        return default


def fmt_price(value, tick_size=None):
    """Format a price using the instrument's actual tick size."""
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
                        result.get("msg", "OKX returned an API error")
                    )

                return result

            except Exception as error:
                last_error = str(error)

                if attempt < RETRIES:
                    time.sleep(1.0 * (attempt + 1))

    raise RuntimeError(last_error)


# ============================================================
#                    MARKET DISCOVERY
# ============================================================

def load_instrument_metadata():
    """Retrieve OKX tick sizes for accurate price display."""

    result = okx_request(
        "/api/v5/public/instruments",
        {"instType": "SWAP"},
    )

    metadata = {}

    for item in result.get("data", []):
        symbol = item.get("instId", "")

        if symbol.endswith("-USDT-SWAP"):
            metadata[symbol] = {
                "tick_size": number(item.get("tickSz"), None),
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

        turnover = number(ticker.get("volCcy24h"))

        if turnover <= 0:
            turnover = number(ticker.get("vol24h"))

        if turnover <= 0:
            continue

        markets.append({
            "symbol": symbol,
            "turnover": turnover,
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
        },
    )

    candles = []

    for row in result.get("data", []):

        if len(row) < 9 or str(row[8]) != "1":
            continue

        candle = {
            "time": int(row[0]),
            "open": number(row[1]),
            "high": number(row[2]),
            "low": number(row[3]),
            "close": number(row[4]),
            "volume": number(row[7]),
        }

        if (
            candle["open"] > 0
            and candle["high"] > 0
            and candle["low"] > 0
            and candle["close"] > 0
            and candle["high"] >= candle["low"]
        ):
            candles.append(candle)

    candles.sort(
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

    current = sum(values[:period]) / period

    output = [None] * (period - 1) + [current]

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

    average_gain = sum(gains[:period]) / period
    average
