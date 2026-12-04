"""Library sources: text parsing helpers and both scrapers run against fixtures."""
from __future__ import annotations

import json
import unittest
from datetime import date, datetime
from pathlib import Path

from scraper import library as lib
from scraper.common import TW
from tests.fakes import FakeFetcher

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "config" / "sites.json").read_text(encoding="utf-8"))
LOCATIONS = CFG["locations"]
TODAY, HORIZON = date(2026, 12, 3), date(2027, 2, 1)
NOW = datetime(2026, 12, 3, 12, 40, tzinfo=TW)


def d(day: int, month: int = 12, year: int = 2026) -> date:
    return date(year, month, day)


class ClassifyTests(unittest.TestCase):
    def test_kid_parent_and_excluded(self):
        self.assertEqual(lib.classify("【總館】115年寶寶愛看書．嬰幼兒故事活動"), "kid")
        self.assertEqual(lib.classify("【土城親子分館】大小館員出任務：親子共讀解答趣"), "kid")
        self.assertEqual(lib.classify("【總館】12/6(日)14:00-16:00 【教養的底氣】新書分享會"), "parent")
        self.assertEqual(lib.classify("親職教育講座 準備好的大人"), "parent")
        self.assertIsNone(lib.classify("【總館】《翻閱在地的故事》原住民族系列活動 阿美族小米串手作體驗"))
        self.assertIsNone(lib.classify("銀髮族健康玩！繪本共讀"), "senior programmes are not for kids")
        self.assertIsNone(lib.classify("稻香英語讀書會-成人班"))
        self.assertEqual(lib.classify("【兒童館】說明會"), None, "the leading 【branch】 is ignored")

    def test_age_range(self):
        self.assertEqual(lib.age_range("0-3歲親子"), (0, 47))
        self.assertEqual(lib.age_range("115.12.12(六)/11:15-11:45(4-5歲)"), (48, 71))
        self.assertEqual(lib.age_range("6-18個月寶寶"), (6, 18))
        self.assertEqual(lib.age_range("3歲以下幼兒"), (0, 47))
        self.assertEqual(lib.age_range("國小四年級以上"), (None, None))
        self.assertEqual(lib.age_range("2026-12-05 10:00-12:00"), (None, None))


class TextTests(unittest.TestCase):
    def test_find_times(self):
        self.assertEqual(lib.find_times("時間：每週三下午14：30至15：30"), [("14:30", "15:30")])
        self.assertEqual(lib.find_times("下午2:00-4:00"), [("14:00", "16:00")])
        self.assertEqual(lib.find_times("*故事時段：14:00起~"), [("14:00", None)])
        self.assertEqual(lib.find_times("每週五18:50-~20:50"), [("18:50", "20:50")])
        self.assertEqual(lib.find_times("故事列車 14:00－15:00"), [("14:00", "15:00")])
        self.assertEqual(lib.find_times("第1場10:00-10:30 第2場11:00-11:30"), [("10:00", "10:30"), ("11:00", "11:30")])
        self.assertEqual(lib.find_times("電話：02-2953-7868#1301"), [])

    def test_find_dates(self):
        ref = d(15)
        self.assertEqual(lib.find_dates("12/05（六）It's Christmas", None, ref), [d(5)])
        self.assertEqual(lib.find_dates("12/06（六）", None, ref), [], "weekday does not match: dropped")
        self.assertEqual(lib.find_dates("時間 : 115年12月13日(星期日) 11:00", None, ref), [d(13)])
        self.assertEqual(lib.find_dates("115.12.12(六)/10:30-11:00", None, ref), [d(12)])
        self.assertEqual(lib.find_dates("1/9(六)", None, ref), [d(9, 1, 2027)], "year closest to the reference")
        self.assertEqual(lib.find_dates("1/9", 2026, ref), [d(9, 1, 2026)], "explicit year from the title wins")
        self.assertEqual(lib.find_dates("發布 2026/12/05、goo.gl/maps/x", None, ref), [])
        self.assertEqual(lib.find_dates("12/5-12/30", None, ref), [d(5), d(30)])

    def test_title_period_and_relevance(self):
        self.assertEqual(lib.title_period("【總館】115年12月彩虹故事屋"), (2026, {12}))
        self.assertEqual(lib.title_period("【八里分館】115年10-12月說故事"), (2026, {10, 11, 12}))
        self.assertEqual(lib.title_period("【新莊西盛分館】2026年10月-12月小大讀書會"), (2026, {10, 11, 12}))
        self.assertEqual(lib.title_period("【板橋萬板】115年度寶寶愛看書嬰幼兒故事活動1-12月"), (2026, None))
        self.assertEqual(lib.title_period("【永和保生分館】115年彩虹故事屋"), (2026, None))
        self.assertEqual(lib.title_period("【樹林分館】彩虹故事屋活動"), (None, None))
        rel = lib.relevant_post
        self.assertTrue(rel("115年12月彩虹故事屋", None, TODAY, HORIZON))
        self.assertTrue(rel("116年1月彩虹故事屋", None, TODAY, HORIZON))
        self.assertFalse(rel("115年10月彩虹故事屋", None, TODAY, HORIZON))
        self.assertTrue(rel("彩虹故事屋活動", d(20, 11), TODAY, HORIZON), "no year: recent posts only")
        self.assertFalse(rel("阿美族豐年祭到了", d(26, 4, 2023), TODAY, HORIZON))

    def test_clean_title(self):
        self.assertEqual(lib.clean_title("【總館】115年12月彩虹故事屋"), "彩虹故事屋")
        self.assertEqual(lib.clean_title("【新莊福營分館】115年12月彩虹故事屋 (12/5暫停一次)"), "彩虹故事屋")
        self.assertEqual(lib.clean_title("【土城分館/土城柑林埤/土城清水】115年12月份「彩虹故事屋」"), "彩虹故事屋")
        self.assertEqual(lib.clean_title("【總館】12/6(日)14:00-16:00 【教養的底氣】新書分享會"), "「教養的底氣」新書分享會")
        self.assertEqual(lib.clean_title("【板橋四維分館】115年12月彩虹故事屋 -「閱讀飛行魔毯」（每週三）"),
                         "彩虹故事屋 -「閱讀飛行魔毯」")
        self.assertEqual(lib.clean_title("【總館】115年寶寶愛看書．嬰幼兒故事活動"), "寶寶愛看書．嬰幼兒故事活動")

    def test_branch_matching_prefers_longest_name(self):
        branches = [{"name": n, "core": lib.branch_core(n, "ntpc")} for n in
                    ("土城分館", "土城柑林埤圖書閱覽室", "土城清水圖書閱覽室", "新北市圖(總館)", "永和分館")]
        found = lib.branches_in("土城分館/土城柑林埤/土城清水", branches)
        self.assertEqual([b["name"] for b in found], ["土城分館", "土城柑林埤圖書閱覽室", "土城清水圖書閱覽室"])
        self.assertEqual(lib.one_branch("新北市立圖書館土城柑林埤圖書閱覽室", branches)["name"], "土城柑林埤圖書閱覽室")
        self.assertEqual(lib.one_branch("總館3樓兒童天地", branches)["name"], "新北市圖(總館)")
        self.assertIsNone(lib.one_branch("全市", branches))
        tp = {"name": "王貫英紀念館", "core": lib.branch_core("王貫英紀念館", "tpml")}
        self.assertEqual(lib.one_branch("王貫英先生紀念圖書館", [tp]), tp)


class PostParserTests(unittest.TestCase):
    def setUp(self):
        self.branches = [{"name": n, "core": lib.branch_core(n, "ntpc")}
                         for n in ("板橋江子翠分館", "土城分館", "土城清水圖書閱覽室")]
        self.jzc, self.tc, self.qs = self.branches

    def parse(self, title, lines, default=None):
        return [(s["branch"]["name"], s["date"], s["start"], s["end"], s["title"])
                for s in lib.parse_post(title, lines, self.branches, default, d(16, 11), TODAY)]

    def test_header_times_switch_between_groups(self):
        lines = ["*故事時段：11:00-11:30", "12/12(六)好大的紅蘋果 (寶寶故事) / 故事志工",
                 "*故事時段：14:00起~", "12/5(六)空空的聖誕襪 / 故事志工", "12/5(六)100個耶誕老公公 / 故事志工",
                 "12/6(日)Where is my broom / 故事志工", "備註：自由入場，不須事先報名。"]
        got = self.parse("【板橋江子翠分館】115年12月彩虹故事屋", lines, self.jzc)
        self.assertEqual(got, [("板橋江子翠分館", d(5), "14:00", None, "彩虹故事屋"),
                               ("板橋江子翠分館", d(6), "14:00", None, "彩虹故事屋"),
                               ("板橋江子翠分館", d(12), "11:00", "11:30", "彩虹故事屋")])

    def test_bare_date_followed_by_its_own_time(self):
        lines = ["活動日期：12/5（六）", "活動時間：10:30-11:00", "活動日期：12/19（六）", "活動時間：14:00-15:00"]
        got = self.parse("【土城分館】115年12月故事屋", lines, self.tc)
        self.assertEqual([(g[1], g[2], g[3]) for g in got], [(d(5), "10:30", "11:00"), (d(19), "14:00", "15:00")])

    def test_sections_and_cancellations(self):
        lines = ["【新北市立圖書館土城分館】115年12月份「彩虹故事屋」", "活動時間：10:30", "活動日期：12/5（六）",
                 "【新北市立圖書館土城清水圖書閱覽室】親子手作", "活動日期：12/19（六）", "活動時間：14:00",
                 "12/26（六）暫停一次"]
        got = self.parse("【土城分館/土城清水】115年12月份「彩虹故事屋」", lines)
        self.assertEqual(got, [("土城分館", d(5), "10:30", None, "彩虹故事屋"),
                               ("土城清水圖書閱覽室", d(19), "14:00", None, "親子手作")])

    def test_registration_dates_are_not_sessions(self):
        lines = ["月份 | 活動日期 | 活動時間場地 | 開放報名日期",
                 "11月 | 11月14日(六) | 上午11:00-11:30 2樓故事區 | 10/17起接受電話、臨櫃或現場報名",
                 "12月 | 12月12日(六) | 11/14起接受電話、臨櫃或現場報名",
                 "1月 | 暫停一次 |"]
        got = self.parse("【板橋江子翠分館】115年度寶寶愛看書嬰幼兒故事活動1-12月", lines, self.jzc)
        self.assertEqual([(g[1], g[2], g[3]) for g in got], [(d(14, 11), "11:00", "11:30"), (d(12), "11:00", "11:30")])

    def test_no_time_means_no_session(self):
        self.assertEqual(self.parse("【土城分館】115年12月故事屋", ["12/5（六）", "12/12（六）"], self.tc), [])

    def test_status_and_place(self):
        self.assertEqual(lib.post_status("◎ 活動不用報名，歡迎自由參加。"), ("info", "自由參加"))
        self.assertEqual(lib.post_status("注意事項:現場報名/限20人"), ("onsite", "現場報名"))
        self.assertEqual(lib.post_status("報名方式：臨櫃或電話報名"), ("phone", "電話或臨櫃報名"))
        self.assertEqual(lib.post_status("請上網報名"), ("info", "需報名（詳見公告）"))
        self.assertEqual(lib.post_status("如有異動，請依現場公告為準"), ("info", "詳見公告"))
        place = lib._place_text("新北市立圖書館新莊中港分館／6樓兒童區（新北市新莊區中港路350號）", None)
        self.assertEqual(place, "6樓兒童區")


class TaipeiScheduleTests(unittest.TestCase):
    def days(self, text):
        return [(x[0].day, x[1], x[2]) for x in lib.expand_when(text, 2026, 12)]

    def test_weekly_and_nth_weekday(self):
        self.assertEqual([x[0] for x in self.days("每週六14:30-16:00")], [5, 12, 19, 26])
        self.assertEqual(self.days("單週週五10:30-11:00"), [(4, "10:30", "11:00"), (18, "10:30", "11:00")])
        self.assertEqual([x[0] for x in self.days("雙週週日10:30-12:00")], [13, 27])
        self.assertEqual([x[0] for x in self.days("第1、3週週六10:00-11:30")], [5, 19])
        self.assertEqual([x[0] for x in self.days("每月第1及第3個週二17:30-18:30")], [1, 15])
        self.assertEqual([x[0] for x in self.days("每月最後1個星期日14:30-16:00")], [27])
        self.assertEqual([x[0] for x in self.days("第2、4週週六早上10:30-12:00")], [12, 26])
        self.assertEqual([x[0] for x in self.days("每周六、日09:00-10:00")], [5, 6, 12, 13, 19, 20, 26, 27])

    def test_exceptions(self):
        self.assertEqual([x[0] for x in self.days("除每月第1個週六外每週六14:30-16:00")], [12, 19, 26])
        self.assertEqual([x[0] for x in self.days("除最後一週外每週六14:30-16:00")], [5, 12, 19])
        self.assertEqual([x[0] for x in self.days("每週五19:30-20:45（12/25停課1次）")], [4, 11, 18])

    def test_several_slots(self):
        self.assertEqual(self.days("第2、4個週六\n第1場10:00-10:30\n第2場11:00-11:30"),
                         [(12, "10:00", "10:30"), (12, "11:00", "11:30"), (26, "10:00", "10:30"), (26, "11:00", "11:30")])

    def test_listed_dates_with_film_titles(self):
        got = lib.expand_when("每週日10:00起\n12/06 動畫片甲（普）\n12/13 動畫片乙（普）", 2026, 12)
        self.assertEqual([(x[0].day, x[1], x[2], x[3]) for x in got],
                         [(6, "10:00", None, "動畫片甲(普)"), (13, "10:00", None, "動畫片乙(普)")])
        self.assertEqual(self.days("12/05（六）10:30-11:10"), [(5, "10:30", "11:10")])
        self.assertEqual(self.days("即日起至12月31日\n借書滿10本"), [], "promotions are not sessions")
        self.assertEqual(self.days("另行公告"), [])

    def test_rowspan_grid(self):
        table = ('<table><tr><th>活動項目</th><th>時間</th><th>舉辦地點</th></tr>'
                 '<tr><td rowspan="2">林老師說故事</td><td>每週六</td><td>各分館</td></tr>'
                 '<tr><td>第1週週六</td><td>中崙分館</td></tr>'
                 '<tr><td>英語故事</td><td rowspan="2">第2週週日<br>14:30</td><td>城中分館</td></tr>'
                 '<tr><td>ABC故事</td><td>長安分館</td></tr></table>')
        self.assertEqual(lib._table_grid(table), [
            ["活動項目", "時間", "舉辦地點"], ["林老師說故事", "每週六", "各分館"], ["林老師說故事", "第1週週六", "中崙分館"],
            ["英語故事", "第2週週日\n14:30", "城中分館"], ["ABC故事", "第2週週日\n14:30", "長安分館"]])


class AtpassStatusTests(unittest.TestCase):
    def status(self, state="", remaining=None, **item):
        base = {"regStart": "2026-11-24T10:00", "regEnd": "2026-12-11T00:00", "capacity": 15, "registered": 6,
                "state": "我要報名"}
        base.update(item)
        return lib.atpass_status(base, {"state": state, "remaining": remaining} if state else None, NOW)

    def test_statuses(self):
        self.assertEqual(self.status(), ("open", "報名中", 9))
        self.assertEqual(self.status("正取剩 9 名 檢視名單 未額滿 報名", 9), ("open", "報名中", 9))
        self.assertEqual(self.status(regStart="2026-12-22T10:00"), ("upcoming", "12/22 10:00 開放報名", 9))
        self.assertEqual(self.status(regEnd="2026-12-03T00:00"), ("closed", "報名截止", 9))
        self.assertEqual(self.status("報名已截止 檢視名單 報名"), ("closed", "報名截止", 9))
        self.assertEqual(self.status(registered=15, state="已額滿"), ("full", "額滿", 0))
        self.assertEqual(self.status("正取剩 0 名 檢視名單 已額滿", 0), ("full", "額滿", 0))
        self.assertEqual(self.status("該場次已取消"), ("cancelled", "場次取消", 9))

    def test_list_parser(self):
        items, pages = lib.parse_atpass_list((ROOT / "tests/fixtures/lib_atpass_banciao_1.html").read_text("utf-8"))
        self.assertEqual((len(items), pages), (10, 6))
        first = items[0]
        self.assertEqual(first["activity"], "【總館】12/6(日)14:00-16:00 【教養的底氣】新書分享會")
        self.assertEqual((first["start"], first["capacity"], first["registered"]), ("2026-12-06T14:00", 50, 1))
        self.assertEqual((first["regStart"], first["regEnd"]), ("2026-11-23T00:00", "2026-12-05T17:00"))
        self.assertEqual(first["cntId"], "89e36ad97dcc4e3d9c1f43697ed370cd")
        full = items[1]
        self.assertEqual((full["state"], full["cntId"]), ("已額滿", None), "full sessions have no button")

    def test_detail_parser(self):
        detail = lib.parse_atpass_detail((ROOT / "tests/fixtures/lib_atpass_detail.html").read_text("utf-8"))
        self.assertEqual((detail["fee"], detail["qualify"]), ("免費", "不限"))
        self.assertTrue(detail["desc"].startswith("為鼓勵親子共讀"), detail["desc"])
        by_date = {(s["date"], s["start"]): s for s in detail["sessions"]}
        s = by_date[("2026-12-12", "11:15")]
        self.assertEqual((s["end"], s["place"], s["target"], s["remaining"]), ("11:45", "總館3樓兒童天地", "4-5歲親子", 9))
        self.assertIn("取消", by_date[("2026-03-09", "10:30")]["state"])


class ScraperTests(unittest.TestCase):
    def test_new_taipei(self):
        fx = FakeFetcher()
        venues, events = lib.scrape_ntpc(fx, CFG["libraries"]["ntpc"], LOCATIONS, TODAY, HORIZON, NOW, lambda m: None)
        names = {v["id"]: v["name"] for v in venues}
        self.assertEqual(sorted(names.values()), sorted([
            "新北市立圖書館總館", "新北市立圖書館土城分館", "新北市立圖書館土城清水圖書閱覽室",
            "新北市立圖書館土城柑林埤圖書閱覽室", "新北市立圖書館永和保生分館", "新北市立圖書館永和忠孝圖書閱覽室",
            "新北市立圖書館新莊中港分館"]), "only nearby branches that have activities")
        main = next(v for v in venues if v["name"] == "新北市立圖書館總館")
        self.assertEqual((main["type"], main["city"], main["address"]), ("library", "新北市", "新北市板橋區貴興路139號"))
        self.assertEqual([n["loc"] for n in main["near"]], ["banqiao"])

        ids = [e["id"] for e in events]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(TODAY.isoformat() <= e["date"] <= HORIZON.isoformat() for e in events))
        by = {(names[e["venueId"]], e["date"], e["start"]): e for e in events}

        baby = by[("新北市立圖書館總館", "2026-12-12", "11:15")]
        self.assertEqual((baby["title"], baby["status"], baby["remaining"], baby["capacity"]),
                         ("寶寶愛看書．嬰幼兒故事活動", "open", 9, 15))
        self.assertEqual((baby["ageMin"], baby["ageMax"], baby["end"], baby["place"]), (48, 71, "11:45", "總館3樓兒童天地"))
        self.assertEqual(baby["url"], "https://atpass.ntpclib.gov.tw/activities/detail?svcId="
                                      "8e109e8bb57a4b44b21e31c34db87dba&cntId=b3e84d95c14d4653867c851ecd7bf6e4")
        self.assertEqual(by[("新北市立圖書館總館", "2026-12-12", "10:30")]["status"], "full")
        self.assertEqual(by[("新北市立圖書館總館", "2026-12-04", "10:30")]["status"], "closed")
        jan = by[("新北市立圖書館總館", "2027-01-09", "10:30")]
        self.assertEqual((jan["status"], jan["regStart"], jan["statusText"]),
                         ("upcoming", "2026-12-22T10:00", "12/22 10:00 開放報名"))
        talk = by[("新北市立圖書館總館", "2026-12-06", "14:00")]
        self.assertEqual((talk["adultOnly"], talk["category"], talk["title"]), (True, "親職講座", "「教養的底氣」新書分享會"))
        bookstart = by[("新北市立圖書館總館", "2026-12-19", "10:30")]
        self.assertTrue(bookstart["title"].endswith("：豆豆吃水果"), bookstart["title"])
        self.assertNotIn(("新北市立圖書館總館", "2026-12-05", "10:00"), by, "原住民族系列 (一般民眾) is not a kid event")

        story = by[("新北市立圖書館總館", "2026-12-12", "14:00")]
        self.assertEqual((story["title"], story["category"], story["end"], story["status"], story["place"]),
                         ("彩虹故事屋", "說故事", "15:00", "info", "3樓兒童室故事舞臺(快樂天地)"))
        self.assertIsNone(story.get("desc"), "transport directions are not a description")
        self.assertTrue(story["url"].endswith("cntId=a4290503f1c94ea783503645a805d0e3"))
        english = by[("新北市立圖書館總館", "2026-12-06", "14:00")]
        self.assertEqual(english["source"], "lib-ntpc")
        threed = sorted(k[1] for k in by if k[0] == "新北市立圖書館總館" and k[2] == "13:00")
        self.assertEqual(threed, ["2026-12-05", "2026-12-06", "2026-12-20"], "12/19 is cancelled (暫停一次)")
        self.assertEqual(by[("新北市立圖書館總館", "2026-12-05", "13:00")]["status"], "onsite")
        self.assertEqual(by[("新北市立圖書館新莊中港分館", "2026-12-12", "14:30")]["end"], "16:00", "adjacent slots merge")
        self.assertEqual(by[("新北市立圖書館新莊中港分館", "2026-12-12", "14:30")]["place"], "6樓兒童區")
        self.assertEqual(by[("新北市立圖書館土城柑林埤圖書閱覽室", "2026-12-12", "10:30")]["place"], "土城柑林埤閱覽室3樓兒童室")
        self.assertEqual(by[("新北市立圖書館永和保生分館", "2026-12-09", "15:00")]["statusText"], "自由參加")
        self.assertIn(("新北市立圖書館永和忠孝圖書閱覽室", "2026-12-19", "14:00"), by)

        calls = fx.calls
        self.assertFalse(any("cntId=78bf7f07" in c for c in calls), "far-away branch: no detail request")
        self.assertEqual(sum(c.endswith("8e109e8bb57a4b44b21e31c34db87dba") for c in calls), 5,
                         "Banciao stops after page 2 (registration starts beyond the horizon); 3 other districts")
        for skipped in ("a4d5214e", "a844b9ee", "e4d2648b", "0c7a0b0e", "f1f204c8"):
            self.assertFalse(any(f"cntId={skipped}" in c for c in calls), skipped)

    def test_taipei(self):
        fx = FakeFetcher()
        venues, events = lib.scrape_tpml(fx, CFG["libraries"]["tpml"], LOCATIONS, TODAY, HORIZON, NOW, lambda m: None)
        names = {v["id"]: v["name"] for v in venues}
        self.assertEqual(sorted(names.values()), sorted([
            "臺北市立圖書館總館", "臺北市立圖書館民生分館", "臺北市立圖書館中崙分館", "臺北市立圖書館道藩分館",
            "臺北市立圖書館王貫英紀念館", "臺北市立圖書館城中分館"]))
        main = next(v for v in venues if v["name"] == "臺北市立圖書館總館")
        self.assertEqual((main["phone"], main["closures"]), ("(02)2755-2823", [
            {"date": "2026-12-03", "text": "圖書整理清潔日"}, {"date": "2026-12-25", "text": "行憲紀念日休館"}]))
        by = {(names[e["venueId"]][7:], e["date"], e["start"]): e for e in events}
        self.assertEqual(sorted(k[1] for k in by if k[0] == "總館" and k[2] == "14:30"),
                         ["2026-12-05", "2026-12-12", "2026-12-19", "2026-12-26"])
        self.assertEqual(sorted(k[1] for k in by if k[0] == "中崙分館" and k[2] == "14:30"),
                         ["2026-12-05", "2026-12-19"], "rowspan: 林老師說故事 at a named branch")
        self.assertEqual(sorted(k[1] for k in by if k[0] == "城中分館" and k[2] == "14:30" and
                                by[k]["title"] == "林老師說故事"), ["2026-12-05", "2026-12-12", "2026-12-19"])
        self.assertEqual(sorted(k[1] for k in by if k[0] == "道藩分館"), ["2026-12-04", "2026-12-11"],
                         "12/18 停課 and 12/25 closure are dropped")
        self.assertEqual(by[("道藩分館", "2026-12-04", "19:30")]["statusText"], "需事先報名")
        self.assertEqual(by[("總館", "2026-12-12", "11:00")]["place"], "總館B2階梯教室")
        self.assertEqual(by[("總館", "2026-12-13", "10:00")]["desc"], "播映：動畫片乙(普)")
        self.assertEqual(by[("王貫英紀念館", "2026-12-27", "10:30")]["title"], "啄木鳥英語說故事")
        self.assertIsNone(by[("王貫英紀念館", "2026-12-27", "10:30")].get("place"), "place is just the branch")
        kid_talk = by[("民生分館", "2026-12-12", "10:00")]
        self.assertEqual((kid_talk["category"], kid_talk["title"]),
                         ("親子講座", "多元閱讀講座：紙上聖誕派對：聽故事、做手工書的溫馨時光"))
        parent_talk = by[("民生分館", "2026-12-18", "10:00")]
        self.assertEqual((parent_talk["category"], parent_talk["adultOnly"]), ("親職講座", True))
        titles = {e["title"] for e in events}
        self.assertFalse({"市圖電影院", "成人書法班", "英文讀書會", "親子共讀集點樂"} & titles)
        self.assertFalse(any(t.startswith("市民生活講座") for t in titles))
        self.assertEqual(len(fx.calls), 2)


if __name__ == "__main__":
    unittest.main()
