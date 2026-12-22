"""End-to-end run of the orchestrator with every HTTP call served from fixtures."""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

from scraper import build, culture
from scraper.common import TW
from scraper.exhibitions import CITIES
from tests.fakes import FakeFetcher, fixture

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "config" / "sites.json").read_text(encoding="utf-8"))
LOCATIONS = CONFIG["locations"]
FROZEN_DAY = date(2026, 12, 3)
FROZEN_NOW = datetime(2026, 12, 3, 12, 40, tzinfo=TW)


def run_build(out_dir: Path, *extra: str, fail: tuple[str, ...] = (), config: Path | None = None,
              replace: dict[str, str] | None = None) -> int:
    def make_fetcher(*args, **kwargs):
        return FakeFetcher(fail=fail, replace=replace)

    with mock.patch.object(build, "Fetcher", make_fetcher), \
            mock.patch.object(build, "today_tw", return_value=FROZEN_DAY), \
            mock.patch.object(build, "now_tw", return_value=FROZEN_NOW), \
            mock.patch.object(build, "log", lambda _m: None):
        return build.main(["--config", str(config or ROOT / "config" / "sites.json"),
                           "--out", str(out_dir), "--delay", "0", *extra])


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def load(self, name: str) -> dict:
        return json.loads((self.out / name).read_text(encoding="utf-8"))

    def test_full_run(self):
        self.assertEqual(run_build(self.out), 0)
        events = self.load("events.json")
        venues = self.load("venues.json")
        self.assertEqual(events["today"], "2026-12-03")
        self.assertTrue(all(s["ok"] for s in events["sources"].values()))
        self.assertEqual({e["source"] for e in events["events"]},
                         {"taipei", "ntpc", "hsinyi", "culture", "lib-ntpc", "lib-tpml"})
        keys = [(e["date"], e.get("start") or "99:99") for e in events["events"]]
        self.assertEqual(keys, sorted(keys), "events are sorted by date and time")
        ids = [e["id"] for e in events["events"]]
        self.assertEqual(len(ids), len(set(ids)))

        # 新北入館時段另存 spaces.json；各館可預約的時段數先算好放在場館資料
        spaces = self.load("spaces.json")
        self.assertTrue(spaces["events"])
        self.assertEqual({e["kind"] for e in spaces["events"]}, {"space"})
        self.assertNotIn("space", {e.get("kind") for e in events["events"]})
        self.assertEqual(spaces["horizon"], (FROZEN_DAY + timedelta(days=CONFIG["spaceHorizonDays"])).isoformat())
        expected: dict[str, dict[str, int]] = {}
        for e in spaces["events"]:
            if e["status"] == "open":
                expected.setdefault(e["venueId"], {}).setdefault(e["date"], 0)
                expected[e["venueId"]][e["date"]] += 1
        self.assertTrue(expected)
        self.assertEqual({v["id"]: v["openSlots"] for v in venues["venues"] if "openSlots" in v}, expected)

        by_id = {v["id"]: v for v in venues["venues"]}
        self.assertIn("tp-1022", by_id)
        self.assertIn("nt-Z0035", by_id)
        self.assertNotIn("tp-1008", by_id, "北投 is not near any location")
        self.assertEqual(by_id["tp-1020"]["calendars"][0]["month"], "2026-12")
        self.assertEqual(by_id["paid-hsinyi-sun"]["type"], "paid")
        self.assertEqual(by_id["paid-papark-tucheng"]["near"], ["banqiao", "tucheng"], "tabs in config order")
        # 信誼的台中場課程歸台中信誼親子書房，只出現在臺中市區
        bookroom = by_id["paid-hsinyi-taichung"]
        self.assertEqual((bookroom["type"], bookroom["near"]), ("paid", ["taichung"]))
        hsinyi_venues = {e["venueId"] for e in events["events"] if e["source"] == "hsinyi"}
        self.assertEqual(hsinyi_venues, {"paid-hsinyi-sun", "paid-hsinyi-taichung"})
        self.assertTrue(all(e["venueId"] in by_id for e in events["events"] if e.get("venueId")),
                        "every event belongs to a listed venue")
        self.assertTrue(all(v.get("near") for v in venues["venues"]), "every venue is near some location")
        self.assertEqual([loc["id"] for loc in venues["locations"]], [loc["id"] for loc in LOCATIONS])

    def test_open_days_and_holidays(self):
        """場館資訊的「哪天開放」：每週開放日、只開上午或下午的星期、國定假日（辦公日曆表）與推算出的休館日。"""
        self.assertEqual(run_build(self.out), 0)
        venues = self.load("venues.json")
        self.assertEqual(venues["holidays"], [{"date": "2026-12-25", "name": "行憲紀念日"},
                                              {"date": "2027-01-01", "name": "中華民國開國紀念日"}], "60 天內")
        status = self.load("events.json")["sources"]["holidays"]
        self.assertTrue(status["ok"])
        self.assertEqual(status["count"], 11, "120 天內的國定假日（含春節與補假）")
        by_id = {v["id"]: v for v in venues["venues"]}
        taipei = by_id["tp-1020"]  # 臺北市親子館：週一及國定假日休館
        self.assertEqual((taipei["openDays"], taipei["onHolidays"]), ([0, 2, 3, 4, 5, 6], "closed"))
        self.assertIn({"date": "2026-12-25", "text": "行憲紀念日休館"}, taipei["closures"])
        self.assertNotIn("openDays", by_id["lb-tp-764e9ba0"], "圖書館沒有開放時間：網站顯示請查官網")
        self.assertEqual(by_id["nt-Z0011"]["halfDays"], {"0": "am"}, "新北市親子館週日只開上午")
        self.assertNotIn("halfDays", taipei, "臺北市親子館開放日整天開放")
        expo = {v["id"]: v for v in self.load("exhibitions.json")["venues"]}
        self.assertEqual(expo["tfam"]["onHolidays"], "weekly")
        self.assertIn({"date": "2026-12-07", "text": "每月第一個週一休館"}, expo["xinban"]["closures"])
        self.assertEqual((expo["tmofa-kids"]["parent"], expo["tmofa-kids"]["tab"]), ("tmofa", "art"))

        # 辦公日曆表讀取失敗：沿用上次的國定假日，國定假日休館的館照樣標出休館日
        self.assertEqual(run_build(self.out, fail=("data.ntpc.gov.tw",)), 0)
        venues = self.load("venues.json")
        self.assertEqual(len(venues["holidays"]), 2)
        self.assertFalse(self.load("events.json")["sources"]["holidays"]["ok"])
        taipei = next(v for v in venues["venues"] if v["id"] == "tp-1020")
        self.assertIn({"date": "2027-01-01", "text": "中華民國開國紀念日休館"}, taipei["closures"])

    def test_baby_facilities(self):
        """嬰幼兒設施與 1 大 1 嬰票價（config/facilities.json）併入活動場館與展館。"""
        self.assertEqual(run_build(self.out), 0)
        by_id = {v["id"]: v for v in self.load("venues.json")["venues"]}
        expo = {v["id"]: v for v in self.load("exhibitions.json")["venues"]}
        zhongzheng = by_id["tp-1022"]["fac"]
        self.assertEqual([it["k"] for it in zhongzheng["items"]], ["nursing", "baby", "parking", "other"])
        self.assertEqual(zhongzheng["items"][0]["c"], "哺乳室（同棟）")
        self.assertEqual(zhongzheng["checked"], "2026-12-22")
        for v in list(by_id.values()) + list(expo.values()):
            fac = v.get("fac")
            if not fac:
                continue
            n = len(fac["sources"])
            self.assertTrue(all(0 <= i < n for it in fac["items"] for i in it["src"]), v["id"])
            self.assertTrue(all(s["url"].startswith("https://") for s in fac["sources"]))
        sun = by_id["paid-hsinyi-sun"]["fac"]["price"]
        self.assertEqual([r["price"] for r in sun["rules"]], [225, 250])
        self.assertEqual(by_id["paid-hsinyi-sun"]["fac"]["sources"][sun["src"][0]]["url"],
                         "https://store.kimy.com.tw/familysquare/reservation")
        self.assertIn("fac", expo["cksmh"])
        self.assertEqual([it["k"] for it in expo["cksmh"]["fac"]["items"]], ["nursing", "diaper", "elevator"])
        self.assertNotIn("fac", by_id["paid-gymboree-banqiao"], "沒有查到官方資料的館不寫 fac")
        self.assertNotIn("price", by_id["paid-papark-tucheng"]["fac"], "沒有官方的嬰兒票價就不寫")

    def test_taichung_venues(self):
        # 補充清單用固定的測試資料，不受設定檔內容影響
        cfg = json.loads(json.dumps(CONFIG))
        cfg["taichung"]["extraVenues"] = [{"name": "補充測試館", "district": "西區",
                                           "address": "臺中市西區測試路一段1號", "lat": 24.14, "lng": 120.66}]
        path = self.out / "sites-test.json"
        path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        names = ["北區親子館", "補充測試館", "西屯親子館", "南區親子館"]

        self.assertEqual(run_build(self.out, config=path), 0)
        status = self.load("events.json")["sources"]["tc"]
        self.assertEqual((status["ok"], status["count"]), (True, 4), "the source is counted in venues")
        tc = {v["name"]: v for v in self.load("venues.json")["venues"] if v["source"] == "tc"}
        self.assertEqual(sorted(tc), sorted(names), "a venue missing from the roster comes from the config")
        self.assertTrue(all(v["near"] == ["taichung"] and v["noEvents"] for v in tc.values()))
        self.assertEqual({n for n, v in tc.items() if v.get("approx", False)}, {"補充測試館"}, "false values are omitted")
        self.assertEqual({n for n, v in tc.items() if v.get("hint")}, {"補充測試館"})

        # 名冊抓不到：名冊上的館沿用上次的資料，設定檔的修改（例如新增臉書連結）照樣生效
        fb = [{"label": "最新活動（臉書）", "url": "https://www.facebook.com/example/"}]
        cfg["taichung"]["extraVenues"][0]["links"] = fb
        path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(run_build(self.out, fail=("newdatacenter.taichung.gov.tw",), config=path), 0)
        status = self.load("events.json")["sources"]["tc"]
        self.assertEqual((status["ok"], status["count"]), (False, 4))
        kept = {v["name"]: v for v in self.load("venues.json")["venues"] if v["source"] == "tc"}
        self.assertEqual(sorted(kept), sorted(names), "the previous list is kept")
        self.assertEqual(kept["補充測試館"]["links"], fb)
        self.assertEqual({n: v for n, v in kept.items() if n != "補充測試館"},
                         {n: v for n, v in tc.items() if n != "補充測試館"}, "roster venues are carried over unchanged")

        self.assertEqual(run_build(self.out, "--sources", "ntpc", config=path), 0)
        status = self.load("events.json")["sources"]["tc"]
        self.assertEqual((status["ok"], status["count"]), (False, 4), "a partial run carries the status over")
        self.assertEqual(len([v for v in self.load("venues.json")["venues"] if v["source"] == "tc"]), 4)

        cfg["taichung"]["extraVenues"] = []
        path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(run_build(self.out, fail=("newdatacenter.taichung.gov.tw",), config=path), 0)
        self.assertEqual(self.load("events.json")["sources"]["tc"]["count"], 3)
        kept = [v["name"] for v in self.load("venues.json")["venues"] if v["source"] == "tc"]
        self.assertEqual(sorted(kept), sorted(["北區親子館", "西屯親子館", "南區親子館"]),
                         "a venue removed from the config is dropped")

    def test_friendly_parks(self):
        """臺北市育兒友善園：只有場館（以園數計），只列出鄰近地點的園；抓不到時沿用上次的園。"""
        names = ["和平Kids Care館", "娃娃藝術探索屋", "大安小古意歡樂園", "愛Fun電友善園", "親子手語故事屋"]
        self.assertEqual(run_build(self.out), 0)
        status = self.load("events.json")["sources"]["friendly"]
        self.assertEqual((status["ok"], status["count"]), (True, 5), "the source is counted in parks")
        parks = [v for v in self.load("venues.json")["venues"] if v["source"] == "friendly"]
        self.assertEqual(sorted(v["name"] for v in parks), sorted(names))
        for v in parks:
            self.assertEqual((v["type"], v["kindLabel"], v["city"]), ("public", "育兒友善園", "臺北市"))
            self.assertTrue(v["noEvents"] and v["operator"] and v["hours"] and v["phone"] and v["near"])
            self.assertEqual(v["links"][0]["label"], "最新活動（臉書）")
        self.assertFalse([e for e in self.load("events.json")["events"] if str(e.get("venueId")).startswith("fp-")])

        self.assertEqual(run_build(self.out, replace={"FriendlyChildcareAboutUs": "<html>改版了</html>"}), 0)
        status = self.load("events.json")["sources"]["friendly"]
        self.assertEqual((status["ok"], status["count"]), (False, 5))
        self.assertEqual([v for v in self.load("venues.json")["venues"] if v["source"] == "friendly"], parks,
                         "the previous parks are kept")

        self.assertEqual(run_build(self.out, "--sources", "ntpc"), 0)
        self.assertEqual(self.load("events.json")["sources"]["friendly"], status, "a partial run carries the status over")

        # 地點設定改了：沿用的園依目前的地點重新判斷遠近
        cfg = json.loads(json.dumps(CONFIG))
        cfg["locations"] = [loc for loc in cfg["locations"] if loc["id"] != "east"]
        path = self.out / "sites-test.json"
        path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(run_build(self.out, fail=("FriendlyChild",), config=path), 0)
        kept = [v["name"] for v in self.load("venues.json")["venues"] if v["source"] == "friendly"]
        self.assertEqual(sorted(kept), sorted(n for n in names if n != "親子手語故事屋"))
        self.assertEqual(self.load("events.json")["sources"]["friendly"]["count"], 4, "only listed parks are counted")

        self.assertEqual(run_build(self.out), 0)
        status = self.load("events.json")["sources"]["friendly"]
        self.assertEqual((status["ok"], status["count"]), (True, 5), "the source recovers")

    def test_ncfm_vision_pavilion(self):
        """國家兒童未來館願景館：設定檔指定地點分頁；願景館的活動掛在這館；最後開館日過了就不列出。"""
        self.assertEqual(run_build(self.out), 0)
        status = self.load("events.json")["sources"]["ncfm"]
        self.assertEqual((status["ok"], status["count"]), (True, 0), "the fixture announcements are all in the past")
        (v,) = [v for v in self.load("venues.json")["venues"] if v["source"] == "ncfm"]
        self.assertEqual((v["id"], v["type"], v["kindLabel"], v["near"], v["lastOpenDay"]),
                         ("ncfm-vision", "public", "國家兒童未來館", ["banqiao"], "2026-12-27"))
        self.assertNotIn("distances", v)

        # 願景館的近期活動（把樣本公告的日期改到 12 月）
        page = (fixture("ncfm_261939.html").replace("2026/10/3（六）", "2026/12/12（六）")
                .replace("2026/9/21(一)12:00&mdash;9/27(日) 23:59截止", "2026/12/1(二)12:00&mdash;12/7(一) 23:59截止"))
        self.assertEqual(run_build(self.out, replace={"s=261939": page}), 0)
        events = [e for e in self.load("events.json")["events"] if e["source"] == "ncfm"]
        self.assertEqual([(e["id"], e["venueId"], e["status"]) for e in events],
                         [("nc-261939-2026-12-12-1000", "ncfm-vision", "open")])
        self.assertNotIn("near", events[0], "the event takes its tabs from the venue")
        self.assertEqual(self.load("events.json")["sources"]["ncfm"]["count"], 1)

        # 官網讀不到：沿用上次的活動，場館依設定檔重建
        self.assertEqual(run_build(self.out, fail=("www.ncfm.gov.tw",)), 0)
        status = self.load("events.json")["sources"]["ncfm"]
        self.assertEqual((status["ok"], status["count"]), (False, 1))
        self.assertEqual([v["lastOpenDay"] for v in self.load("venues.json")["venues"] if v["source"] == "ncfm"],
                         ["2026-12-27"])

        # 參觀資訊的最後開館日已過：不再列出這館
        closed = fixture("ncfm_visit.html").replace("115年12月27日", "115年12月1日")
        self.assertEqual(run_build(self.out, replace={"cp.aspx": closed}), 0)
        self.assertFalse([v for v in self.load("venues.json")["venues"] if v["source"] == "ncfm"])
        self.assertTrue(self.load("events.json")["sources"]["ncfm"]["ok"])

    def test_toybank_playground(self):
        """玩聚窩：開放時間與入館方式取自官網入館須知；活動報報的親子活動掛在這館；官網讀不到時沿用。"""
        self.assertEqual(run_build(self.out), 0)
        status = self.load("events.json")["sources"]["toybank"]
        self.assertEqual((status["ok"], status["count"]), (True, 0), "the fixture activities are all in the past")
        (v,) = [v for v in self.load("venues.json")["venues"] if v["source"] == "toybank"]
        self.assertEqual((v["id"], v["type"], v["city"], v["kindLabel"], v["near"], v["fee"]),
                         ("toybank-playground", "public", "新北市", "玩具銀行", ["banqiao"], "免費"))
        cfg = CONFIG["toybank"]["venue"]
        self.assertEqual((v["hours"], v["regRule"]), (cfg["hours"], cfg["regRule"]), "the config matches the live rules")
        self.assertNotIn("checked", v, "read from the official rules, so no manual check date")
        self.assertIn("主題特展《跟著玩具車一起遊新北》（2026/5/2–12/13）", v["notes"])
        self.assertNotIn("distances", v)

        # 活動報報的親子活動（把樣本的日期改到 12 月）
        rows = json.loads(fixture("toybank_events.json"))
        for r in rows["result"]:
            if r["ev_id"] == 142:
                r["ev_dateStart"], r["ev_dateEnd"] = "2026-12-06 15:00:00", "2026-12-06 16:00:00"
        self.assertEqual(run_build(self.out, replace={"model_event.php": json.dumps(rows)}), 0)
        events = [e for e in self.load("events.json")["events"] if e["source"] == "toybank"]
        self.assertEqual([(e["id"], e["venueId"], e["start"], e["end"], e["status"], e["fee"]) for e in events],
                         [("tb-142-2026-12-06-1500", "toybank-playground", "15:00", "16:00", "onsite", 0)])

        # 官網讀不到：沿用上次的活動，場館依設定檔重建、開放時間沿用上次從官網讀到的
        self.assertEqual(run_build(self.out, fail=("toybank.ntpc.gov.tw",)), 0)
        status = self.load("events.json")["sources"]["toybank"]
        self.assertEqual((status["ok"], status["count"]), (False, 1))
        (v,) = [v for v in self.load("venues.json")["venues"] if v["source"] == "toybank"]
        self.assertEqual((v["hours"], v.get("notes")), (cfg["hours"], None))

        # 入館須知讀不到（活動報報正常）：開放時間與入館方式改用設定檔，並註明人工查核日期
        self.assertEqual(run_build(self.out, replace={"model_playground.php": '{"status": 0}'}), 0)
        self.assertTrue(self.load("events.json")["sources"]["toybank"]["ok"])
        (v,) = [v for v in self.load("venues.json")["venues"] if v["source"] == "toybank"]
        self.assertEqual((v["hours"], v["regRule"], v["checked"]), (cfg["hours"], cfg["regRule"], cfg["checked"]))

    def test_published_data_hides_location_positions(self):
        """公開的資料檔不含地點的座標、半徑與距離；各館只記得屬於哪些地點分頁，依設定檔的地點順序排列。"""
        self.assertEqual(run_build(self.out), 0)
        venues_doc = self.load("venues.json")
        self.assertEqual(venues_doc["locations"],
                         [{k: loc[k] for k in ("id", "name", "fullName", "districts") if k in loc} for loc in LOCATIONS],
                         "only the tab names are published")

        def walk(node):
            if isinstance(node, dict):
                for key, val in node.items():
                    self.assertNotIn(key, ("km", "distances", "radiusKm"))
                    walk(val)
            elif isinstance(node, list):
                for val in node:
                    walk(val)

        for name in ("events.json", "spaces.json", "venues.json", "exhibitions.json"):
            walk(self.load(name))
        order = [loc["id"] for loc in LOCATIONS]
        events = [e for e in self.load("events.json")["events"] if "near" in e]
        self.assertTrue(events, "文化部展演 carry their tabs")
        for r in venues_doc["venues"] + events:
            self.assertTrue(r["near"] and all(isinstance(n, str) for n in r["near"]), r["id"])
            self.assertEqual(r["near"], sorted(r["near"], key=order.index), "tabs in config order, not by distance")
        keys = [(build.VENUE_ORDER[v["type"]], v["id"]) for v in venues_doc["venues"]]
        self.assertEqual(keys, sorted(keys), "venues are listed by type and id, not by distance")

    def test_library_venues(self):
        self.assertEqual(run_build(self.out), 0)
        venues = self.load("venues.json")["venues"]
        events = self.load("events.json")
        libs = {v["name"]: v for v in venues if v["type"] == "library"}
        self.assertIn("新北市立圖書館總館", libs)
        self.assertIn("臺北市立圖書館總館", libs)
        main = libs["新北市立圖書館總館"]
        self.assertEqual(main["near"], ["banqiao"], "the 板橋 tab lists 新北市立圖書館總館")
        used = {e.get("venueId") for e in events["events"]}
        self.assertTrue(all(v["id"] in used for v in libs.values()), "only branches with activities are listed")
        self.assertEqual(events["sources"]["lib-ntpc"]["label"], "新北市立圖書館（活動報名網、說故事公告）")
        kinds = {e["kind"] for e in events["events"] if e["source"].startswith("lib-")}
        self.assertEqual(kinds, {"library"})

    def test_failed_library_keeps_previous_branches(self):
        self.assertEqual(run_build(self.out), 0)
        before = [e for e in self.load("events.json")["events"] if e["source"] == "lib-ntpc"]
        self.assertTrue(before)
        self.assertEqual(run_build(self.out, fail=("atpass.ntpclib.gov.tw",)), 0)
        doc = self.load("events.json")
        after = [e for e in doc["events"] if e["source"] == "lib-ntpc"]
        self.assertEqual(after, [dict(e, stale=True) for e in before])
        self.assertFalse(doc["sources"]["lib-ntpc"]["ok"])
        self.assertTrue(doc["sources"]["lib-tpml"]["ok"], "the Taipei library is unaffected")
        names = {v["name"] for v in self.load("venues.json")["venues"]}
        self.assertIn("新北市立圖書館總館", names, "branches of the failed source are kept with their activities")

    def test_exhibitions(self):
        self.assertEqual(run_build(self.out), 0)
        doc = self.load("exhibitions.json")
        self.assertEqual((doc["today"], doc["horizon"]), ("2026-12-03", "2027-06-01"))
        self.assertEqual(list(doc["sources"])[0], "ex-culture")
        self.assertTrue(all(s["ok"] for s in doc["sources"].values()))
        items = doc["exhibitions"]
        ids = [e["id"] for e in items]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual({e["tab"] for e in items}, {"expo", "art"})
        self.assertEqual({e["city"] for e in items}, set(CITIES), "臺北、新北、桃園、臺中、臺南")
        self.assertTrue(all(e.get("end", "9999") >= "2026-12-03" for e in items), "finished exhibitions are dropped")
        self.assertEqual(len(items), 45)
        self.assertEqual({e["source"] for e in items}, set(doc["sources"]), "every source contributes")
        kid = {e["title"]: (e["tab"], e["kidWhy"]) for e in items if e.get("kid")}
        self.assertEqual(len(kid), 20)
        self.assertEqual(kid["巴魯巴的謎題"], ("art", "兒童美術館展覽（以兒童與親子為對象）"))
        self.assertEqual(kid["角落任務"], ("art", "中美館藝術教育展（全齡互動）"))
        self.assertEqual(kid["聖誕．紅妝花展"], ("expo", "科博館特展（自然科學教育，適合親子）"))
        self.assertEqual(kid["I Spy Love，發現愛"], ("art", "兒童展區：兒童藝術教育中心"))
        self.assertEqual(kid["TOMICA & PLARAIL交通慶典 in TAIPEI"], ("expo", "兒童向主題「TOMICA」"))
        self.assertTrue(all("kidWhy" not in e for e in items if not e.get("kid")))
        democracy = [e["source"] for e in items if "她的民主路" in e["title"]]
        self.assertEqual(democracy, ["ex-cksmh"], "the culture.tw copy of an official record is dropped")
        stamps = [e for e in items if "郵票特展" in e["title"]]
        self.assertEqual([(e["start"], e["end"]) for e in stamps], [("2026-07-11", "2027-01-03")])
        # 新板藝廊：當期展覽（一般藝術展，只在「也顯示一般展覽」時出現）；已結束的展覽預告不列出
        xinban = [e for e in items if e["source"] == "ex-xinban"]
        self.assertEqual([(e["title"], e["tab"], e["city"], e.get("kid"), e["start"], e["end"], e["fee"]) for e in xinban],
                         [("凝視日常—王慶成、簡川特雙個展", "art", "新北市", None, "2026-11-27", "2027-01-24", "免費")])
        self.assertEqual(doc["sources"]["ex-xinban"]["count"], 1)

    def test_compact_records(self):
        run_build(self.out)
        text = (self.out / "events.json").read_text(encoding="utf-8")
        records = self.load("events.json")["events"]
        self.assertTrue(records)
        for r in records:
            self.assertFalse([k for k, v in r.items() if v is None or v is False or v == []],
                             "None/False/[] fields are omitted")
        lines = [ln for ln in text.splitlines() if ln.startswith('    {"')]
        self.assertEqual(len(lines), len(records), "one record per line")

    def ntpc_records(self) -> list[dict]:
        return [e for name in ("events.json", "spaces.json")
                for e in self.load(name)["events"] if e["source"] == "ntpc"]

    def test_failed_source_keeps_previous_records(self):
        self.assertEqual(run_build(self.out), 0)
        before = self.ntpc_records()
        self.assertIn("space", {e["kind"] for e in before})
        slots = {v["id"]: v["openSlots"] for v in self.load("venues.json")["venues"] if "openSlots" in v}
        self.assertTrue(slots)

        code = run_build(self.out, fail=("lovebaby.sw.ntpc.gov.tw",))
        self.assertEqual(code, 0, "a single failing source is not fatal")
        doc = self.load("events.json")
        after = self.ntpc_records()
        self.assertEqual(len(after), len(before), "activities and entry slots are both kept")
        self.assertTrue(all(e.get("stale") for e in after))
        self.assertEqual({v["id"]: v["openSlots"] for v in self.load("venues.json")["venues"] if "openSlots" in v},
                         slots, "open slot counts come from the kept slots")
        self.assertFalse(doc["sources"]["ntpc"]["ok"])
        self.assertEqual(doc["sources"]["ntpc"]["updatedAt"], FROZEN_NOW.isoformat())
        venues = self.load("venues.json")["venues"]
        self.assertIn("nt-Z0035", {v["id"] for v in venues}, "venues of the failed source are kept")

    def test_failed_museum_keeps_previous_exhibitions(self):
        self.assertEqual(run_build(self.out), 0)
        before = [e for e in self.load("exhibitions.json")["exhibitions"] if e["source"] == "ex-tfam"]
        self.assertEqual(len(before), 3)

        self.assertEqual(run_build(self.out, fail=("www.tfam.museum",)), 0)
        doc = self.load("exhibitions.json")
        after = [e for e in doc["exhibitions"] if e["source"] == "ex-tfam"]
        self.assertEqual([dict(e, stale=True) for e in before], after)
        status = doc["sources"]["ex-tfam"]
        self.assertEqual((status["ok"], status["count"], status["updatedAt"]), (False, 3, FROZEN_NOW.isoformat()))
        self.assertIn("simulated outage", status["error"])
        self.assertTrue(doc["sources"]["ex-ntcam"]["ok"], "other museums are unaffected")
        self.assertTrue(self.load("events.json")["sources"]["taipei"]["ok"])

    def test_partial_run_leaves_other_sources_untouched(self):
        self.assertEqual(run_build(self.out), 0)
        first = self.load("events.json")
        self.assertEqual(run_build(self.out, "--sources", "ntpc"), 0)
        doc = self.load("events.json")
        for src in ("taipei", "hsinyi", "culture"):
            self.assertEqual(doc["sources"][src], first["sources"][src], f"{src} status is carried over")
            before = [e for e in first["events"] if e["source"] == src]
            after = [e for e in doc["events"] if e["source"] == src]
            self.assertTrue(before)
            self.assertEqual(after, before, f"{src} records are carried over unchanged, not marked stale")
        self.assertTrue(doc["sources"]["ntpc"]["ok"])
        by_id = {v["id"]: v for v in self.load("venues.json")["venues"]}
        self.assertEqual(by_id["tp-1020"]["calendars"][0]["month"], "2026-12",
                         "Taipei calendars survive a partial run")

    def test_partial_runs_of_events_and_exhibitions(self):
        self.assertEqual(run_build(self.out), 0)
        first_events, first_expo = self.load("events.json"), self.load("exhibitions.json")

        self.assertEqual(run_build(self.out, "--sources", "events"), 0)
        self.assertEqual(self.load("exhibitions.json")["exhibitions"], first_expo["exhibitions"],
                         "an events-only run carries every exhibition over")
        self.assertEqual(self.load("exhibitions.json")["sources"], first_expo["sources"])

        first_spaces = self.load("spaces.json")["events"]
        self.assertEqual(run_build(self.out, "--sources", "ex-tfam,ex-juming"), 0)
        self.assertEqual(self.load("events.json")["events"], first_events["events"])
        self.assertEqual(self.load("spaces.json")["events"], first_spaces, "entry slots are carried over too")
        self.assertEqual(self.load("exhibitions.json")["exhibitions"], first_expo["exhibitions"])

    def test_carries_over_slots_from_an_old_events_file(self):
        """改版前的 events.json 含入館時段、沒有 spaces.json：沿用時要搬進 spaces.json，不能遺失。"""
        self.assertEqual(run_build(self.out), 0)
        events, spaces = self.load("events.json"), self.load("spaces.json")
        old = dict(events, events=events["events"] + spaces["events"])
        (self.out / "events.json").write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
        (self.out / "spaces.json").unlink()

        self.assertEqual(run_build(self.out, "--sources", "taipei"), 0)
        self.assertEqual(self.load("spaces.json")["events"], spaces["events"])
        self.assertEqual(self.load("events.json")["events"], events["events"])

    def test_pick_sources(self):
        events, expo = ["taipei", "ntpc"], ["ex-culture", "ex-tfam"]
        self.assertEqual(build.pick_sources("", events, expo), {"taipei", "ntpc", "ex-culture", "ex-tfam"})
        self.assertEqual(build.pick_sources("exhibitions", events, expo), {"ex-culture", "ex-tfam"})
        self.assertEqual(build.pick_sources("events, ex-tfam", events, expo), {"taipei", "ntpc", "ex-tfam"})

    def test_incomplete_culture_data_is_withheld(self):
        """文化部資料不完整：重抓後仍不完整就不列出文化部的活動（不沿用舊資料），網站改顯示提示；恢復後照常更新。"""
        cfg = json.loads(json.dumps(CONFIG))
        cfg["culture"]["guard"]["retryDelaySeconds"] = 0
        path = self.out / "sites-test.json"
        path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")

        self.assertEqual(run_build(self.out, config=path), 0)
        first = self.load("events.json")
        self.assertEqual(first["sources"]["culture"]["items"], 4, "the item count is kept as the baseline")
        self.assertTrue([e for e in first["events"] if e["source"] == "culture"])

        truncated = json.dumps(json.loads(fixture("culture.json"))[:1])
        self.assertEqual(run_build(self.out, config=path, replace={"category=4": truncated}), 0)
        doc = self.load("events.json")
        status = doc["sources"]["culture"]
        self.assertEqual((status["ok"], status["count"], status.get("withheld"), status["items"]), (False, 0, True, 4))
        self.assertTrue(status["notice"].startswith("文化部資料暫時無法更新"))
        self.assertIn("重抓 3 次仍只有 1 檔", status["error"])
        self.assertEqual(status["updatedAt"], first["sources"]["culture"]["updatedAt"], "last success time is kept")
        self.assertFalse([e for e in doc["events"] if e["source"] == "culture"], "neither old nor incomplete data")
        self.assertTrue(doc["sources"]["taipei"]["ok"], "other sources are unaffected")

        self.assertEqual(run_build(self.out, "--sources", "ntpc", config=path), 0)
        self.assertEqual(self.load("events.json")["sources"]["culture"], status, "a partial run keeps the notice")

        self.assertEqual(run_build(self.out, config=path), 0)
        doc = self.load("events.json")
        self.assertEqual((doc["sources"]["culture"]["ok"], doc["sources"]["culture"]["items"]), (True, 4))
        self.assertNotIn("withheld", doc["sources"]["culture"])
        self.assertEqual([e for e in doc["events"] if e["source"] == "culture"],
                         [e for e in first["events"] if e["source"] == "culture"], "complete data is listed again")

    def test_strict_and_total_failure_exit_codes(self):
        self.assertEqual(run_build(self.out, "--strict", fail=("store.kimy.com.tw",)), 1)
        everything = ("welfare.gov.taipei", "lovebaby.sw.ntpc.gov.tw", "store.kimy.com.tw", "cloud.culture.tw",
                      "www.tfam.museum", "ntcart.museum", "juming.org.tw", "huashan1914.com",
                      "songshanculturalpark.org", "cksmh.gov.tw", "ntsec.gov.tw", "library.ntpc.gov.tw",
                      "data.taipei", "newdatacenter.taichung.gov.tw", "tmofa.tycg.gov.tw", "ntmofa.gov.tw",
                      "tcam.museum", "nmns.edu.tw", "tnam.museum", "nmth.gov.tw", "www.ncfm.gov.tw",
                      "toybank.ntpc.gov.tw", "www.culture.ntpc.gov.tw", "data.ntpc.gov.tw")
        self.assertEqual(run_build(self.out, fail=everything), 2)
        self.assertEqual(run_build(self.out, "--sources", "ex-tfam", fail=("www.tfam.museum",)), 2,
                         "every selected source failed")
        self.assertEqual(run_build(self.out, fail=("www.tfam.museum",)), 0, "one museum failing is not fatal")

    def test_dry_run_writes_nothing(self):
        self.assertEqual(run_build(self.out, "--dry-run"), 0)
        for name in ("events.json", "spaces.json", "venues.json", "exhibitions.json"):
            self.assertFalse((self.out / name).exists(), name)


if __name__ == "__main__":
    unittest.main()
