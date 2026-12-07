import requests
from datetime import datetime, timezone

# =====================================================
# SHIMAYAM CRYPTO SCANNER V3.0
# EXCHANGE: OKX
# TOP 50 MARKET INTELLIGENCE
# =====================================================

BASE_URLS = [
    "https://www.okx.com",
    "https://openapi.okx.com"
]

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

TOP_MARKETS = 50
TIMEOUT = 20


def get_markets():

    for base_url in BASE_URLS:

        try:
            url = f"{base_url}/api/v5/market/tickers"

            response = requests.get(
                url,
                params={"instType": "SWAP"},
                timeout=TIMEOUT
            )

            response.raise_for_status()

            result = response.json()

            if result.get("code") != "0":
                print("OKX API ERROR:", result)
                continue

            markets = result.get("data", [])

            if markets:
                print("OKX CONNECTION SUCCESSFUL")
                print("API:", base_url)
                return markets

        except requests.RequestException as error:
            print(f"Connection failed: {error}")

        except ValueError as error:
            print(f"Invalid API response: {error}")

    return []


def analyze_market(ticker):

    try:
        symbol = ticker["instId"]

        if not symbol.endswith("-USDT-SWAP"):
            return None

        last_price = float(ticker["last"])
        open_price = float(ticker["open24h"])
        volume = float(ticker["volCcy24h"])

        if last_price <= 0 or open_price <= 0:
            return None

        change = (
            (last_price - open_price) / open_price
        ) * 100

        if change > 0:
            signal = "BULLISH"
        elif change < 0:
            signal = "BEARISH"
        else:
            signal = "NEUTRAL"

        return {
            "symbol": symbol,
            "price": last_price,
            "change": change,
            "volume": volume,
            "signal": signal
        }

    except (KeyError, ValueError, TypeError):
        return None


def btc_trend(markets):

    for ticker in markets:

        if ticker.get("instId") == "BTC-USDT-SWAP":

            market = analyze_market(ticker)

            if market:

                if market["change"] > 0:
                    return "BULLISH"

                elif market["change"] < 0:
                    return "BEARISH"

                return "NEUTRAL"

    return "UNAVAILABLE"


def scan_market():

    print("=" * 65)
    print("SHIMAYAM CRYPTO SCANNER V3.0")
    print("EXCHANGE: OKX")
    print("TOP 50 MARKET INTELLIGENCE")
    print("=" * 65)

    print(
        "SCAN TIME:",
        datetime.now(timezone.utc).strftime(
            "%Y-%m-%d %H:%M:%S UTC"
        )
    )

    print("\nDISCOVERING OKX MARKETS...\n")

    raw_markets = get_markets()

    if not raw_markets:
        print("ERROR: NO MARKETS RECEIVED FROM OKX.")
        return

    analyzed = []

    for ticker in raw_markets:

        market = analyze_market(ticker)

        if market:
            analyzed.append(market)

    print("TOTAL ELIGIBLE MARKETS:", len(analyzed))

    if not analyzed:
        print("NO ELIGIBLE USDT PERPETUAL MARKETS FOUND.")
        return

    analyzed.sort(
        key=lambda x: x["volume"],
        reverse=True
    )

    selected = analyzed[:TOP_MARKETS]

    print("SELECTED COINS:", len(selected))

    print("\nBTC MARKET TREND:", btc_trend(raw_markets))

    print("\n" + "=" * 65)
    print("TOP 50 MARKET INTELLIGENCE")
    print("=" * 65)

    print(
        f"{'SYMBOL':22} "
        f"{'PRICE':14} "
        f"{'24H CHANGE':12} "
        f"{'SIGNAL':10}"
    )

    print("-" * 65)

    for market in selected:

        print(
            f"{market['symbol']:22} "
            f"{market['price']:<14.6f} "
            f"{market['change']:>+9.2f}% "
            f"{market['signal']:10}"
        )

    print("\n" + "=" * 65)
    print("WATCHLIST ANALYSIS")
    print("=" * 65)

    market_lookup = {
        market["symbol"]: market
        for market in analyzed
    }

    for symbol in WATCHLIST:

        market = market_lookup.get(symbol)

        if market:

            print(
                f"{symbol:22} "
                f"Price: {market['price']:<14.6f} "
                f"Change: {market['change']:+.2f}% "
                f"Signal: {market['signal']}"
            )

        else:
            print(symbol, "- MARKET NOT AVAILABLE")

    print("\n" + "=" * 65)
    print("SCAN COMPLETED SUCCESSFULLY")
    print("=" * 65)


if __name__ == "__main__":

    try:
        scan_market()

    except Exception as error:
        print("SCANNER ERROR:", error)
