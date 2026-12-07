import requests
from datetime import datetime, timezone

OKX_URL = "https://openapi.okx.com/api/v5/market/tickers"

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


def scan_market():

    print("=" * 65)
    print("SHIMAYAM CRYPTO SCANNER")
    print("EXCHANGE: OKX")
    print("=" * 65)

    print("Scan time:", datetime.now(timezone.utc))

    try:
        response = requests.get(
            OKX_URL,
            params={"instType": "SWAP"},
            headers={"User-Agent": "Shimayam-Crypto-Scanner/1.0"},
            timeout=30
        )

        print("HTTP Status:", response.status_code)

        response.raise_for_status()

        result = response.json()

        if result.get("code") != "0":
            raise Exception(
                f"OKX API Error: {result.get('msg')}"
            )

        market_data = {
            item["instId"]: item
            for item in result.get("data", [])
        }

        print("\nMARKET ANALYSIS")
        print("-" * 65)

        for symbol in WATCHLIST:

            ticker = market_data.get(symbol)

            if not ticker:
                print(f"{symbol}: DATA NOT AVAILABLE")
                continue

            price = float(ticker["last"])
            change = float(ticker["last"]) / float(ticker["open24h"]) - 1
            change_percent = change * 100

            volume = float(ticker["volCcy24h"])

            print(f"\nCOIN: {symbol}")
            print(f"Price: {price}")
            print(f"24H Change: {change_percent:.2f}%")
            print(f"24H Volume: {volume:.2f} USDT")

            if change_percent > 3:
                print("SIGNAL: BULLISH MOMENTUM")

            elif change_percent < -3:
                print("SIGNAL: BEARISH MOMENTUM")

            else:
                print("SIGNAL: NEUTRAL")

        print("\n" + "=" * 65)
        print("SCAN COMPLETED SUCCESSFULLY")
        print("=" * 65)

    except requests.exceptions.RequestException as error:
        print("NETWORK ERROR:", error)
        raise

    except Exception as error:
        print("SCANNER ERROR:", error)
        raise


if __name__ == "__main__":
    scan_market()
    
