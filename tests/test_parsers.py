"""Parser tests against trimmed copies of the real pages (tests/fixtures)."""
from __future__ import annotations

import hashlib
import json
import unittest
import urllib.error
from datetime import date, datetime
from pathlib import Path
from unittest import mock

from scraper import common, culture, friendly, hsinyi, ncfm, newtaipei, taichung, taipei, toybank
from scraper.common import TW
from tests.fakes import FakeFetcher, fixture

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "config" / "sites.json").read_text(encoding="utf-8"))
LOCATIONS = CONFIG["locations"]
TODAY = date(2026, 12, 3)
HORIZON = date(2027, 2, 1)


def _log(_msg: str) -> None:
    pass


class CommonTests(unittest.TestCase):
    def test_chinese_numbers(self):
        self.assertEqual(common.cn_to_int("兩"), 2)
        self.assertEqual(common.cn_to_int("十一"), 11)
        self.assertEqual(common.cn_to_int("二十"), 20)
        self.assertEqual(common.cn_to_int("12"), 12)

    def test_taipei_age_ranges(self):
        self.assertEqual(common.parse_taipei_age("滿 一歲 ~  未滿 兩歲六個月"),
                         {"min": 12, "max": 29, "adult": False})
        self.assertEqual(common.parse_taipei_age("滿 四個月 ~ 未滿 一歲"),
                         {"min": 4, "max": 11, "adult": False})
        self.assertEqual(common.parse_taipei_age("滿 兩歲 ~ 學齡前"),
                         {"min": 24, "max": common.PRESCHOOL_MAX, "adult": False})
        self.assertTrue(common.parse_taipei_age("純大人 ~ 純大人")["adult"])

    def test_age_text(self):
        self.assertEqual(common.age_text(12, 29), "1歲～未滿2歲6個月")
        self.assertEqual(common.age_text(30, 83), "2歲6個月～學齡前")
        self.assertEqual(common.age_text(0, 83), "0個月～學齡前")
        self.assertEqual(common.age_text(None, None, adult=True), "限成人（親職）")
        self.assertIsNone(common.age_text(None, None))

    def test_dates_and_times(self):
        self.assertEqual(common.norm_time("24:00"), "23:59")
        self.assertEqual(common.norm_time("9：05"), "09:05")
        self.assertEqual(common.infer_year(1, 5, TODAY), date(2027, 1, 5))
        self.assertEqual(common.infer_year(11, 28, TODAY), date(2026, 11, 28))

    def test_distance(self):
        banqiao = next(l for l in LOCATIONS if l["id"] == "banqiao")
        km = common.distance_km(banqiao["lat"], banqiao["lng"], 24.9917854, 121.4526816)
        self.assertAlmostEqual(km, 0.95, delta=0.05)
        near = common.nearby(LOCATIONS, 24.9917854, 121.4526816)
        self.assertEqual([n["loc"] for n in near], ["banqiao", "tucheng"])

    def test_area_location_uses_districts(self):
        tc = next(l for l in LOCATIONS if l["id"] == "taichung")
        self.assertTrue(common.area_match(tc, "臺中市北屯區崇德路一段1號"))
        self.assertTrue(common.area_match(tc, "40341台中市西區五權西路一段2號"))
        self.assertTrue(common.area_match(tc, "西屯區中科路2201號"), "西屯區 only exists in 臺中市")
        self.assertFalse(common.area_match(tc, "臺中市大里區新光路32號"))
        self.assertFalse(common.area_match(tc, "新北市板橋區文化路一段1號"))
        self.assertIsNone(common.area_match(tc, "北區館前路1號"), "臺南市 also has a 北區")
        self.assertIsNone(common.area_match(tc, "民權路400號"))
        self.assertIsNone(common.area_match(tc, None))

        dali = common.twd97_to_wgs84(218669.06, 2667306.919)  # 大里區，距中心點約 4.9 公里
        self.assertEqual(common.nearby(LOCATIONS, *dali, address="臺中市大里區新光路32號"), [],
                         "inside the radius but outside the eight districts")
        self.assertEqual(common.nearby(LOCATIONS, *dali), [{"loc": "taichung", "km": 4.91}],
                         "without an address the radius decides")
        self.assertEqual(common.nearby(LOCATIONS, 24.18, 120.73, address="臺中市北屯區東山路一段1號"),
                         [{"loc": "taichung", "km": 6.94}], "outside the radius but in 北屯區")
        self.assertEqual(common.nearby(LOCATIONS, 24.18, 120.73), [])
        self.assertEqual(common.nearby(LOCATIONS, 25.0, 121.5, address="臺中市北區民權路1號"), [],
                         "an address that contradicts the coordinates by far is not trusted")

    def test_twd97(self):
        lat, lng = common.twd97_to_wgs84(216555.59, 2672248.211)  # 臺中市北區親子館
        self.assertAlmostEqual(lat, 24.155179, places=5)
        self.assertAlmostEqual(lng, 120.670886, places=5)
        self.assertAlmostEqual(common.twd97_to_wgs84(250000, 2655000)[1], 121.0, places=9, msg="central meridian")
        self.assertEqual(common.safe_float(" 216555.59 "), 216555.59)
        self.assertIsNone(common.safe_float(""))
        self.assertIsNone(common.safe_float("nan"))
        self.assertIsNone(common.safe_float(None))

    def test_locations_are_coarse(self):
        """地點刻意只保留約 1 公里精度（大安森林公園為公共地標除外）。"""
        for loc in LOCATIONS:
            if loc["id"] == "daan":
                continue
            self.assertEqual(round(loc["lat"], 2), loc["lat"], loc["id"])
            self.assertEqual(round(loc["lng"], 2), loc["lng"], loc["id"])

    def test_fetcher_retries(self):
        def attempts(code: int) -> int:
            err = urllib.error.HTTPError("https://example.test/", code, "x", {}, None)
            with mock.patch.object(common.urllib.request, "urlopen", side_effect=err) as opened, \
                    mock.patch.object(common.time, "sleep"):
                with self.assertRaises(common.FetchError):
                    common.Fetcher(min_interval=0).request("https://example.test/")
            return opened.call_count
        self.assertEqual(attempts(503), 3, "server errors are retried")
        self.assertEqual(attempts(429), 3)
        self.assertEqual(attempts(404), 1)
        self.assertEqual(attempts(308), 1, "a redirect loop (often a bot check) is not retried")

    def test_strip_tags(self):
        self.assertEqual(common.strip_tags("<p>a&nbsp;b</p><p>c<br>d</p>"), "a b\nc\nd")


class TaipeiTests(unittest.TestCase):
    def setUp(self):
        self.items = taipei.parse_list(fixture("taipei_list.html"), "1022")

    def test_list_statuses(self):
        self.assertEqual(len(self.items), 5)
        self.assertEqual({i["status"] for i in self.items}, {"open", "full", "closed", "upcoming"})

    def test_list_fields(self):
        first = self.items[0]
        self.assertEqual(first["id"], "tp-47683")
        self.assertEqual(first["date"], "2026-12-10")
        self.assertEqual((first["start"], first["end"]), ("15:25", "15:55"))
        self.assertEqual(first["regStart"], "2026-11-24T12:30")
        self.assertEqual(first["regEnd"], "2026-12-09T23:59")
        self.assertEqual(first["capacity"], 8)
        self.assertEqual(first["ageText"], "1歲～未滿2歲")
        self.assertTrue(first["url"].startswith("https://welfare.gov.taipei/Kids/ParentChild/ParentChildActivityDetail/47683?"))
        self.assertNotIn("&amp;", first["url"])

    def test_adults_only(self):
        consult = next(i for i in self.items if i["title"] == "親職教養諮詢")
        self.assertTrue(consult["adultOnly"])
        self.assertEqual(consult["ageText"], "限成人（親職）")

    def test_detail(self):
        d = taipei.parse_detail(fixture("taipei_detail.html"))
        self.assertEqual(d["place"], "中正親子館－太空樂園")
        self.assertEqual(d["remaining"], 0)
        self.assertEqual(d["condition"], "最多二位大人二位小孩")
        self.assertTrue(d["desc"].startswith("1.活動特色"))
        self.assertLessEqual(len(d["desc"]), 700)

    def test_calendar_urls(self):
        banners = json.loads(fixture("taipei_calendar.json"))["GetBannerResultModels"]
        urls = [taipei.calendar_image_url(b) for b in banners]
        self.assertEqual(urls[0], "https://welfare.gov.taipei/Images/img/M12/poster/"
                                  "2f29e9a1-faa6-4b45-85d0-e24779813544.jpg")
        self.assertIsNone(urls[1], "a bare file name has no usable path")

    def test_scrape_with_fake_fetcher(self):
        cfg = CONFIG["taipei"]
        venues = [taipei.build_venue(v, cfg, LOCATIONS) for v in cfg["venues"] if v["pfid"] in ("1020", "1022")]
        events, calendars = taipei.scrape(FakeFetcher(), venues, TODAY, HORIZON, _log)
        self.assertEqual(len(events), 5, "every fixture activity falls inside the horizon")
        ids = {e["id"] for e in events}
        self.assertIn("tp-47709", ids)
        open_event = next(e for e in events if e["status"] == "open")
        self.assertEqual(open_event["place"], "中正親子館－太空樂園", "details are fetched for open items")
        closed = next(e for e in events if e["status"] == "closed")
        self.assertIsNone(closed["place"], "no detail request for closed items")
        self.assertEqual(calendars["tp-1020"][0]["month"], "2026-12")
        self.assertEqual(calendars["tp-1022"], [])

    def test_venue_schedule(self):
        cfg = CONFIG["taipei"]
        v = taipei.build_venue(next(x for x in cfg["venues"] if x["pfid"] == "1020"), cfg, LOCATIONS)
        self.assertEqual(v["booking"], "https://welfare.gov.taipei/Kids/ParentChild/ParentChildActivity?pfid=1020")
        self.assertEqual(v["id"], "tp-1020")
        self.assertEqual(v["regSchedule"][1]["days"], [10, 21])
        self.assertEqual(v["regSchedule"][1]["time"], "12:30")
        self.assertEqual(v["distances"][0]["loc"], "east")


class NewTaipeiTests(unittest.TestCase):
    def setUp(self):
        self.cfg = CONFIG["newTaipei"]
        self.directory = json.loads(fixture("ntpc_directory.json"))["data"]
        self.venue = newtaipei.build_venue(next(o for o in self.directory if o["orgid"] == "Z0035"),
                                           self.cfg, LOCATIONS)
        self.events = json.loads(fixture("ntpc_acts.json"))["data"]["eventlist"]

    def test_venue(self):
        v = self.venue
        self.assertEqual(v["name"], "板橋信義親子館")
        self.assertEqual(v["address"], "新北市板橋區四川路二段245巷60號")
        self.assertEqual(v["booking"], "https://lovebaby.sw.ntpc.gov.tw/#/course-signupcourse/01/Z0035")
        self.assertTrue(v["hours"].startswith("週二至週日09:00"))
        self.assertNotIn("托嬰", v["hours"])

    def test_hours_fall_back_when_only_nursery_hours(self):
        self.assertEqual(newtaipei.venue_hours("托育時間：星期一~星期五 AM08:00-PM17:00", "預設"), "預設")
        self.assertEqual(newtaipei.venue_hours(None, "預設"), "預設")

    def test_select_venues(self):
        selected = newtaipei.select_venues(self.directory, self.cfg, LOCATIONS)
        ids = [v["orgid"] for v in selected]
        self.assertEqual(set(ids), {"Z0035", "Z0056", "Z0011", "Z0062"})
        self.assertNotIn("Z0048", ids, "林口 is far from every location")
        self.assertEqual(ids, sorted(ids), "listed by code, not by distance")

    def test_registration_rule(self):
        self.assertEqual(newtaipei.registration_open(date(2027, 1, 2), 15, "12:00"), "2026-12-15T12:00")
        self.assertEqual(newtaipei.registration_open(date(2027, 3, 31), 15, "12:00"), "2027-02-15T12:00")

    def _map(self, event):
        return newtaipei.map_event(event, self.venue, self.cfg)

    def test_space_slot(self):
        e = self._map(self.events[0])
        self.assertEqual(e["kind"], "space")
        self.assertEqual((e["status"], e["feeText"], e["remaining"]), ("open", "免費", 15))

    def test_not_yet_open(self):
        e = self._map(self.events[1])
        self.assertEqual(e["status"], "upcoming")
        self.assertEqual(e["regStart"], "2026-12-15T12:00")

    def test_open_activity(self):
        e = self._map(self.events[2])
        self.assertEqual((e["kind"], e["status"], e["remaining"]), ("activity", "open", 7))
        self.assertEqual(e["feeText"], "NT$100")
        self.assertEqual(e["speaker"], "金剛老師")
        self.assertEqual((e["ageMin"], e["ageMax"]), (18, 83))
        self.assertEqual(e["ageText"], "1歲6個月～學齡前")

    def test_full_with_waitlist(self):
        e = self._map(self.events[3])
        self.assertEqual((e["status"], e["statusText"]), ("full", "額滿（可候補）"))

    def test_deadline_passed(self):
        e = self._map(self.events[5])
        self.assertEqual((e["status"], e["statusText"]), ("closed", "報名截止"))

    def test_waitlist_never_gives_negative_seats(self):
        e = self._map(dict(self.events[3], enrollnum=20))
        self.assertEqual(e["remaining"], 0)
        self.assertEqual(e["status"], "full")

    def test_waitlist_full_is_not_offered(self):
        # 正取 15、備取 5：已報名 19 人仍可候補，20 人以上備取也滿（與官網 numbk_left 計算相同）
        self.assertEqual(self._map(dict(self.events[3], enrollnum=19))["statusText"], "額滿（可候補）")
        self.assertEqual(self._map(dict(self.events[3], enrollnum=20))["statusText"], "額滿")
        self.assertEqual(self._map(dict(self.events[3], numbk=0))["statusText"], "額滿")

    def test_external_registration(self):
        e = self._map(dict(self.events[2], registonsite="3", extra_link=" https://example.org/signup "))
        self.assertEqual((e["status"], e["statusText"], e["url"]), ("info", "外部報名", "https://example.org/signup"))
        self.assertIsNone(self._map(self.events[2])["url"], "其他活動沿用場館報名頁")

    def test_male_flag_means_encouraged_not_restricted(self):
        e = self._map(dict(self.events[2], malewith="1"))
        self.assertEqual(e["condition"], "男性幸福陪伴場（鼓勵男性家長陪同）")
        self.assertNotIn("限", e["condition"])
        self.assertIsNone(self._map(dict(self.events[2], malewith="0"))["condition"])
        same = self._map(dict(self.events[2], malewith="1", subtypedesc="鼓勵男性家長幸福陪伴場"))
        self.assertIsNone(same["condition"], "類別名稱已說明時不重複顯示")

    def test_other_statuses(self):
        base = dict(self.events[2])
        self.assertEqual(self._map(dict(base, actstatus="2"))["status"], "cancelled")
        self.assertEqual(self._map(dict(base, actstatus="4"))["status"], "closed")
        self.assertEqual(self._map(dict(base, registonsite="1"))["status"], "onsite")
        self.assertEqual(self._map(dict(base, registonsite="2"))["status"], "phone")
        self.assertIsNone(self._map(dict(base, speaker="無"))["speaker"])

    def test_scrape_filters_and_closures(self):
        venues = newtaipei.select_venues(self.directory, self.cfg, LOCATIONS)
        events = newtaipei.scrape(FakeFetcher(), venues, self.cfg, TODAY, HORIZON,
                                  date(2026, 12, 24), _log)
        dates = {e["date"] for e in events if e["kind"] == "space"}
        self.assertNotIn("2027-01-21", dates, "space slots beyond spaceHorizon are dropped")
        self.assertNotIn("2027-01-02", dates)
        self.assertIn("2027-01-02", {e["date"] for e in events if e["kind"] == "activity"})
        z35 = next(v for v in venues if v["orgid"] == "Z0035")
        self.assertEqual([c["date"] for c in z35["closures"]], ["2026-12-25", "2027-01-01"])
        self.assertEqual(len({e["id"] for e in events}), len(events), "ids are unique")


class HsinyiTests(unittest.TestCase):
    def test_list(self):
        items, pages = hsinyi.parse_list(fixture("hsinyi_list.html"))
        self.assertEqual(pages, 2)
        self.assertEqual([i["courseId"] for i in items], ["2292", "2291", "2290"])
        self.assertEqual(items[1]["url"], "https://store.kimy.com.tw/Familysquare/course/2291")

    def test_age(self):
        self.assertEqual(hsinyi.parse_age("1歲 ~ 6歲"), (12, 83, False))
        self.assertEqual(hsinyi.parse_age("2歲 ~ 8歲"), (24, 107, False))
        self.assertEqual(hsinyi.parse_age("成人"), (None, None, True))

    def test_plan_label(self):
        self.assertEqual(hsinyi.plan_label("12/24(四)10:30入場券＋豆豆坐偶組"), "入場券＋豆豆坐偶組")
        self.assertEqual(hsinyi.plan_label("12/06(日)10:30"), "一般")

    def test_open_sessions(self):
        d = hsinyi.parse_detail(fixture("hsinyi_detail_open.html"), TODAY)
        self.assertEqual(d["place"], "1樓親子館館內")
        self.assertEqual([s["remaining"] for s in d["sessions"]], [5, 2, 3])
        self.assertTrue(all(s["code"] and s["code"].startswith("H") for s in d["sessions"]))
        self.assertEqual({s["date"] for s in d["sessions"]}, {"2026-12-24"})

    def test_sold_out_sessions(self):
        d = hsinyi.parse_detail(fixture("hsinyi_detail_soldout.html"), TODAY)
        self.assertEqual([s["remaining"] for s in d["sessions"]], [0, 0])
        self.assertEqual(d["ageMin"], 24)

    def test_venue_for(self):
        cfg = CONFIG["hsinyi"]
        self.assertEqual(hsinyi.venue_for("聖誕節溫馨派對 《窗外送來的禮物》台中場", None, cfg), "paid-hsinyi-taichung")
        self.assertEqual(hsinyi.venue_for("來聽故事囉", "臺中信誼親子書房", cfg), "paid-hsinyi-taichung",
                         "the 地點 field alone is enough")
        self.assertEqual(hsinyi.venue_for("來聽故事囉", "1樓親子館館內", cfg), "paid-hsinyi-sun")
        self.assertEqual(hsinyi.venue_for("來聽故事囉", None, {}), "paid-hsinyi-sun", "default without config")
        paid = {v["id"] for v in CONFIG["paidVenues"]}
        self.assertLessEqual({cfg["venueId"]} | {b["venueId"] for b in cfg["branches"]}, paid,
                             "every 信誼 venue in the config is listed in paidVenues")

    def test_scrape(self):
        events = hsinyi.scrape(FakeFetcher(), CONFIG["hsinyi"], TODAY, HORIZON, _log)
        taichung = {e["venueId"] for e in events if "台中" in e["title"]}
        self.assertEqual(taichung, {"paid-hsinyi-taichung"}, "台中 courses go to the Taichung bookroom")
        self.assertTrue(all(e["venueId"] == "paid-hsinyi-sun" for e in events if "台中" not in e["title"]))
        by_course = {e["id"].split("-")[1]: e for e in events}
        open_ev = by_course["2291"]
        self.assertEqual((open_ev["status"], open_ev["remaining"]), ("open", 10))
        self.assertEqual(open_ev["feeText"], "NT$500–800")
        self.assertTrue(open_ev["condition"].startswith("方案：入場券＋豆豆做到了"))
        sold = by_course["2292"]
        self.assertEqual((sold["status"], sold["statusText"]), ("full", "額滿"))


class TaichungTests(unittest.TestCase):
    def setUp(self):
        self.cfg = {**CONFIG["taichung"], "extraVenues": []}  # 補充清單另外測試，不受設定檔內容影響
        self.logs: list[str] = []
        self.venues = taichung.scrape(FakeFetcher(), self.cfg, LOCATIONS, self.logs.append)
        self.by_name = {v["name"]: v for v in self.venues}

    def test_only_venues_in_the_old_city(self):
        self.assertEqual(list(self.by_name), ["北區親子館", "西屯親子館", "南區親子館"], "sorted by distance")
        self.assertEqual(self.logs, ["  臺中市親子館名冊：4 館，鄰近地點 3 館（北區親子館、西屯親子館、南區親子館）"],
                         "大里 is in another district; a row without coordinates is skipped")
        self.assertTrue(all(v["near"][0]["loc"] == "taichung" for v in self.venues))

    def test_venue_card(self):
        v = self.by_name["北區親子館"]
        self.assertEqual((v["id"], v["source"], v["type"], v["city"], v["district"]),
                         ("tc-aa022ac7", "tc", "public", "臺中市", "北區"))
        self.assertEqual((v["lat"], v["lng"], v["approx"]), (24.155179, 120.670886, False))
        self.assertEqual(v["address"], "臺中市北區民權路400號", "里 and 鄰 are removed")
        self.assertEqual((v["phone"], v["hours"]), ("(04)2205-8580", "週二至週日 9:00–17:00"))
        self.assertEqual(v["operator"], "公設民營，委託朝陽科技大學辦理")
        self.assertEqual((v["fee"], v["noEvents"], v["regRule"]), ("免費", True, self.cfg["regRule"]))
        self.assertTrue(v["booking"].startswith("https://parent-child.taichung.gov.tw/sub/latestevent/"))
        self.assertEqual(v["near"], [{"loc": "taichung", "km": 0.58}])
        self.assertEqual(len(v["distances"]), len(LOCATIONS))
        self.assertEqual(self.by_name["南區親子館"]["booking"], self.cfg["site"], "no page of its own")

    def test_privacy_and_errors(self):
        text = fixture("tc_venues.json")
        for field in ("聯絡人", "電子郵件", "傳真"):
            self.assertNotIn(field, text)
            self.assertFalse(any(field in k for v in self.venues for k in v))
        self.assertEqual(taichung.parse([], self.cfg, LOCATIONS), ([], 0))
        with self.assertRaises(ValueError):
            taichung.parse({"result": []}, self.cfg, LOCATIONS)
        with self.assertRaises(ValueError):
            taichung.parse([{"name": "x"}], self.cfg, LOCATIONS)

    def test_extra_venues(self):
        """設定檔補上名冊還沒收錄的館；名冊收錄同名或同一棟的館之後，不再重複列出。"""
        cfg = {**self.cfg, "extraVenues": [
            {"name": "臺中市補充測試館", "district": "西區", "address": "臺中市西區測試路一段1號", "lat": 24.14, "lng": 120.66},
            {"name": "北區親子館", "address": "臺中市北區民權路400號", "lat": 24.15, "lng": 120.67},
            {"name": "北區親子館分館", "address": "臺中市北區民權路400號3樓", "lat": 24.15, "lng": 120.67},
            {"name": "大里測試館", "address": "臺中市大里區測試路1號", "lat": 24.1, "lng": 120.68},
            {"name": "缺座標親子館", "address": "臺中市東區測試路1號"},
            "not a dict",
        ]}
        logs: list[str] = []
        venues = taichung.scrape(FakeFetcher(), cfg, LOCATIONS, logs.append)
        self.assertEqual([v["name"] for v in venues], ["北區親子館", "補充測試館", "西屯親子館", "南區親子館"],
                         "sorted by distance; 大里 is outside 臺中市區")
        v = venues[1]
        self.assertEqual((v["id"], v["source"], v["district"], v["approx"], v["noEvents"]),
                         ("tc-" + hashlib.sha1("補充測試館".encode("utf-8")).hexdigest()[:8], "tc", "西區", True, True))
        self.assertEqual((v["hours"], v["phone"], v["operator"], v["booking"]), (None, None, None, self.cfg["site"]))
        self.assertEqual((v["fee"], v["hint"]), ("免費", taichung.EXTRA_HINT))
        self.assertEqual([n["loc"] for n in v["near"]], ["taichung"])
        self.assertNotIn("hint", venues[0], "roster venues carry no hint")
        self.assertEqual(logs[1:], [
            "  補上名冊還沒收錄的 1 館：補充測試館（座標為估計值）",
            "  名冊已收錄 北區親子館、北區親子館分館，可以從設定檔的 taichung.extraVenues 移除",
            "  ! 設定檔 taichung.extraVenues 缺少名稱、地址或座標，略過：缺座標親子館",
        ])

    def test_booking_label(self):
        """連到場館介紹頁的按鈕叫「場館介紹（官網）」，最新活動頁與首頁沿用網頁預設名稱。"""
        intro = "https://parent-child.taichung.gov.tw/sub/content/index.aspx?Parser=1,47,1000,984"
        self.assertEqual(taichung.booking_label(intro), "場館介紹（官網）")
        self.assertEqual(taichung.booking_label("https://parent-child.taichung.gov.tw/centerInfo/index.aspx?Parser=99,7,433"),
                         "場館介紹（官網）")
        self.assertIsNone(taichung.booking_label("https://parent-child.taichung.gov.tw/sub/latestevent/index.aspx?Parser=9,24,149,148"))
        self.assertIsNone(taichung.booking_label(self.cfg["site"]))
        self.assertNotIn("bookingLabel", self.by_name["北區親子館"])
        v = taichung.build_extra({"name": "補充測試館", "address": "臺中市西區測試路一段1號", "lat": 24.14, "lng": 120.66,
                                  "url": intro}, self.cfg, LOCATIONS)
        self.assertEqual((v["booking"], v["bookingLabel"]), (intro, "場館介紹（官網）"))

    def test_extra_links(self):
        """設定檔補上的館可以加其他按鈕（例如臉書粉專）；沒有名稱或不是 https 的連結略過。"""
        fb = "https://www.facebook.com/example/"
        self.assertEqual(taichung.clean_links([
            {"label": "最新活動（臉書）", "url": fb},
            {"label": "", "url": fb},
            {"label": "不安全", "url": "http://example.com/"},
            {"label": "腳本", "url": "javascript:alert(1)"},
            "not a dict",
        ]), [{"label": "最新活動（臉書）", "url": fb}])
        self.assertEqual(taichung.clean_links(None), [])
        v = taichung.build_extra({"name": "補充測試館", "address": "臺中市西區測試路一段1號", "lat": 24.14, "lng": 120.66,
                                  "links": [{"label": "最新活動（臉書）", "url": fb}]}, self.cfg, LOCATIONS)
        self.assertEqual(v["links"], [{"label": "最新活動（臉書）", "url": fb}])
        self.assertEqual(self.by_name["北區親子館"]["links"], [], "roster venues have no extra links")

    def test_carry_over(self):
        """名冊抓不到時：名冊上的館沿用上次的資料，設定檔補上的館依目前的設定重新產生。"""
        extra = {"name": "補充測試館", "district": "西區", "address": "臺中市西區測試路一段1號", "lat": 24.14, "lng": 120.66}
        old = taichung.build_extra(extra, self.cfg, LOCATIONS)  # 上次產生的版本：沒有臉書連結
        prev = [self.venues[0], old, *self.venues[1:]]
        fb = [{"label": "最新活動（臉書）", "url": "https://www.facebook.com/example/"}]
        cfg = {**self.cfg, "extraVenues": [
            {**extra, "links": fb},
            {"name": "北區親子館分館", "address": "臺中市北區民權路400號3樓", "lat": 24.15, "lng": 120.67},
            {"name": "缺座標親子館", "address": "臺中市東區測試路1號"},
        ]}
        logs: list[str] = []
        venues = taichung.carry_over(prev, cfg, LOCATIONS, logs.append)
        self.assertEqual([v["name"] for v in venues], ["北區親子館", "補充測試館", "西屯親子館", "南區親子館"])
        self.assertEqual(venues[1]["links"], fb, "a link added to the config shows while the roster is down")
        self.assertEqual([venues[0], *venues[2:]], self.venues, "roster venues are kept as they were")
        self.assertEqual(logs, [
            "  沿用上次的名冊資料：鄰近地點 3 館",
            "  補上名冊還沒收錄的 1 館：補充測試館（座標為估計值）",
            "  名冊已收錄 北區親子館分館，可以從設定檔的 taichung.extraVenues 移除",
            "  ! 設定檔 taichung.extraVenues 缺少名稱、地址或座標，略過：缺座標親子館",
        ], "a venue in the same building as a kept roster venue counts as listed")
        dropped = taichung.carry_over(prev, {**self.cfg, "extraVenues": []}, LOCATIONS, logs.append)
        self.assertEqual(dropped, self.venues, "a venue removed from the config is dropped")

    def test_config_extra_venues(self):
        """設定檔補上的館：必填欄位齊全；有座標時要在臺中市區中心 8 公里內（避免經緯度寫反或打錯）。"""
        for entry in CONFIG["taichung"].get("extraVenues", []):
            with self.subTest(entry.get("name")):
                self.assertTrue(all(entry.get(k) for k in ("name", "district", "address")))
                self.assertIn(entry["district"], entry["address"])
                if "links" in entry:
                    self.assertEqual(taichung.clean_links(entry["links"]), entry["links"],
                                     "every link has a label and an https URL")
                if "lat" in entry or "lng" in entry:
                    v = taichung.build_extra(entry, CONFIG["taichung"], LOCATIONS)
                    self.assertIsNotNone(v)
                    self.assertEqual([n["loc"] for n in v["near"]], ["taichung"])
                    self.assertLess(v["near"][0]["km"], 8)

    def test_text_helpers(self):
        self.assertEqual(taichung.building("臺中市中區臺灣大道一段456號2樓"), "臺中市中區臺灣大道一段456號")
        self.assertEqual(taichung.norm_name("台中市南區親子館"), "南區親子館")
        self.assertEqual(taichung.clean_address("臺中市南區工學里11鄰高工路155號2樓"), "臺中市南區高工路155號2樓")
        self.assertEqual(taichung.clean_hours("週二至週日9：00-17：00"), "週二至週日 9:00–17:00")
        self.assertIsNone(taichung.clean_hours(""))
        self.assertEqual(taichung.clean_phone("(04)24866520"), "(04)2486-6520")
        self.assertEqual(taichung.clean_phone("04-2486-6520"), "04-2486-6520")
        self.assertIsNone(taichung.operator("", None))


class CultureTests(unittest.TestCase):
    def test_parse_keeps_only_nearby(self):
        items = json.loads(fixture("culture.json"))
        events = culture.parse(items, LOCATIONS, 3.0, TODAY, HORIZON)
        venues = {e["venueName"] for e in events}
        self.assertEqual(venues, {"國家音樂廳", "1980室內樂集"})
        concert = next(e for e in events if e["venueName"] == "國家音樂廳")
        self.assertEqual((concert["date"], concert["start"], concert["end"]), ("2026-12-20", "11:20", "11:50"))
        self.assertEqual(concert["near"][0]["loc"], "zhongzheng")
        self.assertTrue(concert["id"].startswith("cu-6a76106e26b32427d0604380-20261220"))
        self.assertTrue(all(TODAY.isoformat() <= e["date"] <= HORIZON.isoformat() for e in events))

    def test_horizon(self):
        items = json.loads(fixture("culture.json"))
        events = culture.parse(items, LOCATIONS, 3.0, TODAY, date(2026, 12, 10))
        self.assertTrue(events)
        self.assertTrue(all(e["date"] <= "2026-12-10" for e in events))

    def test_fetch_retries_when_data_is_incomplete(self):
        """檔數不到上次成功時的一半：等一下重抓，最多 3 次；拿到完整的就用新的，仍不完整就失敗。"""
        cfg = CONFIG["culture"]
        full = json.loads(fixture("culture.json"))

        class Sequence:
            def __init__(self, *responses):
                self.responses, self.calls = list(responses), 0

            def get_json(self, url):
                self.calls += 1
                return self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]

        def attempt(fx, base):
            sleeps, logs = [], []
            try:
                return culture.fetch(fx, cfg, base, logs.append, sleep=sleeps.append), sleeps, logs
            except culture.IncompleteData as exc:
                return exc, sleeps, logs

        fx = Sequence(full[:1], full)
        items, sleeps, logs = attempt(fx, 4)
        self.assertEqual((items, fx.calls, sleeps), (full, 2, [120]), "the complete retry is used")
        self.assertEqual(logs, ["  文化部只回傳 1 檔（上次 4 檔），120 秒後重抓（第 1/3 次）"])

        fx = Sequence(full[:1])
        exc, sleeps, logs = attempt(fx, 4)
        self.assertIsInstance(exc, culture.IncompleteData)
        self.assertEqual((fx.calls, sleeps, len(logs)), (4, [120, 120, 120], 3), "1 try + 3 retries")
        self.assertIn("重抓 3 次仍只有 1 檔（上次成功時 4 檔）", str(exc))

        for base, got in ((4, full[:2]), (None, full[:1]), (None, [])):
            fx = Sequence(got)
            self.assertEqual((attempt(fx, base)[0], fx.calls), (got, 1),
                             f"base={base}, {len(got)} items: half, or no baseline, is accepted at once")

        with self.assertRaises(ValueError):
            culture.fetch(Sequence({"error": "x"}), cfg, 4, _log, sleep=lambda _s: None)

    def test_baseline(self):
        """比較檔數的基準：上次成功時的檔數；超過 7 天沒有成功就不比較，以免資料真的變少時一直無法更新。"""
        cfg = CONFIG["culture"]
        now = datetime(2026, 12, 17, 19, 0, tzinfo=TW)
        recent = {"items": 54, "updatedAt": "2026-12-16T15:00:00+08:00"}
        self.assertEqual(culture.baseline(recent, cfg, now), 54)
        self.assertIsNone(culture.baseline({**recent, "updatedAt": "2026-12-09T15:00:00+08:00"}, cfg, now))
        self.assertIsNone(culture.baseline({"updatedAt": recent["updatedAt"]}, cfg, now))
        self.assertIsNone(culture.baseline({**recent, "updatedAt": "bad"}, cfg, now))
        self.assertIsNone(culture.baseline({}, cfg, now))


class FriendlyTests(unittest.TestCase):
    """臺北市育兒友善園：台北育兒網「各園介紹」。"""

    def test_parse(self):
        parks = friendly.parse(fixture("friendly.html"))
        self.assertEqual(len(parks), 12)
        by = {p["name"]: p for p in parks}
        self.assertEqual(by["和平Kids Care館"], {
            "name": "和平Kids Care館", "pfid": "1030", "address": "臺北市大安區和平東路二段24號（後棟愛鄰樓2F）",
            "phone": "(02)2362-3022分機8220", "hours": "週二至週六：上午09:00–12:00；下午14:00–17:00",
            "facebook": "https://www.facebook.com/llckcnew/"})
        self.assertEqual(by["親子手語故事屋"]["address"], "臺北市大同區錦西街38巷32-1號2樓", "the village name is dropped")
        self.assertEqual(by["FUN鬆玩育兒友善園"]["address"], "臺北市北投區明德路136巷18號1樓", "postal code dropped")
        self.assertEqual(by["幸福童心屋育兒友善園"]["phone"], "(02)2823-2802")
        self.assertIsNone(by["幸福童心屋育兒友善園"]["facebook"], "share links are not used")
        self.assertEqual(by["愛Fun電友善園"]["facebook"], "https://www.facebook.com/profile.php?id=61572318410315",
                         "tracking parameters are removed")
        self.assertEqual(by["娃娃藝術探索屋"]["facebook"], "https://www.facebook.com/babyhouse1234")
        self.assertTrue(all(p["pfid"] for p in parks), "every park has its code from the selector")
        self.assertFalse(any("@" in str(p) for p in parks), "e-mail addresses are not collected")

    def test_clean_hours(self):
        cases = {
            "週二至週六9:00-12:00、14:00-17:00": "週二至週六 9:00–12:00、14:00–17:00",
            "二、五：14:00~17:00 & 18:00~21:00，三、四、六：9:00~12:00 & 14:00~17:00":
                "週二、五：14:00–17:00、18:00–21:00，週三、四、六：9:00–12:00、14:00–17:00",
            "每週日~週四上午9:00到下午5:00，中午12點~下午2點為消毒與清場。":
                "每週日至週四上午9:00到下午5:00，中午12點至下午2點為消毒與清場",
            "每周二~周六 早上9:00-12:00 下午2:00-5:00": "每週二至週六 早上9:00–12:00 下午2:00–5:00",
            "週二~六：上午0900-1200；下午1400-1700": "週二至週六：上午09:00–12:00；下午14:00–17:00",
            "週二至週六 上午09：00-12：00下午14：00-17：00": "週二至週六 上午09:00–12:00 下午14:00–17:00",
        }
        for raw, want in cases.items():
            self.assertEqual(friendly.clean_hours(raw), want, raw)
        self.assertIsNone(friendly.clean_hours("  "))

    def test_facebook_url(self):
        self.assertEqual(friendly.facebook_url("https://zh-tw.facebook.com/owl0200/"), "https://www.facebook.com/owl0200/")
        self.assertEqual(friendly.facebook_url("https://www.facebook.com/groups/csmkids999/"),
                         "https://www.facebook.com/groups/csmkids999/")
        for bad in ("https://www.facebook.com/share/1FbBjKwKD6/", "https://example.com/page",
                    "https://www.facebook.com/profile.php?id=abc", "javascript:void(0)", "#map1", None):
            self.assertIsNone(friendly.facebook_url(bad), bad)

    def test_scrape_lists_nearby_parks_with_config_coordinates(self):
        logs = []
        venues = friendly.scrape(FakeFetcher(), CONFIG["friendly"], LOCATIONS, logs.append)
        self.assertEqual([v["name"] for v in venues],
                         ["娃娃藝術探索屋", "和平Kids Care館", "大安小古意歡樂園", "親子手語故事屋", "愛Fun電友善園"],
                         "parks within a location's radius, in config order (not by distance)")
        kids = next(v for v in venues if v["name"] == "和平Kids Care館")
        self.assertEqual((kids["id"], kids["source"], kids["type"], kids["kindLabel"], kids["district"]),
                         ("fp-1030", "friendly", "public", "育兒友善園", "大安區"))
        self.assertEqual([n["loc"] for n in kids["near"]], ["daan", "east", "zhongzheng"])
        self.assertEqual(kids["links"], [{"label": "最新活動（臉書）", "url": "https://www.facebook.com/llckcnew/"}])
        self.assertTrue(kids["noEvents"] and kids["operator"].endswith("台北靈糧堂辦理"))
        self.assertEqual((kids["booking"], kids["bookingLabel"]), (CONFIG["friendly"]["url"], "各園介紹（台北育兒網）"))
        self.assertNotIn("approx", kids, "door-plate coordinates are official")
        self.assertIn("  設定檔有、台北育兒網目前沒有列出：逗逗仔育兒友善園", logs)

    def test_scrape_skips_parks_without_coordinates(self):
        cfg = json.loads(json.dumps(CONFIG["friendly"]))
        cfg["parks"] = [p for p in cfg["parks"] if p.get("pfid") != "1019"]
        logs = []
        venues = friendly.scrape(FakeFetcher(), cfg, LOCATIONS, logs.append)
        self.assertNotIn("娃娃藝術探索屋", [v["name"] for v in venues])
        self.assertTrue(any("沒有這些園的座標" in m and "娃娃藝術探索屋" in m for m in logs))
        # 館別代碼對不上時改用園名
        cfg["parks"].append({"name": "娃娃藝術探索屋", "lat": 25.047417, "lng": 121.540549})
        self.assertIn("娃娃藝術探索屋", [v["name"] for v in friendly.scrape(FakeFetcher(), cfg, LOCATIONS, _log)])

    def test_layout_change_raises(self):
        with self.assertRaises(ValueError):
            friendly.parse("<html><body>改版了</body></html>")
        with self.assertRaises(ValueError):
            friendly.parse('<div id="profile"><h2>各園介紹</h2></div>')


class NcfmTests(unittest.TestCase):
    """國家兒童未來館籌備處：活動公告與願景館參觀資訊。"""

    VENUES = {"願景館": "ncfm-vision", "漢生東路64號": "ncfm-vision"}

    def row(self, sid: str) -> dict:
        return next(r for r in ncfm.parse_list(fixture("ncfm_list.html")) if r["id"] == sid)

    def events(self, sid: str, now: datetime, logs=None) -> list[dict]:
        today = now.date()
        return ncfm.build_events(self.row(sid), fixture(f"ncfm_{sid}.html"), self.VENUES, today,
                                 date(today.year + 1, 1, 1), now, (logs if logs is not None else []).append)

    def test_parse_list(self):
        rows = ncfm.parse_list(fixture("ncfm_list.html"))
        self.assertEqual(len(rows), 10)
        self.assertEqual(rows[0], {
            "id": "263736", "title": "專題講座｜不瘋不要辦，要辦就要瘋！富邦美術館兒童教育的想像與實踐",
            "category": "公告，活動", "published": date(2026, 10, 19),
            "url": "https://www.ncfm.gov.tw/News_Content.aspx?n=8024&s=263736"})
        self.assertEqual([r["published"] for r in rows], sorted((r["published"] for r in rows), reverse=True))
        self.assertEqual(ncfm.parse_list('<table class="CCMS_jGridView"></table>'), [])
        with self.assertRaises(ValueError):
            ncfm.parse_list("<html><body>改版了</body></html>")

    def test_last_open_day(self):
        self.assertEqual(ncfm.parse_last_day(fixture("ncfm_visit.html")), date(2026, 12, 27))
        self.assertIsNone(ncfm.parse_last_day("<p>一般開放日：每週六、日</p>"))

    def test_workshop(self):
        logs = []
        (ev,) = self.events("261939", datetime(2026, 9, 22, 10, 0, tzinfo=TW), logs)
        self.assertEqual(logs, [])
        self.assertEqual({k: ev[k] for k in ("id", "source", "venueId", "kind", "title", "category", "date", "start",
                                             "end", "ageText", "ageMin", "ageMax", "adultOnly", "fee", "feeText",
                                             "status", "regStart", "regEnd", "place", "url")}, {
            "id": "nc-261939-2026-10-03-1000", "source": "ncfm", "venueId": "ncfm-vision", "kind": "activity",
            "title": "《一起長大的世界》兒童數位藝術共創工作坊｜未來島嶼生活", "category": "工作坊",
            "date": "2026-10-03", "start": "10:00", "end": "16:00", "ageText": "9–12歲", "ageMin": 108, "ageMax": 155,
            "adultOnly": False, "fee": 0, "feeText": "免費", "status": "open",
            "regStart": "2026-09-21T12:00", "regEnd": "2026-09-27T23:59", "place": None,
            "url": "https://www.ncfm.gov.tw/News_Content.aspx?n=8024&s=261939"})
        self.assertIn("兒童獨立參與（家長不陪同）", ev["condition"])
        self.assertIn("報名人數超過名額時抽籤", ev["condition"])
        self.assertTrue(ev["desc"].startswith("本計劃以藝術為媒介"))
        self.assertNotIn("@", json.dumps(ev, ensure_ascii=False), "e-mail addresses are not collected")
        # 報名前、截止後
        (ev,) = self.events("261939", datetime(2026, 9, 21, 9, 0, tzinfo=TW))
        self.assertEqual((ev["status"], ev["statusText"]), ("upcoming", "尚未開放報名"))
        (ev,) = self.events("261939", datetime(2026, 9, 28, 9, 0, tzinfo=TW))
        self.assertEqual((ev["status"], ev["statusText"]), ("closed", "報名截止"))
        # 活動過了就不列出
        self.assertEqual(self.events("261939", datetime(2026, 10, 4, 9, 0, tzinfo=TW)), [])

    def test_times_per_day(self):
        evs = self.events("259713", datetime(2026, 8, 1, 9, 0, tzinfo=TW))
        self.assertEqual([(e["date"], e["start"], e["end"]) for e in evs],
                         [("2026-08-15", "13:30", "16:30"), ("2026-08-30", "09:00", "17:00")])
        self.assertEqual({(e["status"], e["regStart"], e["regEnd"], e["ageText"], e["place"]) for e in evs},
                         {("open", "2026-07-30T16:00", "2026-08-07T15:00", "9–12歲", "願景館及尋夢之森")})
        self.assertEqual(evs[0]["title"], "【Playyyyyy！嘩啦嘩啦實驗室】場次5、6｜小工程師的造河任務：奇幻水道自造營")
        self.assertIn("須連續參加各日", evs[0]["condition"])

    def test_sessions_and_year_inference(self):
        (ev,) = self.events("260929", datetime(2026, 8, 27, 9, 0, tzinfo=TW))
        self.assertEqual((ev["date"], ev["start"], ev["end"]), ("2026-09-05", "13:00", "16:30"), "「9月5日」 has no year")
        self.assertIn("分 2 個時段：13:00–14:30、15:00–16:30", ev["condition"])
        self.assertEqual((ev["status"], ev["statusText"]), ("info", "詳見公告"))

    def test_lecture_is_for_adults(self):
        (ev,) = self.events("263736", datetime(2026, 10, 20, 9, 0, tzinfo=TW))
        self.assertEqual((ev["date"], ev["start"], ev["end"], ev["category"]), ("2026-10-31", "14:00", "16:00", "專題講座"))
        self.assertTrue(ev["adultOnly"], "the site lists lectures under 親職講座")
        self.assertEqual((ev["ageText"], ev["fee"], ev["place"]), (None, None, None))

    def test_event_elsewhere_is_not_listed(self):
        page = fixture("ncfm_261939.html").replace("活動地點｜國家兒童未來館 願景館", "活動地點｜臺南市立美術館")
        logs = []
        events = ncfm.build_events(self.row("261939"), page, self.VENUES, date(2026, 9, 22), date(2027, 1, 1),
                                   datetime(2026, 9, 22, 9, 0, tzinfo=TW), logs.append)
        self.assertEqual(events, [])
        self.assertTrue(any("活動不在願景館" in m and "臺南市立美術館" in m for m in logs))
        logs = []
        events = ncfm.build_events(self.row("261939"), '<div class="essay"><p>相關說明請見附件。</p></div>', self.VENUES,
                                   date(2026, 9, 22), date(2027, 1, 1), datetime(2026, 9, 22, 9, 0, tzinfo=TW), logs.append)
        self.assertEqual(events, [])
        self.assertTrue(any("看不出活動日期" in m for m in logs))

    def test_parse_dates(self):
        ref = date(2026, 12, 1)
        cases = {
            "2026年6月27日（六）、6月28日（日）": ["2026-06-27", "2026-06-28"],
            "115.6.27(六)、6.28(日)；須連續參加2日工作坊。": ["2026-06-27", "2026-06-28"],
            "2026.3.28（六）－3.29（日）": ["2026-03-28", "2026-03-29"],
            "2026/10/3（六）": ["2026-10-03"],
            "12月31日（四）、1月2日（六）": ["2026-12-31", "2027-01-02"],
            "1月9日（六）": ["2027-01-09"],
            "2026年12月5日（六）至12月8日（二）": ["2026-12-05", "2026-12-06", "2026-12-07", "2026-12-08"],
            "8月15日（六） 13:30－16:30、8月30日（日）": ["2026-08-15", "2026-08-30"],
            "每週六": [],
        }
        for text, want in cases.items():
            self.assertEqual([d.isoformat() for d in ncfm.parse_dates(text, ref)], want, text)
        self.assertIsNone(ncfm.parse_dates("2026年12月1日至2027年2月28日", ref), "a long period is not a session")

    def test_parse_reg(self):
        ref = date(2026, 12, 1)
        cases = {
            "2026年7月 30日（四） 16:00 起至2026年8月7日（五）15:00 止": ("2026-07-30T16:00", "2026-08-07T15:00"),
            "2026/9/21(一)12:00—9/27(日) 23:59截止": ("2026-09-21T12:00", "2026-09-27T23:59"),
            "2026年4月14日（二）起至2026年4月23日（四）晚間23:59止（採網路報名）": ("2026-04-14T00:00", "2026-04-23T23:59"),
            "即日起至12月20日（日）止": (None, "2026-12-20T23:59"),
            "12月5日（六）下午2:00起開放報名": ("2026-12-05T14:00", None),
            "即日起額滿為止": (None, None),
        }
        for text, want in cases.items():
            self.assertEqual(ncfm.parse_reg(text, ref), want, text)

    def test_small_parsers(self):
        self.assertEqual(ncfm.clean_title("兒童創意工作坊｜動一動，捏一捏！把感覺變成形狀－即日起開始報名"),
                         "兒童創意工作坊｜動一動，捏一捏！把感覺變成形狀")
        self.assertEqual(ncfm.clean_title("【Playyyyyy！嘩啦嘩啦實驗室】場次3｜出航吧！小小船長的夏日冒險　開放報名中！"),
                         "【Playyyyyy！嘩啦嘩啦實驗室】場次3｜出航吧！小小船長的夏日冒險")
        self.assertEqual(ncfm.clean_title("《Playyyyyy！來玩吧》3/28、3/29即將登場｜活動內容公告"), "《Playyyyyy！來玩吧》3/28、3/29即將登場")
        self.assertEqual(ncfm.parse_ages("本活動建議年齡為8 –10 歲。"), (96, 131, "8–10歲"))
        self.assertEqual(ncfm.parse_ages("國小四至六年級（9-12歲；包含應屆畢業生）"), (108, 155, "9–12歲"))
        self.assertEqual(ncfm.parse_ages("6歲以上兒童"), (72, None, "6歲以上"))
        self.assertEqual(ncfm.parse_ages("一般民眾"), (None, None, None))
        self.assertEqual(ncfm.parse_fee("自由入場，僅部分活動有人數限制"), (0, "免費"))
        self.assertEqual(ncfm.parse_fee("每人 1,200 元"), (1200, "NT$1200"))
        self.assertEqual(ncfm.clean_place("國家兒童未來館願景館及老樹廣場（新北市板橋區漢生東路64號)"), "願景館及老樹廣場")
        self.assertIsNone(ncfm.clean_place("國家兒童未來館 願景館"))
        self.assertEqual(ncfm.parse_times(["14:00－16:30（13:30開放報到）"], date(2026, 10, 1)),
                         ({}, [("14:00", "16:30")]))
        self.assertEqual(ncfm.parse_times(["13:30－16:30（16:30-17:00 為換裝收尾時間）"], date(2026, 7, 1)),
                         ({}, [("13:30", "16:30")]), "times in brackets are notes, not sessions")
        self.assertEqual(ncfm.parse_times(["2026年5月2日（六）下午14:00–16:00"], date(2026, 4, 15)),
                         ({date(2026, 5, 2): ("14:00", "16:00")}, []))

    def test_scrape(self):
        logs = []
        fx = FakeFetcher()
        venues, events = ncfm.scrape(fx, CONFIG["ncfm"], TODAY, HORIZON, datetime(2026, 12, 3, 9, 0, tzinfo=TW),
                                     logs.append)
        self.assertEqual(events, [], "the fixture announcements are all in the past")
        (v,) = venues
        self.assertEqual({k: v[k] for k in ("id", "source", "type", "kindLabel", "name", "address", "lastOpenDay", "near")}, {
            "id": "ncfm-vision", "source": "ncfm", "type": "public", "kindLabel": "國家兒童未來館",
            "name": "國家兒童未來館願景館", "address": "新北市板橋區漢生東路64號", "lastOpenDay": "2026-12-27",
            "near": ["banqiao"]})
        self.assertTrue(v["hours"].endswith("；最後開館日 12/27（日）"))
        self.assertEqual(v["booking"], CONFIG["ncfm"]["listUrl"])
        self.assertFalse(v.get("noEvents"), "the site reads its activities")
        # 列表、參觀資訊，以及 90 天內發布的 4 則公告
        self.assertEqual(len(fx.calls), 6)
        self.assertIn("  國家兒童未來館：活動公告 10 則，近 90 天發布 4 則，近期場次 0 場", logs)
        self.assertIn("  國家兒童未來館願景館：最後開館日 2026-12-27", logs)

    def test_last_day_falls_back_to_config(self):
        logs = []
        venues, _ = ncfm.scrape(FakeFetcher(fail=("cp.aspx",)), CONFIG["ncfm"], TODAY, HORIZON,
                                datetime(2026, 12, 3, 9, 0, tzinfo=TW), logs.append)
        self.assertEqual(venues[0]["lastOpenDay"], CONFIG["ncfm"]["venue"]["lastOpenDay"])
        self.assertTrue(any("讀不到願景館參觀資訊" in m for m in logs))
        # 參觀資訊延後最後開館日：以參觀資訊為準
        later = fixture("ncfm_visit.html").replace("115年12月27日", "116年1月31日")
        venues, _ = ncfm.scrape(FakeFetcher(replace={"cp.aspx": later}), CONFIG["ncfm"], TODAY, HORIZON,
                                datetime(2026, 12, 3, 9, 0, tzinfo=TW), logs.append)
        self.assertEqual(venues[0]["lastOpenDay"], "2027-01-31")
        self.assertTrue(venues[0]["hours"].endswith("；最後開館日 1/31（日）"))


class ToybankTests(unittest.TestCase):
    """新北市玩具銀行「玩聚窩」：入館須知、主題特展與活動報報。"""

    VENUE = CONFIG["toybank"]["venue"]

    def page(self) -> dict:
        return json.loads(fixture("toybank_playground.json"))["result"][0]

    def rows(self) -> list[dict]:
        return json.loads(fixture("toybank_events.json"))["result"]

    def rules(self) -> dict:
        return toybank.parse_rules(toybank.html_lines(self.page()["pg_rule_content"]))

    def test_rules(self):
        r = self.rules()
        self.assertEqual(r["days"], ["三", "六", "日"])
        self.assertEqual(r["sessions"], [
            {"label": "上午場", "start": "09:00", "end": "12:00", "last": "11:00"},
            {"label": "下午場", "start": "14:00", "end": "17:00", "last": "16:00"}])
        self.assertEqual((r["online"], r["onsite"], r["post"], r["noRefill"], r["socks"]),
                         (200, 50, "每週二晚上 8 點", True, True))
        self.assertEqual(r["address"], "新北市板橋區縣民大道二段88號3樓")
        # 設定檔的備用文字與官網目前的入館須知一致
        self.assertEqual((toybank.hours_text(r), toybank.reg_text(r)), (self.VENUE["hours"], self.VENUE["regRule"]))
        logs = []
        toybank.compare_rules(r, self.VENUE, logs.append)
        self.assertEqual(logs, [])

    def test_changed_rules_are_logged_and_used(self):
        lines = [x.replace("14:00-17:00", "13:30-17:00").replace("200 人", "180 人")
                 for x in toybank.html_lines(self.page()["pg_rule_content"])]
        r = toybank.parse_rules(lines)
        logs = []
        toybank.compare_rules(r, self.VENUE, logs.append)
        self.assertEqual(len(logs), 2, "hours and booking differ from the config")
        v = toybank.build_venue(self.VENUE, r, None, TODAY)
        self.assertIn("下午場 13:30–17:00", v["hours"])
        self.assertIn("每場網路預約 180 人", v["regRule"])
        self.assertIsNone(v["checked"])

    def test_unreadable_rules_fall_back_to_config(self):
        self.assertEqual(toybank.parse_rules(["玩聚窩改版中"]), {"noRefill": False, "socks": False})
        v = toybank.build_venue(self.VENUE, {}, None, TODAY)
        self.assertEqual((v["hours"], v["regRule"], v["checked"]),
                         (self.VENUE["hours"], self.VENUE["regRule"], self.VENUE["checked"]))
        logs = []
        toybank.compare_rules({}, self.VENUE, logs.append)
        self.assertEqual(len(logs), 2)

    def test_venue_card(self):
        v = toybank.build_venue(self.VENUE, self.rules(), None, TODAY)
        self.assertEqual((v["id"], v["source"], v["type"], v["city"], v["kindLabel"], v["near"]),
                         ("toybank-playground", "toybank", "public", "新北市", "玩具銀行", ["banqiao"]))
        self.assertEqual(v["booking"], "https://www.facebook.com/toybankntpc")
        self.assertEqual(v["links"][0], {"label": "預約表單（玩具銀行臉書粉專）", "url": v["booking"]},
                         "the booking button takes the label of the matching link")
        self.assertIn("穿襪子", v["hint"])

    def test_theme(self):
        theme = toybank.parse_theme(toybank.html_lines(self.page()["pg_class_content"]))
        self.assertEqual((theme["title"], theme["start"], theme["end"]),
                         ("《跟著玩具車一起遊新北》", date(2026, 5, 2), date(2026, 12, 13)))
        self.assertEqual(toybank.theme_text(theme, TODAY),
                         "主題特展《跟著玩具車一起遊新北》（2026/5/2–12/13）；主題導覽 每月第一週的週三、六、日 上午 10:30；"
                         "共玩課程 每週三、六、日上午 10:30、下午 15:30（名額有限，入館時向服務台報名）")
        self.assertIsNone(toybank.theme_text(theme, date(2026, 12, 14)), "the theme has ended")
        self.assertIsNone(toybank.parse_theme(["主題更換中"]))

    def test_events(self):
        logs = []
        now = datetime(2026, 7, 1, 10, 0, tzinfo=TW)
        events = toybank.build_events(self.rows(), self.VENUE, ["三", "六", "日"], date(2026, 7, 1),
                                      date(2026, 9, 1), now, logs.append)
        (e,) = events
        self.assertEqual((e["id"], e["venueId"], e["title"], e["date"], e["start"], e["end"]),
                         ("tb-142-2026-08-01-1500", "toybank-playground", "親子感統體能認知遊戲課",
                          "2026-08-01", "15:00", "16:00"))
        self.assertEqual((e["status"], e["statusText"], e["fee"], e["feeText"]), ("onsite", "現場報名", 0, "免費"))
        self.assertIn("入館資格", e["condition"])
        self.assertTrue(e["url"].endswith("event.php?id=142&page=content"))
        self.assertNotIn("http", e["desc"])
        # 4/11–7/11 的系列課程沒有逐日場次；物流中心的市集、宣傳活動不收錄
        self.assertEqual(logs, ["  ! 玩聚窩：活動期間超過 14 天，沒有逐日的場次，未列出：收納小達人養成班"])

    def test_multi_day_activities_use_open_days(self):
        row = dict(self.rows()[0], ev_type=3, ev_address="玩聚窩", ev_dateStart="2026-12-02 00:00:00",
                   ev_dateEnd="2026-12-06 23:00:00", ev_content="免費參加")
        events = toybank.build_events([row], self.VENUE, ["三", "六", "日"], TODAY, HORIZON,
                                      datetime(2026, 12, 1, tzinfo=TW), _log)
        self.assertEqual([(e["date"], e["start"], e["end"]) for e in events],
                         [("2026-12-05", None, None), ("2026-12-06", None, None)],
                         "12/2 is before today; 12/3–12/4 are closed days")

    def test_status(self):
        now = datetime(2026, 12, 3, 12, 0)
        base = {"ev_sign_up": 1, "ev_sign_up_way": 0, "ev_signStart": "2026-12-01 00:00:00",
                "ev_signEnd": "2026-12-10 23:59:00", "count": 5}
        self.assertEqual(toybank.status_of(base, now), ("open", "報名中", 5))
        self.assertEqual(toybank.status_of(base, now.replace(tzinfo=TW)), ("open", "報名中", 5),
                         "the build passes Taiwan time with a time zone")
        self.assertEqual(toybank.status_of(dict(base, count=0), now), ("full", "額滿", 0))
        self.assertEqual(toybank.status_of(dict(base, ev_signStart="2026-12-05 00:00:00"), now)[0], "upcoming")
        self.assertEqual(toybank.status_of(dict(base, ev_signEnd="2026-12-02 23:59:00"), now)[0], "closed")
        self.assertEqual(toybank.status_of({"ev_sign_up": 0, "ev_sign_up_way": 1}, now), ("onsite", "現場報名", None))
        self.assertEqual(toybank.status_of({"ev_sign_up": 0, "ev_sign_up_way": 0}, now), ("info", "不用報名", None))
        self.assertEqual(toybank.status_of({"ev_sign_up": 0, "ev_sign_up_way": 2}, now), ("info", "詳見公告", None))

    def test_scrape_and_bad_responses(self):
        logs = []
        fx = FakeFetcher()
        venues, events = toybank.scrape(fx, CONFIG["toybank"], TODAY, HORIZON,
                                        datetime(2026, 12, 3, 12, 0), logs.append)
        self.assertEqual(([v["id"] for v in venues], events), (["toybank-playground"], []))
        self.assertEqual(fx.count, 2)
        self.assertIn("主題特展《跟著玩具車一起遊新北》", venues[0]["notes"])
        self.assertEqual(logs[-1], "  玩聚窩：活動報報 5 則，近期場次 0 場")
        with self.assertRaises(ValueError):
            toybank.scrape(FakeFetcher(replace={"model_event.php": '{"status": 0, "message": "error"}'}),
                           CONFIG["toybank"], TODAY, HORIZON, datetime(2026, 12, 3), _log)


if __name__ == "__main__":
    unittest.main()
