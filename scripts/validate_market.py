"""Validate snapshots independently of network access."""
import json
import re
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

SYMBOLS = {"tw": ("TAIEX", "0050"), "us": ("SPX", "NDX", "SOX", "DJIA", "VOO", "QQQM", "SOXQ", "VIX")}
KEYS = ("open", "high", "low", "close")
GRADES = {"official", "cross_checked", "candidate"}
BASES = {symbol: "split_adjusted" if symbol in {"VOO", "QQQM", "SOXQ"} else "price_index"
         for symbol in (*SYMBOLS["tw"], *SYMBOLS["us"])}
BASES["0050"] = "as_traded"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def day(value):
    require(isinstance(value, str) and bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)), "invalid date")
    return date.fromisoformat(value)


def price(value):
    require(isinstance(value, str) and bool(re.fullmatch(r"[0-9]{1,12}(\.[0-9]{1,12})?", value)), "invalid price format")
    result = Decimal(value)
    require(result > 0, "price must be positive")
    return result


def keys(symbol):
    return ("close",) if symbol == "VIX" else KEYS


def row_values(symbol, row):
    require({"date", "close"} <= row.keys() <= {"date", *keys(symbol)}, f"{symbol}: unexpected row fields")
    day(row["date"])
    values = {key: price(row[key]) for key in keys(symbol) if key in row}
    o, h, l, c = (values.get(key) for key in KEYS)
    traded = [value for value in (o, c) if value is not None]
    require((l is None or l <= min(traded)) and (h is None or max(traded) <= h), f"{symbol}: invalid OHLC")
    return values


def iso_time(value):
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")


def validate(snapshot, complete=False):
    require(set(snapshot) == {"version", "updated_at", "markets"} and snapshot["version"] == 3 and set(snapshot["markets"]) == set(SYMBOLS), "invalid snapshot version or markets")
    if snapshot["updated_at"] is not None:
        iso_time(snapshot["updated_at"])
    count = 0
    for market, symbols in SYMBOLS.items():
        group = snapshot["markets"][market]
        require(set(group) == {"attempted_at", "expected_dates", "instruments"}, "unexpected market fields")
        require(set(group["instruments"]) == set(symbols), f"{market}: unexpected symbols")
        expected = group["expected_dates"]
        require(expected == [] or (len(expected) == 2 and day(expected[0]) < day(expected[1])), "invalid expected sessions")
        if group["attempted_at"] is not None:
            require(snapshot["updated_at"] and iso_time(group["attempted_at"]) <= iso_time(snapshot["updated_at"]), "invalid attempt time")
        for symbol, item in group["instruments"].items():
            require(set(item) == {"quote", "issue"}, "unexpected instrument fields")
            quote = item["quote"]
            require(item["issue"] in {"pending", "source_unconfigured", "source_failed", "source_conflict", "session_pending", None}, "invalid issue")
            if quote is None:
                require(item["issue"] is not None, "missing issue")
                continue
            require(set(quote) == {"rows", "sources", "grade", "basis", "session", "ath", "verified_at"}, "unexpected quote fields")
            require(quote["session"] == "regular", "only regular sessions are publishable")
            require(quote["basis"] == BASES[symbol], "unexpected price basis")
            require(quote["grade"] in GRADES, "invalid verification grade")
            sources = quote["sources"]
            require(isinstance(sources, list) and all(isinstance(s, str) and re.fullmatch(r"[\w .&-]{1,64}", s) for s in sources), "invalid source names")
            require(len(set(s.casefold() for s in sources)) == len(sources) == (2 if quote["grade"] == "cross_checked" else 1), "invalid source count")
            require(group["attempted_at"] and iso_time(quote["verified_at"]) <= iso_time(group["attempted_at"]), "invalid quote verification time")
            rows = quote["rows"]
            require(1 <= len(rows) <= 2, "one or two sessions required")
            for row in rows:
                count += len(row_values(symbol, row))
            dates = [row["date"] for row in rows]
            require(dates == sorted(set(dates)) and expected and dates[-1] <= expected[-1], "invalid quote dates")
            if item["issue"] is None:
                require(dates == expected[-len(dates):], "quote must match expected dates")
            ath = quote["ath"]
            if symbol == "VIX":
                require(ath is None, "VIX has no ATH baseline")
            elif ath is not None:
                fields = {"start", "date", "close", "verified"}
                require(set(ath) in (fields, fields | {"coverage"}), "unexpected ATH fields")
                if "coverage" in ath:
                    require(market == "tw" and ath["verified"] is False and
                            ath["coverage"] in {"calendar_matched", "observations_only"}, "invalid reference coverage")
                require(day(ath["start"]) <= day(ath["date"]) <= day(dates[-1]), "invalid ATH dates")
                require(type(ath["verified"]) is bool, "invalid ATH status")
                require(price(ath["close"]) >= max(price(row["close"]) for row in rows), "ATH below current closes")
    if complete:
        require(count == 74, f"expected 74 core values, got {count}")
    return count


def coverage(snapshot):
    values = validate(snapshot)
    dual = 0
    strategy = 0
    for group in snapshot["markets"].values():
        for symbol, item in group["instruments"].items():
            quote = item["quote"]
            if quote is None or item["issue"] is not None:
                continue
            dual += len(quote["rows"]) == 2
            strategy += (symbol != "VIX" and quote["grade"] in {"official", "cross_checked"}
                         and bool(quote["ath"] and quote["ath"]["verified"]))
    return values, strategy, dual


if __name__ == "__main__":
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "v3/market_snapshot.json")
    snapshot = json.loads(path.read_text(encoding="utf-8"))
    count, strategy, dual = coverage(snapshot)
    if "--complete" in sys.argv[2:]:
        require(count == 74, f"expected 74 core values, got {count}")
    print(f"Core values: {count}/74. Strategy ready: {strategy}/9. Current close pairs: {dual}/10.")
