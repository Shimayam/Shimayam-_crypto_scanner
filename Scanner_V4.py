import requests
import math
import time
import csv
import os
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed

# ============================================================
#             SHIMAYAM CRYPTO SCANNER V4.0
#             ADVANCED MARKET INTELLIGENCE
# ============================================================

VERSION = "4.0"

BASE_URLS = [
    "https://www.okx.com",
    "https://openapi.okx.com"
]

TICKERS_ENDPOINT = "/api/v5/market/tickers"
CANDLES_ENDPOINT = "/api/v5/market/candles"

WATCHLIST = [
    "BTC-USDT-SWAP",
    "ETH-USDT-SWAP",
    "SOL-USDT-SWAP",
    "BNB-USDT-SWAP",
    "XRP-USDT-SWAP",
    "SUI-USDT-SWAP",
    "TAO-USDT-SWAP",
    "SEI-USDT-SWAP",
    "HYPE-USDT-SWAP"
]

TIMEFRAMES = {
    "15m": "15m",
    "1H": "1H",
    "4H": "4H"
}

MAX_MARKETS = 50
MAX_SIGNALS = 5
MIN_SCORE = 90

CANDLE_LIMIT = 250
REQUEST_TIMEOUT = 20

HISTORY_FILE = "signals_history.csv"

session = requests.Session()
session.headers.update({
    "User-Agent": "Shimayam-Crypto-Scanner/4.0",
    "Accept": "application/json"
})


# ============================================================
#                    DISPLAY FUNCTIONS
# ============================================================

def banner():

    print("\n" + "=" * 72)
    print("              SHIMAYAM CRYPTO SCANNER")
    print("                  VERSION 4.0")
    print("=" * 72)

    print(" ADVANCED MULTI-TIMEFRAME MARKET INTELLIGENCE")
    print(" EXCHANGE: OKX")
    print(" ANALYSIS: 15M | 1H | 4H")
    print(" INDICATORS: RSI | MACD | EMA 20/50/200 | ATR")
    print(" INTELLIGENCE: BOS | LIQUIDITY | VOLUME | BTC FILTER")

    print("=" * 72)


def section(title):

    print("\n" + "-" * 72)
    print(title)
    print("-" * 72)


# ============================================================
#                    OKX API CONNECTION
# ============================================================

def api_request(endpoint, params):

    last_error = None

    for base in BASE_URLS:

        url = base + endpoint

        try:

            response = session.get(
                url,
                params=params,
                timeout=REQUEST_TIMEOUT
            )

            response.raise_for_status()

            data = response.json()

            if data.get("code") != "0":

                raise Exception(
                    data.get("msg", "Unknown OKX API error")
                )

            return data.get("data", [])

        except Exception as error:

            last_error = error

    raise Exception(
        f"OKX API connection failed: {last_error}"
    )


def get_market_tickers():

    return api_request(
        TICKERS_ENDPOINT,
        {"instType": "SWAP"}
    )


# ============================================================
#                    MARKET DISCOVERY
# ============================================================

def discover_markets():

    section("DISCOVERING OKX MARKETS")

    tickers = get_market_tickers()

    eligible = []

    for ticker in tickers:

        symbol = ticker.get("instId", "")

        if not symbol.endswith("-USDT-SWAP"):
            continue

        try:

            price = float(ticker.get("last", 0))
            change = float(ticker.get("chg24h", 0)) * 100
            volume = float(ticker.get("volCcy24h", 0))

            if price <= 0 or volume <= 0:
                continue

            eligible.append({
                "symbol": symbol,
                "price": price,
                "change": change,
                "volume": volume
            })

        except (ValueError, TypeError):
            continue

    eligible.sort(
        key=lambda item: item["volume"],
        reverse=True
    )

    selected = eligible[:MAX_MARKETS]

    print(f"TOTAL ELIGIBLE MARKETS: {len(eligible)}")
    print(f"SELECTED MARKETS: {len(selected)}")

    return selected


# ============================================================
#                    CANDLE DATA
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

    # OKX returns newest candles first.
    data = list(reversed(data))

    candles = []

    for row in data:

        try:

            # Only use completed candles.
            if len(row) < 9 or row[8] != "1":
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
            f"Insufficient completed candles: {len(candles)}"
        )

    return candles


# ============================================================
#                    MATHEMATICAL INDICATORS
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


def calculate_macd(values):

    if len(values) < 35:
        return None, None

    def ema_series(data, period):

        result = [None] * len(data)

        if len(data) < period:
            return result

        multiplier = 2 / (period + 1)

        current = sum(data[:period]) / period

        result[period - 1] = current

        for i in range(period, len(data)):

            current = (
                data[i] * multiplier
                + current * (1 - multiplier)
            )

            result[i] = current

        return result

    short_ema = ema_series(values, 12)
    long_ema = ema_series(values, 26)

    macd_values = []

    for i in range(len(values)):

        if short_ema[i] is not None and long_ema[i] is not None:

            macd_values.append(
                short_ema[i] - long_ema[i]
            )

    if len(macd_values) < 9:
        return None, None

    signal_line = ema(macd_values, 9)
    macd_line = macd_values[-1]

    return macd_line, signal_line
    # Calculate MAC
