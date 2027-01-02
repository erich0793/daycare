"""開放日推算（scraper/opendays.py）：開放時間文字的判讀、國定假日與推算出的休館日。"""
from __future__ import annotations

import json
import unittest
from datetime import date
from pathlib import Path

from scraper import exhibitions, opendays
from tests.fakes import FakeFetcher, fixture

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "config" / "sites.json").read_text(encoding="utf-8"))
ALL = [0, 1, 2, 3, 4, 5, 6]
TUE_SUN = [0, 2, 3, 4, 5, 6]

# 各來源目前的開放時間文字（2026-12 的資料）與應判讀出的每週開放日、國定假日的開放方式
HOURS = [
    ("週二至週六 9:00–12:00、14:00–17:00", [2, 3, 4, 5, 6], None),
    ("週二至週六：上午09:00–12:00；下午14:00–17:00", [2, 3, 4, 5, 6], None),
    ("週二到週六 09:00–12:00 14:00–17:00", [2, 3, 4, 5, 6], None),
    ("每週日至週四上午9:00到下午5:00，中午12點至下午2點為消毒與清場", [0, 1, 2, 3, 4], None),
    ("每週六、日 10:00–16:30（12:00–13:00 場地清潔，暫不開放）；最後開館日 12/27（日）", [0, 6], None),
    ("多數週二至週六 09:00–12:00、13:30–16:30/17:00，週日上午；週一休館（各館略有不同，以下方各館公告為準）", TUE_SUN, None),
    ("週二至週六09:00-12:00/13:30-17:０0、周日09:00-12:00", TUE_SUN, None),
    ("遊戲區開放時間：星期二至星期五上午10:00至12:00 下午14:00至16:30 星期六 上午10:00至12:00 下午14:00至16:00 "
     "星期日上午10:00至12:00，下午時間休館(國定假日休息)", TUE_SUN, "closed"),
    ("服務時間：週一至週六上午09：00至子下午16：30 週日上午09:00至中午12：00", ALL, None),
    ("遊戲區開放時間：星期二至星期六上午09:00至12:00 下午13:30至16:30 星期日上午09:00至12:00。週日下午時間與週一休館。",
     TUE_SUN, None),
    ("週二至週日09:00~12:00 13:30~17:00 周日親子館下午公休", TUE_SUN, None),
    ("營運時間，周二~周六09:00-12:00、13:30-16:30，周日09:00-12:00", TUE_SUN, None),
    ("週二至週六9-12、13:30-16:30，週日9-12時", TUE_SUN, None),
    ("週二至週日 9:00–17:00", TUE_SUN, None),
    ("週二至週五 9:00–12:00、14:00–17:00；週六、日 9:00–11:00、13:00–14:30、15:30–17:00", TUE_SUN, None),
    ("每週三、六、日：上午場 09:00–12:00（最晚 11:00 入館）、下午場 14:00–17:00（最晚 16:00 入館）", [0, 3, 6], None),
    ("週二至週五 09:30–12:00、14:00–17:00；週六、週日 09:30–11:00、13:00–14:30、15:30–17:00；"
     "週一及國定假日休館（閉館前30分鐘停止入場）", TUE_SUN, "closed"),
    ("平日 11:00–20:30；週末及國定假日 11:00–21:00", ALL, "open"),
    ("09:00–18:00；週一公休", TUE_SUN, None),
    ("週二至週日 3 場：10:00–12:00、12:30–14:30、15:00–17:00（最晚入館為各場結束前40分鐘）；週一休館", TUE_SUN, None),
    ("遊戲場 10:00–11:30、14:00–15:30（公休日請來電確認）", None, None),
    ("每日 11:00–21:00", ALL, "open"),
    ("每日 11:00–21:00；8K ZONE 攀岩探索區：週三、週五 14:00–17:00（寒暑假平日及週末 13:00–17:00）", ALL, "open"),
    # 延長開放的星期不是開放日，判讀不出來時由設定檔指定
    ("依百貨營業時間（約 11:00–21:30，週五、週六至 22:00），以現場公告為準", None, None),
    (None, None, None),
]


# 只開上午或下午的星期：新北市親子館多數週日只開上午；其他開放時間的文字都是整天開放
SUNDAY_MORNING = {"0": "am"}
HALVES = {
    "多數週二至週六 09:00–12:00、13:30–16:30/17:00，週日上午；週一休館（各館略有不同，以下方各館公告為準）": SUNDAY_MORNING,
    "週二至週六09:00-12:00/13:30-17:０0、周日09:00-12:00": SUNDAY_MORNING,
    ("遊戲區開放時間：星期二至星期五上午10:00至12:00 下午14:00至16:30 星期六 上午10:00至12:00 下午14:00至16:00 "
     "星期日上午10:00至12:00，下午時間休館(國定假日休息)"): SUNDAY_MORNING,
    "服務時間：週一至週六上午09：00至子下午16：30 週日上午09:00至中午12：00": SUNDAY_MORNING,
    ("遊戲區開放時間：星期二至星期六上午09:00至12:00 下午13:30至16:30 星期日上午09:00至12:00。"
     "週日下午時間與週一休館。"): SUNDAY_MORNING,
    "週二至週日09:00~12:00 13:30~17:00 周日親子館下午公休": SUNDAY_MORNING,
    "營運時間，周二~周六09:00-12:00、13:30-16:30，周日09:00-12:00": SUNDAY_MORNING,
    "週二至週六9-12、13:30-16:30，週日9-12時": SUNDAY_MORNING,
}


class ParseHoursTests(unittest.TestCase):
    def test_half_days(self):
        """只開上午或下午的星期；其餘目前的開放時間文字都是整天開放（括號裡的清潔時段、寒暑假時段不算）"""
        for text, _days, _holidays in HOURS:
            with self.subTest(text=text):
                self.assertEqual(opendays.parse_hours(text)["halfDays"], HALVES.get(text, {}))
        self.assertTrue(set(HALVES) <= {t for t, _d, _h in HOURS})

    def test_half_day_wording(self):
        cases = {
            "週二至週六 9:00-17:00，週日下午休館": {"0": "am"},  # 前面的星期不受後面「週日下午休館」影響
            "週二至週日 9:00–17:00，週三上午休館": {"3": "pm"},
            "週六、日 14:00–17:00；週二至週五 9:00–17:00": {"0": "pm", "6": "pm"},
            "週二至週日 上午9:00到下午5:00": {},
            "週二至週日 13:00–17:00": {"0": "pm", "2": "pm", "3": "pm", "4": "pm", "5": "pm", "6": "pm"},
        }
        for text, want in cases.items():
            with self.subTest(text=text):
                self.assertEqual(opendays.parse_hours(text)["halfDays"], want)

    def test_current_hours_texts(self):
        for text, days, holidays in HOURS:
            with self.subTest(text=text):
                got = opendays.parse_hours(text)
                self.assertEqual(got["openDays"], days)
                self.assertEqual(got["onHolidays"], holidays)

    def test_museum_rules(self):
        cases = {
            "週二至週日 09:30–17:30，週六延長至 20:30；週一休館；除夕、初一休館": (TUE_SUN, None, ["除夕", "初一"], False),
            "10:00–17:00（16:00 停止售票）；每週一休館，逢國定假日照常開放": (TUE_SUN, "open", [], False),
            "週一至週日 09:00–17:00（每月第一個週一、國定假日休館）": (ALL, "closed", [], False),
            "每日 09:00–18:00（紀念公園 05:00–24:00）；除夕、春節初一、228 和平紀念日等休館日另行公告":
                (ALL, "open", ["除夕", "初一", "和平紀念日"], False),
            "週二至週日 10:00–18:00，週六延長至 21:00；週一休館（逢國定假日照常開放）；除夕休館":
                (TUE_SUN, "open", ["除夕"], False),
            "週二至週日 09:00–17:00；週一休館（逢國定假日照常開館，連續假期結束後一日休館）；除夕、初一休館":
                (TUE_SUN, "open", ["除夕", "初一"], True),
        }
        for text, (days, holidays, closed_on, after) in cases.items():
            with self.subTest(text=text):
                got = opendays.parse_hours(text)
                self.assertEqual((got["openDays"], got["onHolidays"], got["closedOn"], got["afterHoliday"]),
                                 (days, holidays, closed_on, after))
        self.assertEqual(opendays.parse_hours("週一至週日 09:00–17:00（每月第一個週一、國定假日休館）")["rules"],
                         [{"nth": 1, "weekday": 1}], "每月第一個週一不是每週休館")


class HolidayTests(unittest.TestCase):
    ROWS = json.loads(fixture("holidays.json"))

    def test_national_holidays_only(self):
        got = opendays.holidays_from_rows(self.ROWS, date(2026, 12, 3), date(2027, 4, 2))
        self.assertEqual(got, [
            {"date": "2026-12-25", "name": "行憲紀念日"},
            {"date": "2027-01-01", "name": "中華民國開國紀念日"},
            {"date": "2027-02-04", "name": "小年夜"},
            {"date": "2027-02-05", "name": "除夕"},
            {"date": "2027-02-06", "name": "春節（初一）"},
            {"date": "2027-02-07", "name": "春節（初二）"},
            {"date": "2027-02-08", "name": "春節（初三）"},
            {"date": "2027-02-09", "name": "春節補假"},
            {"date": "2027-02-10", "name": "春節補假"},
            {"date": "2027-02-28", "name": "和平紀念日"},
            {"date": "2027-03-01", "name": "和平紀念日補假"},
        ])
        wide = opendays.holidays_from_rows(self.ROWS, date(2026, 1, 1), date(2027, 12, 31))
        self.assertNotIn("2027-09-03", [h["date"] for h in wide], "軍人節只有軍人放假")
        self.assertNotIn("2027-02-20", [h["date"] for h in wide], "補行上班日不是假日")

    def test_fetch_pages_until_short_page(self):
        fx = FakeFetcher()
        got = opendays.fetch_holidays(fx, CONFIG["holidays"], date(2026, 12, 3), date(2027, 1, 31), lambda _m: None)
        self.assertEqual([h["date"] for h in got], ["2026-12-25", "2027-01-01"])
        self.assertEqual(len(fx.calls), 1, "第一頁不滿一頁就不再讀下一頁")
        with self.assertRaises(ValueError):  # 日曆表還沒涵蓋到今天：視為讀取失敗，沿用上次的資料
            opendays.fetch_holidays(fx, CONFIG["holidays"], date(2028, 1, 1), date(2028, 3, 1), lambda _m: None)


class AnnotateTests(unittest.TestCase):
    HOLIDAYS = opendays.holidays_from_rows(json.loads(fixture("holidays.json")), date(2026, 12, 21), date(2027, 4, 20))
    START, END = date(2026, 12, 21), date(2027, 4, 20)

    def annotate(self, **venue):
        return opendays.annotate(venue, self.HOLIDAYS, self.START, self.END)

    def test_closed_on_holidays_adds_closures_without_duplicates(self):
        v = self.annotate(hours="週二至週五 09:30–12:00；週六、週日 09:30–11:00；週一及國定假日休館",
                          closures=[{"date": "2026-12-25", "text": "休館日"}])
        self.assertEqual(v["openDays"], TUE_SUN)
        self.assertEqual(v["onHolidays"], "closed")
        dates = [c["date"] for c in v["closures"]]
        self.assertEqual(dates.count("2026-12-25"), 1, "官方公告的休館日優先，不重複")
        self.assertEqual(v["closures"][0], {"date": "2026-12-25", "text": "休館日"})
        self.assertIn({"date": "2027-01-01", "text": "中華民國開國紀念日休館"}, v["closures"])
        self.assertIn({"date": "2027-02-09", "text": "春節補假休館"}, v["closures"])
        self.assertEqual(dates, sorted(dates))

    def test_named_holidays_monthly_rules_and_temporary_closures(self):
        cksmh = self.annotate(hours="每日 09:00–18:00；除夕、春節初一、228 和平紀念日等休館日另行公告")
        self.assertEqual([c["date"] for c in cksmh["closures"]], ["2027-02-05", "2027-02-06", "2027-02-28"])
        xinban = self.annotate(hours="週一至週日 09:00–17:00（每月第一個週一、國定假日休館）")
        self.assertIn({"date": "2027-01-04", "text": "每月第一個週一休館"}, xinban["closures"])
        self.assertIn({"date": "2027-03-01", "text": "和平紀念日補假休館"}, xinban["closures"])
        juming = self.annotate(hours="10:00–17:00；每週一休館，逢國定假日照常開放",
                               closedDates=[{"from": "2026-12-19", "to": "2026-12-22", "text": "卸、佈展休館"}])
        self.assertEqual(juming["closures"], [{"date": "2026-12-21", "text": "卸、佈展休館"},
                                              {"date": "2026-12-22", "text": "卸、佈展休館"}], "只列出今天以後")
        self.assertNotIn("closedDates", juming)

    def test_day_after_a_long_weekend(self):
        nmth = self.annotate(hours="週二至週日 09:00–17:00；週一休館（逢國定假日照常開館，連續假期結束後一日休館）；除夕、初一休館")
        self.assertIn({"date": "2027-02-11", "text": "連續假期後休館"}, nmth["closures"], "春節連假有開放週一")
        self.assertIn({"date": "2027-03-02", "text": "連續假期後休館"}, nmth["closures"], "3/1 補假週一照常開館")
        self.assertNotIn("2026-12-28", [c["date"] for c in nmth["closures"]], "一般的週一休館不算")

    def test_half_days_follow_open_days(self):
        """halfDays 只寫開放日；設定檔的 openDays、halfDays 優先，整天開放時不寫"""
        text = "多數週二至週六 09:00–12:00、13:30–16:30/17:00，週日上午；週一休館（各館略有不同，以下方各館公告為準）"
        v = opendays.annotate({"hours": text}, [], date(2026, 12, 1), date(2026, 12, 31))
        self.assertEqual(v["halfDays"], {"0": "am"})
        v = opendays.annotate({"hours": text, "openDays": [2, 3, 4, 5, 6]}, [], date(2026, 12, 1), date(2026, 12, 31))
        self.assertNotIn("halfDays", v, "週日不開放時不寫週日只開上午")
        v = opendays.annotate({"hours": "週二至週日 9:00–17:00", "halfDays": {"6": "pm"}}, [], date(2026, 12, 1),
                              date(2026, 12, 31))
        self.assertEqual(v["halfDays"], {"6": "pm"})
        v = opendays.annotate({"hours": "週二至週日 9:00–17:00"}, [], date(2026, 12, 1), date(2026, 12, 31))
        self.assertNotIn("halfDays", v)

    def test_config_overrides(self):
        v = self.annotate(hours="依百貨營業時間（約 11:00–21:30，週五、週六至 22:00）", openDays=ALL, onHolidays="open")
        self.assertEqual((v["openDays"], v["onHolidays"], v["closures"]), (ALL, "open", []))
        tfam = self.annotate(hours="週二至週日 09:30–17:30；週一休館；除夕、初一休館", onHolidays="weekly")
        self.assertEqual(tfam["onHolidays"], "weekly")
        unknown = self.annotate(hours=None)
        self.assertEqual((unknown["openDays"], unknown["onHolidays"]), (None, None))


# 各縣市大致的範圍：最南、最北、最西、最東
CITY_BOX = {"臺北市": (24.96, 25.21, 121.45, 121.67), "新北市": (24.67, 25.30, 121.28, 122.01), "桃園市": (24.58, 25.13, 120.98, 121.49),
            "臺中市": (23.99, 24.45, 120.46, 121.45), "臺南市": (22.88, 23.42, 120.02, 120.66)}


class ConfigTests(unittest.TestCase):
    def test_exhibition_venue_cards(self):
        cards = exhibitions.venue_cards(CONFIG["exhibitions"])
        ids = [c["id"] for c in cards]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("tmofa-kids", ids)
        for c in cards:
            with self.subTest(venue=c["id"]):
                self.assertIn(c["tab"], ("expo", "art"))
                self.assertTrue(c.get("kind"))
                self.assertTrue((c.get("url") or "").startswith("https://"))
                if c.get("hours"):  # 有寫開放時間的館都判讀得出每週開放日，並註明查核日期
                    days = c.get("openDays") or opendays.parse_hours(c["hours"])["openDays"]
                    self.assertTrue(days)
                    self.assertRegex(c.get("checked") or "", r"^\d{4}-\d{2}-\d{2}$")
                box = CITY_BOX[c["city"]]  # 每館都有位置（地圖用），而且落在所屬縣市
                self.assertTrue(box[0] < c["lat"] < box[1] and box[2] < c["lng"] < box[3], (c["lat"], c["lng"]))

    def test_every_configured_hours_text_is_understood(self):
        texts = [v.get("hours") for v in CONFIG["paidVenues"] if not v.get("openDays")]
        texts += [v.get("hours") for v in CONFIG["exhibitions"]["venues"]]
        for text in filter(None, texts):
            with self.subTest(text=text):
                if "公休日請來電確認" in text:
                    continue  # 台中信誼親子書房：官網沒有寫固定公休日
                self.assertTrue(opendays.parse_hours(text)["openDays"])


if __name__ == "__main__":
    unittest.main()
