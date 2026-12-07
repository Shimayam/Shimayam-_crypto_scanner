import requests
from datetime import datetime, timezone

BYBIT_URL = "https://api.bybit.com/v5/market/tickers"

WATCHLIST = [
"BTCUSDT", "ETHUSDT", "SOLUSDT",
"BNBUSDT", "XRPUSDT", "SUIUSDT",
"TAOUSDT", "SEIUSDT", "HYPEUSDT"
]

def scan_market():
    print("=" * 60)
    print("SHIMAYAM CRYPTO SCANNER")
    print("=" * 60)

print("Exchange: BYBIT")
print("Scan time:", datetime.now(timezone.utc))

    try:
        response = requests.get(
            BYBIT_URL,
            params={"category": "linear"},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=20
        )

        print("HTTP Status:", response.status_code)
        print("Response:", response.text[:1000])

        response.raise_for_status()

        data = response.json()
    )

    print("HTTP Status:", response.status_code)
print("Response:", response.text[:1000])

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
