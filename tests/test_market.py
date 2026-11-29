import copy
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from update_market import (blank, calendar, expected_sessions, history, licensed_rows, publish,
                           update)
from update_market import fetch, parse_twse, twse_month, twse_peak, twse_rows, us_quote
from validate_market import SYMBOLS, coverage, keys, validate


def moment(value):
    return datetime.fromisoformat(value).replace(tzinfo=timezone.utc)


NOW = moment("2026-11-29T12:00:00")


def fake_row(symbol, session, value="100"):
    return {"date": session, **{key: value for key in keys(symbol)}}


def fake_fetch(symbol, expected, *_args):
    rows = [fake_row(symbol, session) for session in expected]
    ath = None if symbol == "VIX" else {
        "start": expected[0], "date": expected[0], "close": "100", "verified": False,
    }
    return rows, ["Test fixture"], "candidate", ath


class MarketTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tw = calendar("tw")
        cls.us = calendar("us")

    @patch("update_market.sleep")
    def test_complete_74_values_and_market_isolation(self, _sleep):
        snapshot = blank()
        empty_us = copy.deepcopy(snapshot["markets"]["us"])
        update(snapshot, "tw", NOW, self.tw, {}, fake_fetch)
        self.assertEqual(snapshot["markets"]["us"], empty_us)
        self.assertEqual(validate(snapshot), 16)
        update(snapshot, "us", NOW, self.us, {}, fake_fetch)
        self.assertEqual(validate(snapshot, complete=True), 74)

    def test_sessions_thanksgiving_early_close_dst_and_tw_holiday(self):
        self.assertEqual(expected_sessions(self.us, "us", moment("2026-11-27T17:59:00")),
                         ["2026-11-24", "2026-11-25"])
        self.assertEqual(expected_sessions(self.us, "us", moment("2026-11-27T18:00:00")),
                         ["2026-11-25", "2026-11-27"])
        for noon, before, next_session in [
            ("2026-06-08T19:59:00", "2026-06-05", "2026-06-08"),
            ("2026-11-09T20:59:00", "2026-11-06", "2026-11-09"),
        ]:
            self.assertEqual(expected_sessions(self.us, "us", moment(noon))[-1], before)
            after = moment(noon).replace(hour=moment(noon).hour + 1, minute=0)
            self.assertEqual(expected_sessions(self.us, "us", after)[-1], next_session)
        self.assertNotIn("2026-02-17", expected_sessions(self.tw, "tw", moment("2026-02-17T07:00:00")))
        self.assertEqual(expected_sessions(self.tw, "tw", moment("2026-11-27T05:29:00"))[-1], "2026-11-26")

    def test_vix_during_equity_and_cboe_close_gap(self):
        snapshot = blank()
        update(snapshot, "us", moment("2026-11-27T18:05:00"), self.us, {}, fake_fetch)
        items = snapshot["markets"]["us"]["instruments"]
        self.assertEqual(items["SPX"]["quote"]["rows"][-1]["date"], "2026-11-27")
        self.assertEqual(items["VIX"], {"quote": None, "issue": "session_pending"})
        update(snapshot, "us", moment("2026-11-27T18:16:00"), self.us, {}, fake_fetch)
        self.assertEqual(items["VIX"]["quote"]["rows"][-1]["date"], "2026-11-27")
        self.assertEqual(validate(snapshot), 58)

    @patch("update_market.sleep")
    def test_failure_keeps_last_good_quote_and_exact_status(self, _sleep):
        snapshot = blank()
        update(snapshot, "tw", NOW, self.tw, {}, fake_fetch)
        old = copy.deepcopy(snapshot["markets"]["tw"]["instruments"]["0050"]["quote"])

        def broken(symbol, *args):
            if symbol == "0050":
                raise OSError("sensitive URL")
            return fake_fetch(symbol, *args)

        update(snapshot, "tw", moment("2026-11-30T06:00:00"), self.tw, {}, broken)
        self.assertEqual(snapshot["markets"]["tw"]["instruments"]["0050"], {"quote": old, "issue": "source_failed"})
        self.assertEqual(validate(snapshot), 16)
        self.assertNotIn("sensitive URL", json.dumps(snapshot))

    def test_atomic_readback_failure_keeps_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "market_snapshot.json"
            publish(path, blank())
            original = path.read_bytes()
            with patch("update_market.json.loads", side_effect=ValueError("readback failed")):
                with self.assertRaises(ValueError):
                    publish(path, blank())
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(Path(directory).iterdir()), [path])

    def test_rejects_wrong_ohlc_duplicate_holiday_and_basis(self):
        session = "2026-11-27"
        row = fake_row("SPX", session)
        with self.assertRaises(ValueError):
            history("SPX", [{**row, "low": "200"}], NOW.date(), self.us)
        with self.assertRaises(ValueError):
            history("SPX", [row, row], NOW.date(), self.us)
        with self.assertRaises(ValueError):
            history("SPX", [fake_row("SPX", "2026-11-26")], NOW.date(), self.us)
        with self.assertRaises(ValueError):
            list(licensed_rows(
                "symbol,date,session,basis,open,high,low,close\nSPX,2026-11-27,regular,total_return,1,1,1,1\n", "SPX"))

    def test_extended_sessions_do_not_enter_regular_history(self):
        header = "symbol,date,session,basis,open,high,low,close\n"
        data = header + "".join(
            f"SPX,2026-11-27,{session},price_index,{value},{value},{value},{value}\n"
            for session, value in [("overnight", 999), ("pre", 991), ("post", 992), ("regular", 100)])
        self.assertEqual(list(licensed_rows(data, "SPX")), [fake_row("SPX", "2026-11-27")])

    def test_official_source_parsers_and_publication_consent(self):
        payload = {"stat": "OK", "fields": ["日期", "開盤指數", "最高指數", "最低指數", "收盤指數"],
                   "data": [["115/11/27", "1,025.5", "1,026.0", "1,021.2", "1,024.2"]]}
        self.assertEqual(parse_twse("TAIEX", payload)[0]["open"], "1025.5")
        english = {**payload, "fields": ["Date", "Opening Index", "Highest Index", "Lowest Index", "Closing Index"],
                   "data": [["2026/11/27", *payload["data"][0][1:]]]}
        self.assertEqual(parse_twse("TAIEX", english), parse_twse("TAIEX", payload))
        with patch.dict("os.environ", {"CBOE_VIX_PUBLICATION_AUTHORIZED": "false"}):
            self.assertIsNone(fetch("VIX", ["2026-11-25", "2026-11-27"], self.us, None, {}))

    def test_cross_check_and_history_basis(self):
        expected = ["2026-11-25", "2026-11-27"]
        cfg = [{"provider": "One", "url": "https://one.invalid/data", "first_session": expected[0]},
               {"provider": "Two", "url": "https://two.invalid/data", "first_session": expected[0]}]
        data = {session: fake_row("SPX", session) for session in expected}
        with patch("update_market.configured_feed", return_value=data):
            self.assertEqual(us_quote("SPX", expected, self.us, cfg)[2], "cross_checked")
            self.assertFalse(us_quote("SPX", expected, self.us, cfg)[3]["verified"])
            with patch.dict("update_market.HISTORY_CUTOFF", {"SPX": expected[0]}):
                self.assertTrue(us_quote("SPX", expected, self.us, cfg)[3]["verified"])
            self.assertEqual(us_quote("SPX", expected, self.us, cfg[:1])[2], "candidate")
            with self.assertRaises(ValueError):
                us_quote("SPX", expected, self.us, [cfg[0], {**cfg[1], "provider": "one"}])
            with self.assertRaises(ValueError):
                us_quote("SPX", expected, self.us, [cfg[0], {**cfg[1], "url": "https://sub.one.invalid/another"}])
        altered = {**data, expected[1]: fake_row("SPX", expected[1], "101")}
        with patch("update_market.configured_feed", side_effect=[data, altered]):
            with self.assertRaisesRegex(ValueError, "disagree"):
                us_quote("SPX", expected, self.us, cfg)

    def test_tw_reference_peak_survives_incomplete_backfill_and_round_trip(self):
        first, last = "2026-11-26", "2026-11-27"
        observed = {session: fake_row("TAIEX", session) for session in (first, last)}
        old = {"rows": [observed[first], observed[last]], "ath": {
            "start": "2024-01-02", "date": "2026-10-06", "close": "120", "verified": False,
            "coverage": "observations_only",
        }}
        self.assertEqual(twse_peak(observed, old, self.tw), old["ath"])
        disconnected = {"2026-12-01": fake_row("TAIEX", "2026-12-01", "125")}
        result = twse_peak(disconnected, old, self.tw)
        self.assertEqual(result, {**old["ath"], "date": "2026-12-01", "close": "125"})

        snapshot = blank()
        with patch("update_market.sleep"):
            update(snapshot, "tw", NOW, self.tw, {}, fake_fetch)
        snapshot["markets"]["tw"]["instruments"]["TAIEX"]["quote"]["ath"] = old["ath"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            publish(path, snapshot)
            reloaded = json.loads(path.read_text())
        self.assertEqual(reloaded, snapshot)

    def test_twse_peak_requires_full_interval_before_replacing_a_corrected_high(self):
        old = {"rows": [fake_row("TAIEX", "2026-11-26"), fake_row("TAIEX", "2026-11-27")],
               "ath": {"start": "2026-11-24", "date": "2026-11-27", "close": "120", "verified": False}}
        rows = {row["date"]: row for row in old["rows"]}
        with self.assertRaisesRegex(ValueError, "full history rebuild"):
            twse_peak(rows, old, self.tw)

    @patch("update_market.sleep")
    def test_twse_alternate_route_checks_month_and_0050_excludes_prior_basis(self, _sleep):
        payload = {"stat": "OK", "fields": ["日期", "開盤價", "最高價", "最低價", "收盤價"],
                   "data": [["114/06/10", "200", "201", "192", "199"],
                            ["114/06/18", "50", "51", "49", "50"],
                            ["114/06/19", "50", "52", "49", "51"]]}
        wrong_month = {**payload, "data": [["114/05/20", "50", "51", "49", "50"]]}
        with patch("update_market.download", side_effect=[json.dumps(wrong_month), json.dumps(payload)]) as request:
            self.assertEqual(len(twse_month("0050", moment("2025-06-01").date())), 3)
            self.assertIn("/exchangeReport/STOCK_DAY?", request.call_args.args[0])
        with patch("update_market.download", return_value=json.dumps(payload)):
            self.assertEqual([row["date"] for row in twse_rows("0050", ["2025-06-18", "2025-06-19"], None)],
                             ["2025-06-18", "2025-06-19"])

    @patch("update_market.sleep")
    def test_us_config_failure_leaves_taiwan_and_cboe_independent(self, _sleep):
        snapshot = blank()
        update(snapshot, "tw", NOW, self.tw, {}, fake_fetch)
        saved = copy.deepcopy(snapshot["markets"]["tw"])
        with patch.dict("os.environ", {"CBOE_VIX_PUBLICATION_AUTHORIZED": "true"}):
            with patch("update_market.cboe_rows", return_value=[
                fake_row("VIX", "2026-11-25", "20"), fake_row("VIX", "2026-11-27", "22"),
            ]):
                update(snapshot, "us", NOW, self.us, {"_invalid_us_config": True})
        self.assertEqual(snapshot["markets"]["tw"], saved)
        self.assertEqual(snapshot["markets"]["us"]["instruments"]["SPX"]["issue"], "source_failed")
        self.assertEqual(snapshot["markets"]["us"]["instruments"]["VIX"]["quote"]["grade"], "official")
        self.assertEqual(validate(snapshot), 18)

    def test_close_is_independent_of_missing_and_disputed_ohlc(self):
        expected = ["2026-11-25", "2026-11-27"]
        feeds = [{"provider": "One", "url": "https://one.invalid/data"},
                 {"provider": "Two", "url": "https://two.invalid/data"}]
        primary = {date: fake_row("SPX", date) for date in expected}
        other = {expected[-1]: {"date": expected[-1], "close": "100", "open": "99"}}
        with patch("update_market.configured_feed", side_effect=[primary, other]):
            pair, _, grade, ath = us_quote("SPX", expected, self.us, feeds)
        self.assertEqual((pair, grade), ([{"date": expected[-1], "close": "100"}], "cross_checked"))
        self.assertFalse(ath["verified"])

        snapshot = blank()
        def partial(symbol, dates, *_args):
            return [fake_row("VIX", dates[-1])], ["Example Official"], "official", None
        update(snapshot, "us", NOW, self.us, {}, partial)
        self.assertEqual(coverage(snapshot), (8, 0, 0))

        csv_data = ("symbol,date,session,basis,close,high\n"
                    "SPX,2026-11-27,regular,price_index,100,98\n")
        self.assertEqual(list(licensed_rows(csv_data, "SPX")), [{"date": expected[-1], "close": "100"}])

    def test_public_json_excludes_secrets_fixture_and_personal_data(self):
        path = ROOT / "v3/market_snapshot.json"
        body = path.read_text()
        self.assertNotRegex(body, r"(?i)https?://|token|secret|spent|fixture|password|portfolio|loan")
        self.assertEqual(set(json.loads(body)), {"version", "updated_at", "markets"})
        self.assertEqual(set(json.loads(body)["markets"]), set(SYMBOLS))
        validate(json.loads(body))


if __name__ == "__main__":
    unittest.main()
