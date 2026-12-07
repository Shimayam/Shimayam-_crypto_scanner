import requests
from datetime import datetime, timezone

# BYBIT API
BYBIT_URL = "https://api.bybit.com/v5/market/tickers"

# COINS TO MONITOR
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
    print("SHIMAYAM CRYPTO SCANNER")
    print("EXCHANGE: BYBIT")
    print("=" * 60)

    print("Scan time:", datetime.now(timezone.utc))

    try:

        response = requests.get(
            BYBIT_URL,
            params={"category": "linear"},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=30
        )

        print("HTTP Status:", response.status_code)

        response.raise_for_status()

        data = response.json()

        if data.get("retCode") != 0:
            print("Bybit API Error:", data.get("retMsg"))
            return

        market_data = data["result"]["list"]

        found_coins = []

        for coin in market_data:

            symbol = coin["symbol"]

            if symbol not in WATCHLIST:
                continue

            price = float(coin["lastPrice"])

            change = float(coin["price24hPcnt"]) * 100

            volume = float(coin["turnover24h"])

            direction = (
                "BULLISH WATCH" if change > 0
                else "BEARISH WATCH" if change < 0
                else "NEUTRAL"
            )

            found_coins.append(symbol)

            print("-" * 60)
            print("COIN:", symbol)
            print("PRICE:", price)
            print("24H CHANGE:", round(change, 2), "%")
            print("24H TURNOVER:", round(volume, 2), "USDT")
            print("MARKET DIRECTION:", direction)

        missing = set(WATCHLIST) - set(found_coins)

        if missing:
            print("-" * 60)
            print("COINS NOT FOUND:", ", ".join(sorted(missing)))

        print("=" * 60)
        print("SCAN COMPLETED")
        print("=" * 60)

    except requests.exceptions.HTTPError as error:
        print("HTTP ERROR:", error)

    except requests.exceptions.RequestException as error:
        print("CONNECTION ERROR:", error)

    except Exception as error:
        print("SCANNER ERROR:", error)


if __name__ == "__main__":
    scan_market()
