"""Fetch completed regular-session quotes and publish them atomically."""
import argparse
import csv
import io
import json
import logging
import os
import re
import tempfile
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from time import sleep
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from validate_market import BASES, SYMBOLS, day, keys, price, require, row_values, validate

TWSE = "https://www.twse.com.tw"
CBOE = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
PATH = Path(__file__).resolve().parents[1] / "v3/market_snapshot.json"
# 0050 resumed trading after its 2025 split. Use only post-split observations.
FIRST_0050_ON_CURRENT_BASIS = date(2025, 6, 18)
TW_HISTORY_START = {"TAIEX": date(2024, 1, 1), "0050": FIRST_0050_ON_CURRENT_BASIS}
# Latest acceptable start for a claim of full history. Some index histories
# extend before the calendar we can validate and will retain reference status.
HISTORY_CUTOFF = {
    "SPX": "1957-03-04", "NDX": "1985-01-31", "SOX": "1993-12-01",
    "DJIA": "1896-05-26", "VOO": "2010-09-09", "QQQM": "2020-10-13",
    "SOXQ": "2021-06-11",
}
LOG = logging.getLogger(__name__)


class SourceConflict(ValueError):
    pass


def stamp(now):
    return now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def blank():
    return {"version": 3, "updated_at": None, "markets": {
        market: {"attempted_at": None, "expected_dates": [], "instruments": {
            symbol: {"quote": None, "issue": "pending"} for symbol in symbols
        }} for market, symbols in SYMBOLS.items()
    }}


def calendar(market):
    # Imported only for live runs, so offline schema and simulator tests run without network dependencies.
    import exchange_calendars as xcals
    return xcals.get_calendar({"tw": "XTAI", "us": "XNYS"}[market], start="1990-01-01")


def expected_sessions(exchange, market, now):
    local_day = now.astimezone(ZoneInfo("Asia/Taipei" if market == "tw" else "America/New_York")).date()
    sessions = exchange.sessions_in_range(local_day - timedelta(days=30), local_day)
    completed = [s.date().isoformat() for s in sessions if exchange.session_close(s) <= now]
    require(len(completed) >= 2, "calendar must provide two completed sessions")
    return completed[-2:]


def download(url):
    require(urlsplit(url).scheme == "https", "HTTPS is required")
    request = Request(url, headers={"User-Agent": "BUY-THE-DIP-market-monitor/3.0"})
    with urlopen(request, timeout=25) as response:
        require(urlsplit(response.url).scheme == "https", "unsafe redirect")
        content = response.read(25_000_001)
    require(len(content) <= 25_000_000, "response exceeds limit")
    return content.decode("utf-8-sig")


def numeric(value):
    result = format(Decimal(value.strip().replace(",", "")), "f")
    price(result)
    return result


def roc_day(value):
    year, month, date_number = map(int, value.split("/"))
    return date(year + 1911, month, date_number).isoformat()


def parse_twse(symbol, payload):
    require(payload["stat"] == "OK" and isinstance(payload["data"], list), "TWSE rejected request")
    fields = payload["fields"]
    english = symbol == "TAIEX" and "Date" in fields
    date_col = fields.index("Date" if english else "日期")
    if english:
        names = ("Opening Index", "Highest Index", "Lowest Index", "Closing Index")
    elif symbol == "TAIEX":
        names = ("開盤指數", "最高指數", "最低指數", "收盤指數")
    else:
        names = ("開盤價", "最高價", "最低價", "收盤價")
    columns = {key: fields.index(name) for key, name in zip(keys(symbol), names) if name in fields}
    require("close" in columns, "TWSE close column missing")
    rows = []
    for values in payload["data"]:
        if values[columns["close"]].strip() in {"", "--", "---"}:
            continue
        session = (date.fromisoformat(values[date_col].strip().replace("/", "-")).isoformat()
                   if english else roc_day(values[date_col]))
        rows.append(quote_row(symbol, session, {key: values[column] for key, column in columns.items()}))
    return rows


def quote_row(symbol, session, value):
    row = {"date": session, "close": numeric(value["close"])}
    for key in ("open", "high", "low"):
        try:
            raw = value.get(key)
            if raw is not None:
                row[key] = numeric(raw)
        except (ValueError, ArithmeticError):
            continue
    try:
        row_values(symbol, row)
        return row
    except ValueError:
        close_only = {"date": session, "close": row["close"]}
        row_values(symbol, close_only)
        return close_only


def month_list(start, end):
    month = start.replace(day=1)
    while month <= end:
        yield month
        month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)


def twse_month(symbol, month):
    params = {"date": month.strftime("%Y%m%d"), "response": "json"}
    routes = ("/rwd/zh/TAIEX/MI_5MINS_HIST", "/rwd/en/TAIEX/MI_5MINS_HIST")
    if symbol == "0050":
        params["stockNo"] = "0050"
        routes = ("/rwd/zh/afterTrading/STOCK_DAY", "/exchangeReport/STOCK_DAY")
    for index, route in enumerate(routes):
        try:
            # The alternate TWSE route uses its legacy response/date query order.
            query = urlencode({"response": params["response"], **params} if index and symbol == "0050" else params)
            payload = json.loads(download(f"{TWSE}{route}?{query}"))
            rows = parse_twse(symbol, payload)
            require(rows and all(day(row["date"]).replace(day=1) == month for row in rows),
                    "TWSE response is empty or from another month")
            for row in rows:
                row_values(symbol, row)
            require(len({row["date"] for row in rows}) == len(rows), "duplicate day in TWSE month")
            return rows
        except (ValueError, KeyError, OSError, TypeError, ArithmeticError):
            LOG.warning("%s: TWSE %s endpoint unavailable or rejected", symbol, month.isoformat())
        sleep(2)
    raise ValueError("monthly TWSE observations unavailable")


def twse_rows(symbol, expected, old, backfill=False):
    latest = day(expected[-1])
    previous = day(expected[0])
    start = TW_HISTORY_START[symbol]
    if old and not backfill:
        start = max(start, min(previous, day(old["rows"][-1]["date"])))
    for index, month in enumerate(reversed(list(month_list(start, latest)))):
        if index:
            sleep(2)
        try:
            rows = twse_month(symbol, month)
        except ValueError:
            if month >= previous.replace(day=1):
                raise
            # Older gaps constrain the reference coverage, not the current pair.
            continue
        yield from (row for row in rows if start <= day(row["date"]))


def cboe_rows(expected):
    recent = day(expected[0])
    for record in csv.DictReader(io.StringIO(download(CBOE))):
        session = datetime.strptime(record["DATE"], "%m/%d/%Y").date()
        if session >= recent and session.isoformat() in expected:
            yield {"date": session.isoformat(), "close": numeric(record["CLOSE"])}


def licensed_rows(text, symbol):
    reader = csv.DictReader(io.StringIO(text))
    mandatory = {"symbol", "date", "session", "basis", "close"}
    require(reader.fieldnames is not None and mandatory <= set(reader.fieldnames) <=
            mandatory | set(keys(symbol)), "incorrect licensed feed columns")
    for record in reader:
        require(record["symbol"] == symbol, "unexpected symbol in feed")
        if record["session"] != "regular":
            continue
        require(record["basis"] == BASES[symbol], "incorrect licensed feed basis")
        yield quote_row(symbol, record["date"], record)


def history(symbol, rows, latest, exchange, earliest=None, *, strict_calendar=True):
    result = {}
    for row in rows:
        row_values(symbol, row)
        session = day(row["date"])
        if session > latest or (earliest is not None and session < earliest):
            continue
        require(row["date"] not in result, "duplicate regular session")
        result[row["date"]] = row
    if result and strict_calendar:
        valid = calendar_dates(exchange, min(result), max(result))
        require(result.keys() <= valid, "non-trading date in feed")
    return result


def calendar_dates(exchange, start, end):
    return {session.date().isoformat() for session in exchange.sessions_in_range(day(start), day(end))}


def current_rows(rows, expected):
    require(expected[-1] in rows, "latest expected close missing")
    return [rows[session] for session in expected if session in rows]


def match(first, second):
    return first["date"] == second["date"] and price(first["close"]) == price(second["close"])


def agreed_row(symbol, first, second):
    return {key: first[key] for key in ("date", *keys(symbol))
            if key in {"date", "close"} or key in first and key in second and price(first[key]) == price(second[key])}


def peak(rows, start, verified):
    highest = max(price(row["close"]) for row in rows.values())
    record = min((row for row in rows.values() if price(row["close"]) == highest), key=lambda row: row["date"])
    return {"start": start, "date": record["date"], "close": record["close"], "verified": verified}


def twse_peak(rows, old, exchange):
    start = min(rows)
    gap_free = calendar_dates(exchange, start, max(rows)) == rows.keys()
    if old and old["ath"]:
        baseline = old["ath"]
        last = old["rows"][-1]["date"]
        old_day = baseline["date"]
        bridged = last in rows and match(rows[last], old["rows"][-1])
        corrected_peak = old_day in rows and price(rows[old_day]["close"]) != price(baseline["close"])
        if corrected_peak:
            # Only replace a corrected maximum if the full prior interval was reviewed.
            require(calendar_dates(exchange, baseline["start"], max(rows)) <= rows.keys(),
                    "older reference peak correction needs a full history rebuild")
        elif old_day not in rows:
            rows = {**rows, old_day: {"date": old_day, "close": baseline["close"]}}
        old_start = baseline["start"]
        if old_start < start:
            gap_free = gap_free and bridged and baseline.get("coverage") == "calendar_matched"
            start = old_start
    return {**peak(rows, start, False), "coverage": "calendar_matched" if gap_free else "observations_only"}


def configured_feed(config, symbol, latest, exchange):
    require(isinstance(config["provider"], str) and bool(re.fullmatch(r"[\w .&-]{1,64}", config["provider"])), "invalid provider identity")
    rows = licensed_rows(download(config["url"]), symbol)
    return history(symbol, rows, latest, exchange, exchange.first_session.date())


def host_family(url):
    host = urlsplit(url).hostname
    require(host, "missing provider host")
    labels = host.rstrip(".").split(".")
    length = 3 if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in {"co", "com", "net", "org"} else 2
    return ".".join(labels[-length:])


def us_quote(symbol, expected, exchange, feeds):
    if not feeds:
        return None
    require(len(feeds) <= 2, "at most two licensed providers per symbol")
    providers = [item["provider"].strip().casefold() for item in feeds]
    hosts = [host_family(item["url"]) for item in feeds]
    require(len(set(providers)) == len(set(hosts)) == len(feeds), "independent providers required")
    latest = day(expected[-1])
    available = []
    for feed in feeds:
        try:
            records = configured_feed(feed, symbol, latest, exchange)
            available.append((feed, records, current_rows(records, expected)))
        except (ValueError, KeyError, OSError, TypeError, ArithmeticError):
            LOG.warning("%s: configured source unavailable or rejected", symbol)
    require(available, "no available licensed feed")
    config, records, pair = available[0]
    sources = [config["provider"]]
    verified = False
    grade = "candidate"
    if len(available) == 2:
        other_config, other, other_pair = available[1]
        if not match(pair[-1], other_pair[-1]):
            raise SourceConflict("independent sources disagree on latest close")
        # A conflict or missing observation on P2 can never invalidate a matched P1.
        other_by_day = {row["date"]: row for row in other_pair}
        pair = [agreed_row(symbol, row, other_by_day[row["date"]]) for row in pair
                if row["date"] in other_by_day and match(row, other_by_day[row["date"]])]
        sources.append(other_config["provider"])
        grade = "cross_checked"
        start = config.get("first_session")
        if start and start <= HISTORY_CUTOFF[symbol] and start == other_config.get("first_session") == min(records) == min(other):
            sessions = calendar_dates(exchange, start, expected[-1])
            verified = (sessions == records.keys() == other.keys()
                        and all(price(records[d]["close"]) == price(other[d]["close"]) for d in sessions))
    return pair, sources, grade, peak(records, min(records), verified) if len(records) > 1 else None


def fetch(symbol, expected, exchange, old, config):
    if symbol == "VIX" and os.environ.get("CBOE_VIX_PUBLICATION_AUTHORIZED") != "true":
        return None
    if symbol not in (*SYMBOLS["tw"], "VIX"):
        require(not config.get("_invalid_us_config"), "invalid US market feed configuration")
        return us_quote(symbol, expected, exchange, config.get(symbol, []))
    raw = cboe_rows(expected) if symbol == "VIX" else twse_rows(symbol, expected, old, config.get("_tw_backfill", False))
    # TWSE archives can include special sessions the modeled calendar omits.
    # Use them as reference observations; the two displayed dates still match its session checks.
    rows = history(symbol, raw, day(expected[-1]), exchange, strict_calendar=symbol == "VIX")
    pair = current_rows(rows, expected)
    if symbol == "0050":
        # Stop on a discontinuity until the official split-adjustment basis is confirmed.
        ordered = [price(rows[session]["close"]) for session in sorted(rows)]
        require(all(min(a, b) * 2 > max(a, b) for a, b in zip(ordered, ordered[1:])),
                "suspected split or discontinuity in 0050")
    if symbol == "VIX":
        return pair, ["Cboe"], "official", None
    return pair, ["TWSE"], "official", twse_peak(rows, old, exchange)


def update(snapshot, market, now, exchange, config, fetcher=fetch):
    group = snapshot["markets"][market]
    expected = expected_sessions(exchange, market, now)
    group["expected_dates"] = expected
    group["attempted_at"] = snapshot["updated_at"] = stamp(now)
    for symbol, item in group["instruments"].items():
        old = item["quote"]
        # Cboe's VIX regular calculation window runs beyond the equity close.
        if symbol == "VIX" and now < exchange.session_close(expected[-1]) + timedelta(minutes=16):
            item["issue"] = "session_pending"
            continue
        try:
            response = fetcher(symbol, expected, exchange, old, config)
            if response is None:
                item["issue"] = "source_unconfigured"
                continue
            pair, sources, grade, ath = response
            require(not old or pair[-1]["date"] >= old["rows"][-1]["date"], "date regression")
            if old and old["grade"] in {"official", "cross_checked"} and grade == "candidate":
                require(pair[-1]["date"] > old["rows"][-1]["date"], "same-date verification downgrade")
            item["quote"] = {"rows": pair, "sources": sources, "grade": grade, "ath": ath, "basis": BASES[symbol],
                             "session": "regular", "verified_at": stamp(now)}
            item["issue"] = None
            LOG.info("%s: %s (%s, %s)", symbol, grade, *expected)
        except (ValueError, KeyError, OSError, TypeError, ArithmeticError) as error:
            item["issue"] = "source_conflict" if isinstance(error, SourceConflict) else "source_failed"
            # Exceptions from HTTP clients can expose a configured URL or credentials.
            LOG.warning("%s: %s (%s); prior quote retained when available", symbol, item["issue"], type(error).__name__)
        if symbol == "TAIEX":
            sleep(2)


def publish(path, snapshot):
    validate(snapshot)
    body = json.dumps(snapshot, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
        temp = Path(output.name)
        try:
            output.write(body)
            output.flush()
            os.fsync(output.fileno())
            reread = json.loads(temp.read_text(encoding="utf-8"))
            validate(reread)
            require(reread == snapshot, "snapshot readback mismatch")
            temp.chmod(0o644)
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--market", required=True, choices=("tw", "us", "all"))
    parser.add_argument("--path", type=Path, default=PATH)
    parser.add_argument("--backfill-tw", action="store_true", help="Rebuild Taiwan reference history from TW_HISTORY_START")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    snapshot = json.loads(args.path.read_text(encoding="utf-8")) if args.path.exists() else blank()
    validate(snapshot)
    markets = tuple(SYMBOLS) if args.market == "all" else (args.market,)
    now = datetime.now(timezone.utc)
    try:
        config = {}
        if "us" in markets:
            try:
                config = json.loads(os.environ.get("US_MARKET_FEEDS") or "{}")
                require(isinstance(config, dict), "US_MARKET_FEEDS must be a JSON object")
            except ValueError:
                LOG.warning("Invalid US_MARKET_FEEDS; retaining affected US quotes")
                config = {"_invalid_us_config": True}
        config["_tw_backfill"] = args.backfill_tw
        for market in markets:
            update(snapshot, market, now, calendar(market), config)
        publish(args.path, snapshot)
    except Exception as error:
        LOG.error("Snapshot update aborted (%s)", type(error).__name__)
        return 1
    updated = [item for market in markets for item in snapshot["markets"][market]["instruments"].values()]
    return int(any(item["issue"] is not None for item in updated))


if __name__ == "__main__":
    raise SystemExit(main())
