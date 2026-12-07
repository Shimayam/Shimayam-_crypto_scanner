import requests
import time
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed

# ==========================================
# SHIMAYAM CRYPTO SCANNER V2.1
# TOP 50 OKX MARKET SCANNER
# ==========================================

BASE_URL = "https://openapi.okx.com/api/v5"

TOP_COINS = 50

TIMEFRAMES = ["15m", "1H", "4H"]

session = requests.Session()
session.headers.update({
    "User-Agent": "Shimayam-Crypto-Scanner/2.1"
})


def api(endpoint, params):

    for attempt in range(3):

        try:
            response = session.get(
                BASE_URL + endpoint,
                params=params,
                timeout=30
            )

            response.raise_for_status()

            result = response.json()

            if result.get("code") != "0":
                raise Exception(result.get("msg"))

            return result.get("data", [])

        except requests.RequestException:

            if attempt == 2:
                raise

            time.sleep(2 * (attempt + 1))


def get_top_coins():

    print("\nDISCOVERING OKX MARKETS...")

    tickers = api(
        "/market/tickers",
        {"instType": "SWAP"}
    )

    markets = []

    for ticker in tickers:

        symbol = ticker["instId"]

        if not symbol.endswith("-USDT-SWAP"):
            continue

        try:

            price = float(ticker["last"])
            volume = float(
                ticker.get("volCcyQuote24h", 0)
            )

            if price <= 0 or volume <= 0:
                continue

            markets.append({
                "symbol": symbol,
                "price": price,
                "volume": volume
            })

        except (ValueError, TypeError):
            continue

    markets.sort(
        key=lambda x: x["volume"],
        reverse=True
    )

    selected = markets[:TOP_COINS]

    print("TOTAL ELIGIBLE MARKETS:", len(markets))
    print("SELECTED COINS:", len(selected))

    return selected


def get_candles(symbol, timeframe):

    data = api(
        "/market/candles",
        {
            "instId": symbol,
            "bar": timeframe,
            "limit": "100"
        }
    )

    candles = []

    for c in reversed(data):

        # Use completed candles only
        if len(c) < 9 or c[8] != "1":
            continue

        candles.append({
            "open": float(c[1]),
            "high": float(c[2]),
            "low": float(c[3]),
            "close": float(c[4]),
            "volume": float(c[7])
        })

    if len(candles) < 51:
        raise Exception("Insufficient completed candles")

    return candles


def ema(values, period):

    if len(values) < period:
        return None

    multiplier = 2 / (period + 1)

    result = sum(values[:period]) / period

    for value in values[period:]:

        result = (
            value * multiplier
            + result * (1 - multiplier)
        )

    return result


def rsi(values, period=14):

    changes = [
        values[i] - values[i - 1]
        for i in range(1, len(values))
    ]

    gains = [max(x, 0) for x in changes[-period:]]
    losses = [max(-x, 0) for x in changes[-period:]]

    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period

    if avg_loss == 0:
        return 100

    rs = avg_gain / avg_loss

    return 100 - (100 / (1 + rs))


def atr(candles, period=14):

    ranges = []

    for i in range(1, len(candles)):

        current = candles[i]
        previous = candles[i - 1]

        tr = max(
            current["high"] - current["low"],
            abs(current["high"] - previous["close"]),
            abs(current["low"] - previous["close"])
        )

        ranges.append(tr)

    return sum(ranges[-period:]) / period


def analyze(candles):

    closes = [c["close"] for c in candles]

    price = closes[-1]

    fast = ema(closes, 20)
    slow = ema(closes, 50)

    strength = rsi(closes)
    volatility = atr(candles)

    if price > fast and fast > slow:
        trend = "BULLISH"

    elif price < fast and fast < slow:
        trend = "BEARISH"

    else:
        trend = "NEUTRAL"

    recent = candles[-30:]

    high = max(c["high"] for c in recent)
    low = min(c["low"] for c in recent)

    previous_high = max(
        c["high"] for c in candles[-6:-1]
    )

    previous_low = min(
        c["low"] for c in candles[-6:-1]
    )

    last = candles[-1]

    bullish_sweep = (
        last["low"] < previous_low
        and last["close"] > previous_low
    )

    bearish_sweep = (
        last["high"] > previous_high
        and last["close"] < previous_high
    )

    volumes = [c["volume"] for c in candles[-21:-1]]

    average_volume = sum(volumes) / len(volumes)

    volume_spike = (
        candles[-1]["volume"] > average_volume * 1.5
    )

    return {
        "trend": trend,
        "rsi": strength,
        "atr": volatility,
        "high": high,
        "low": low,
        "bullish_sweep": bullish_sweep,
        "bearish_sweep": bearish_sweep,
        "volume_spike": volume_spike
    }


def generate_signal(price, btc, m15, h1, h4):

    long_score = 0
    short_score = 0

    if h4["trend"] == "BULLISH":
        long_score += 2

    if h1["trend"] == "BULLISH":
        long_score += 2

    if m15["trend"] == "BULLISH":
        long_score += 1

    if btc == "BULLISH":
        long_score += 1

    if m15["rsi"] > 50:
        long_score += 1

    if m15["bullish_sweep"]:
        long_score += 1

    if m15["volume_spike"]:
        long_score += 1

    if h4["trend"] == "BEARISH":
        short_score += 2

    if h1["trend"] == "BEARISH":
        short_score += 2

    if m15["trend"] == "BEARISH":
        short_score += 1

    if btc == "BEARISH":
        short_score += 1

    if m15["rsi"] < 50:
        short_score += 1

    if m15["bearish_sweep"]:
        short_score += 1

    if m15["volume_spike"]:
        short_score += 1

    volatility = m15["atr"]

    if (
        long_score >= 6
        and long_score > short_score
        and m15["rsi"] < 70
    ):

        entry_low = price - volatility * 0.25
        entry_high = price + volatility * 0.25

        sl = entry_low - volatility * 1.5

        risk = entry_high - sl

        return {
            "signal": "LONG",
            "score": long_score,
            "entry": (entry_low, entry_high),
            "sl": sl,
            "tp1": entry_high + risk * 1.5,
            "tp2": entry_high + risk * 2.5
        }

    if (
        short_score >= 6
        and short_score > long_score
        and m15["rsi"] > 30
    ):

        entry_low = price - volatility * 0.25
        entry_high = price + volatility * 0.25

        sl = entry_high + volatility * 1.5

        risk = sl - entry_low

        return {
            "signal": "SHORT",
            "score": short_score,
            "entry": (entry_low, entry_high),
            "sl": sl,
            "tp1": entry_low - risk * 1.5,
            "tp2": entry_low - risk * 2.5
        }

    return {
        "signal": "WAIT",
        "score": max(long_score, short_score)
    }


def scan_coin(coin, btc_trend):

    symbol = coin["symbol"]
    price = coin["price"]

    analyses = {}

    for timeframe in TIMEFRAMES:

        candles = get_candles(symbol, timeframe)

        analyses[timeframe] = analyze(candles)

        time.sleep(0.15)

    m15 = analyses["15m"]
    h1 = analyses["1H"]
    h4 = analyses["4H"]

    signal = generate_signal(
        price,
        btc_trend,
        m15,
        h1,
        h4
    )

    return {
        "symbol": symbol,
        "price": price,
        "volume": coin["volume"],
        "m15": m15,
        "h1": h1,
        "h4": h4,
        **signal
    }


def main():

    print("=" * 65)
    print("SHIMAYAM CRYPTO SCANNER V2.1")
    print("EXCHANGE: OKX")
    print("TOP 50 MARKET INTELLIGENCE")
    print("=" * 65)

    print("SCAN TIME:", datetime.now(timezone.utc))

    coins = get_top_coins()

    btc_candles = get_candles(
        "BTC-USDT-SWAP",
        "1H"
    )

    btc_trend = analyze(btc_candles)["trend"]

    print("\nBTC MARKET TREND:", btc_trend)

    results = []

    print("\nSCANNING TOP 50 COINS...")

    with ThreadPoolExecutor(max_workers=5) as executor:

        futures = {
            executor.submit(scan_coin, coin, btc_trend): coin
            for coin in coins
        }

        for future in as_completed(futures):

            coin = futures[future]

            try:

                result = future.result()

                results.append(result)

                print(
                    "SCANNED:",
                    result["symbol"],
                    "|",
                    result["signal"],
                    "| SCORE:",
                    result["score"]
                )

            except Exception as error:

                print(
                    "ERROR:",
                    coin["symbol"],
                    error
                )

    bullish = sorted(
        [x for x in results if x["signal"] == "LONG"],
        key=lambda x: x["score"],
        reverse=True
    )

    bearish = sorted(
        [x for x in results if x["signal"] == "SHORT"],
        key=lambda x: x["score"],
        reverse=True
    )

    print("\n" + "=" * 65)
    print("TOP 10 BULLISH OPPORTUNITIES")
    print("=" * 65)

    for item in bullish[:10]:

        print("\n", item["symbol"])
        print("Price:", item["price"])
        print("Score:", item["score"], "/9")
        print("Entry:", item["entry"])
        print("SL:", item["sl"])
        print("TP1:", item["tp1"])
        print("TP2:", item["tp2"])

    print("\n" + "=" * 65)
    print("TOP 10 BEARISH OPPORTUNITIES")
    print("=" * 65)

    for item in bearish[:10]:

        print("\n", item["symbol"])
        print("Price:", item["price"])
        print("Score:", item["score"], "/9")
        print("Entry:", item["entry"])
        print("SL:", item["sl"])
        print("TP1:", item["tp1"])
        print("TP2:", item["tp2"])

    print("\n" + "=" * 65)
    print("SCAN SUMMARY")
    print("=" * 65)

    print("Markets selected:", len(coins))
    print("Successfully analyzed:", len(results))
    print("Bullish signals:", len(bullish))
    print("Bearish signals:", len(bearish))
    print("WAIT signals:", sum(
        1 for x in results if x["signal"] == "WAIT"
    ))

    print("\nSHIMAYAM SCANNER V2.1 COMPLETED")


if __name__ == "__main__":
    main()
