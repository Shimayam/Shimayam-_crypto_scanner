import requests
from datetime import datetime, timezone

BINANCE_URL = "https://api.binance.com/api/v3/ticker/24hr"

WATCHLIST = [
    "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
    "BNBUSDT",
    "XRPUSDT",
    "SUIUSDT",
    "TAOUSDT",
    "SEIUSDT",
    "HYPEUSDT"
]


def scan_market():
    print("=" * 60)
    print("       SHIMAYAM CRYPTO SCANNER")
    print("=" * 60)

    print("Scan time:", datetime.now(timezone.utc))

    try:
        response = requests.get(BINANCE_URL, timeout=20)
        response.raise_for_status()

        market_data = response.json()

        for coin in market_data:
            symbol = coin["symbol"]

            if symbol not in WATCHLIST:
                continue

            change = float(coin["priceChangePercent"])
            volume = float(coin["quoteVolume"])
            price = float(coin["lastPrice"])

            direction = (
                "BULLISH WATCH" if change > 0
                else "BEARISH WATCH" if change < 0
                else "NEUTRAL"
            )

            print(
                f"{symbol} | {direction} | "
                f"Price: {price} | "
                f"24h Change: {change:.2f}% | "
                f"Volume: {volume:.0f} USDT"
            )

    except Exception as error:
        print("Scanner error:", error)


if __name__ == "__main__":
    scan_market()
