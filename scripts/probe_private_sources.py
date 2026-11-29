"""Check free-plan symbol entitlement, printing counts and dates only."""

import json
import os
from datetime import datetime, timezone
from urllib.parse import urlencode

from update_market import download

ETFS = ("VOO", "QQQM", "SOXQ")
CAPS = {"Twelve Data": 3, "Alpha Vantage": 3, "Massive": 1}


class ProbeBudget:
    def __init__(self, maximum):
        self.remaining = maximum

    def request(self, url, fetch=download):
        if self.remaining <= 0:
            raise ValueError("probe request budget exhausted")
        self.remaining -= 1
        return json.loads(fetch(url))


def results_for(provider, data):
    if provider == "Twelve Data":
        return {row["datetime"] for row in data.get("values", []) if row.get("close")}
    if provider == "Alpha Vantage":
        return {day for day, row in data.get("Time Series (Daily)", {}).items() if row.get("4. close")}
    return {datetime.fromtimestamp(row["t"] / 1000, timezone.utc).date().isoformat()
            for row in data.get("results", []) if row.get("c")}


def requests(provider, key):
    if provider == "Twelve Data":
        for symbol in ETFS:
            yield symbol, "https://api.twelvedata.com/time_series?" + urlencode(
                {"symbol": symbol, "interval": "1day", "outputsize": 7, "apikey": key})
    elif provider == "Alpha Vantage":
        for symbol in ETFS:
            yield symbol, "https://www.alphavantage.co/query?" + urlencode(
                {"symbol": symbol, "function": "TIME_SERIES_DAILY", "outputsize": "compact", "apikey": key})
    else:
        from update_market import calendar, expected_sessions
        first, last = expected_sessions(calendar("us"), "us", datetime.now(timezone.utc))
        yield "NDX", f"https://api.massive.com/v2/aggs/ticker/I:NDX/range/1/day/{first}/{last}?" + urlencode({"apiKey": key})


def main():
    for provider, variable in (("Twelve Data", "TWELVE_DATA_API_KEY"),
                               ("Alpha Vantage", "ALPHA_VANTAGE_API_KEY"), ("Massive", "MASSIVE_API_KEY")):
        key = os.environ.get(variable)
        if not key:
            print(f"{provider}: credential missing")
            continue
        budget = ProbeBudget(CAPS[provider])
        for symbol, url in requests(provider, key):
            try:
                dates = sorted(results_for(provider, budget.request(url)))
            except (OSError, KeyError, ValueError, TypeError) as error:
                print(f"{provider} {symbol}: request stopped ({type(error).__name__})")
                break
            if not dates:
                print(f"{provider} {symbol}: no price bars; stopping this provider")
                break
            print(f"{provider} {symbol}: {len(dates)} candidate close dates; latest {dates[-2:]}")


if __name__ == "__main__":
    main()
