import requests
from datetime import datetime, timezone

      - name: Run Crypto Scanner
        env:
          EXCHANGE: bybit
        run: python Scanner.py

WATCHLIST = [
    "BTCUSDT", "ETHUSDT", "SOLUSDT",
    "BNBUSDT", "XRPUSDT", "SUIUSDT",
    "TAOUSDT", "SEIUSDT", "HYPEUSDT"
]


def scan_market():
    print("=" * 60)
    print("SHIMAYAM CRYPTO SCANNER")
    print("=" * 60)

    print("Scan time:", datetime.now(timezone.utc))

    try:
        # BYBIT API
BYBIT_URL = "https://api.bybit.com/v5/market/tickers"

response = requests.get(
    BYBIT_URL,
    params={"category": "linear"},
    timeout=20
)

response.raise_for_status()

data = response.json()

if data["retCode"] != 0:
    raise Exception(data["retMsg"])

market_data = data["result"]["list"]

for coin in market_data:
    symbol = coin["symbol"]

    if symbol not in WATCHLIST:
        continue

    change = float(coin["price24hPcnt"]) * 100
    volume = float(coin["turnover24h"])
    price = float(coin["lastPrice"])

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
