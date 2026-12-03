"""雙北展覽／雙北藝術館：解析、親子判斷、去除重複（tests/fixtures/expo_* 為官網資料的精簡樣本）。"""
from __future__ import annotations

import json
import unittest
from datetime import date
from pathlib import Path

from scraper import exhibitions as X
from tests.fakes import FakeFetcher, fixture

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "config" / "sites.json").read_text(encoding="utf-8"))["exhibitions"]
VENUES = {v["id"]: v for v in CFG["venues"]}
TODAY = date(2026, 12, 3)
HORIZON = date(2027, 6, 1)


def _log(_msg: str) -> None:
    pass


def by_title(items: list[dict]) -> dict[str, dict]:
    return {e["title"]: e for e in items}


class PeriodTests(unittest.TestCase):
    def test_full_ranges(self):
        self.assertEqual(X.parse_period("展期：2026年11月7日至2027年11月14日"), ("2026-11-07", "2027-11-14"))
        self.assertEqual(X.parse_period("日期：2025-11-24 ~ 2030-12-31"), ("2025-11-24", "2030-12-31"))
        self.assertEqual(X.parse_period("2026.11.26(四) — 2027.01.31(日)"), ("2026-11-26", "2027-01-31"))
        self.assertEqual(X.parse_period("2026/5/9-2026/12/20"), ("2026-05-09", "2026-12-20"))

    def test_roc_years(self):
        self.assertEqual(X.parse_period("展覽日期115/10/29-115/12/27"), ("2026-10-29", "2026-12-27"))
        self.assertEqual(X.parse_period("即日起至116年4月30日"), (None, "2027-04-30"))

    def test_partial_ranges(self):
        self.assertEqual(X.parse_period("2026年11月7日至12月14日"), ("2026-11-07", "2026-12-14"))
        self.assertEqual(X.parse_period("2026年12月20日至1月5日"), ("2026-12-20", "2027-01-05"),
                         "an end month before the start month is in the next year")
        self.assertEqual(X.parse_period("2026年12月5日（六）起"), ("2026-12-05", None))
        self.assertEqual(X.parse_period("2026/12/04"), ("2026-12-04", "2026-12-04"))

    def test_no_dates(self):
        self.assertEqual(X.parse_period("常設展"), (None, None))
        self.assertEqual(X.parse_period(None), (None, None))
        self.assertEqual(X.parse_period("1999/01/01"), (None, None), "implausible years are ignored")

    def test_other_formats(self):
        self.assertEqual(X.slash_date("2026/12/04"), "2026-12-04")
        self.assertIsNone(X.slash_date(""))
        self.assertEqual(X.utc_iso_date("2026-12-04T16:00:00Z"), "2026-12-05", "UTC midnight-of-Taiwan")
        self.assertIsNone(X.utc_iso_date("not a date"))
        self.assertEqual(X.ms_date("/Date(1795795200000)/"), "2026-11-28")
        self.assertIsNone(X.ms_date(None))

    def test_window(self):
        items = [{"id": "a", "end": "2026-12-02"}, {"id": "b", "end": "2026-12-03"},
                 {"id": "c", "start": "2027-06-02"}, {"id": "d"}, {"id": "e", "start": "2027-06-01"}]
        self.assertEqual([e["id"] for e in X.in_window(items, TODAY, HORIZON)], ["b", "d", "e"])


class CityTests(unittest.TestCase):
    def test_explicit_city(self):
        self.assertEqual(X.city_of("臺北市中正區重慶南路2段45號"), "臺北市")
        self.assertEqual(X.city_of("100台北市中正區"), "臺北市")
        self.assertEqual(X.city_of("新北市板橋區文化路一段266號"), "新北市")
        self.assertEqual(X.city_of("北市民生東路二段24號"), "臺北市")

    def test_district_only(self):
        self.assertEqual(X.city_of("中正區八德路一段一號"), "臺北市")
        self.assertEqual(X.city_of("10048中正區中山南路21號"), "臺北市")
        self.assertEqual(X.city_of("板橋區縣民大道二段7號"), "新北市")
        self.assertEqual(X.city_of("中正區桃園街10號"), "臺北市", "a street named after another city")

    def test_other_places(self):
        self.assertIsNone(X.city_of("埔里鎮中台路8號"))
        self.assertIsNone(X.city_of("桃園市中壢區中大路300號"))
        self.assertIsNone(X.city_of("中山區湖南路1號", "新竹縣文化局"), "the venue name names another county")
        self.assertIsNone(X.city_of(""))

    def test_keelung_districts(self):
        self.assertIsNone(X.city_of("中正區信一路1號", lng="121.7431"), "Keelung also has 中正區")
        self.assertEqual(X.city_of("中正區八德路一段1號", lng="121.5292"), "臺北市")
        self.assertEqual(X.city_of("中正區八德路一段1號", lng=""), "臺北市")


class KidTests(unittest.TestCase):
    def test_title_words(self):
        self.assertEqual(X.kid_reason({}, "孩子的藝想世界", None, None), (True, "展名提到「孩子」"))
        self.assertEqual(X.kid_reason({}, "小小建築師", None, None), (True, "展名提到「小小」"))
        self.assertEqual(X.kid_reason({}, "小小的宇宙", None, None), (False, None))

    def test_adult_titles_win(self):
        self.assertEqual(X.kid_reason({}, "大人的童話 Abraxas", None, "適合親子同遊"), (False, None))

    def test_themes(self):
        self.assertEqual(X.kid_reason({}, "TOMICA & PLARAIL交通慶典", None, None), (True, "兒童向主題「TOMICA」"))
        self.assertEqual(X.kid_reason({}, "恐龍大進擊", None, None), (True, "兒童向主題「恐龍」"))

    def test_kid_area_and_all_kid_venues(self):
        venue = {"kidAreas": ["兒童藝術教育中心"]}
        self.assertEqual(X.kid_reason(venue, "I Spy Love，發現愛", "兒童藝術教育中心", None),
                         (True, "兒童展區：兒童藝術教育中心"))
        self.assertEqual(X.kid_reason(venue, "坂本龍一", "一樓1A~1B", None), (False, None))
        self.assertEqual(X.kid_reason({"allKid": True, "kidNote": "科教館特展"}, "無中生有料理站", None, None),
                         (True, "科教館特展"))

    def test_description_words_skip_ticket_sentences(self):
        self.assertEqual(X.kid_reason({}, "城市記憶", None, "適合親子同遊，也有兒童導覽。"),
                         (True, "介紹提到「親子」「兒童」"))
        self.assertEqual(X.kid_reason({}, "城市記憶", None, "全票300元，兒童票200元。本展探討城市記憶。"),
                         (False, None))
        self.assertEqual(X.kid_words("身高未滿110公分的兒童免費入場"), [])


class RecordTests(unittest.TestCase):
    def test_fee_text(self):
        self.assertEqual(X.fee_text("免費參觀"), "免費")
        self.assertEqual(X.fee_text("0"), "免費")
        self.assertEqual(X.fee_text("200"), "NT$200")
        self.assertEqual(X.fee_text("1680、1080、880"), "NT$1680、1080、880")
        self.assertEqual(X.fee_text("優待票+40;全票+80"), "優待票 40、全票 80")
        self.assertEqual(X.fee_text("10/6－10/31｜早鳥單人票啟售\n11/1－12/23｜預售票啟售"), "需購票（票價詳見官網）")
        self.assertIsNone(X.fee_text(" "))

    def test_clean_desc_drops_repeated_fields(self):
        text = "日期：2026.11.26 — 2027.01.31\n地點：松山文創園區 S101\n十二生肖，承載千年東方文化。"
        self.assertEqual(X.clean_desc(text), "十二生肖，承載千年東方文化。")
        self.assertEqual(len(X.clean_desc("展" * 1000)), X.DESC_LIMIT)

    def test_make_strips_venue_name_from_place(self):
        e = X.make(VENUES["songshan"], "ex-songshan", "x1", " 十二生肖展 ", place="松山文創園區 藝思空間",
                   url="javascript:alert(1)")
        self.assertEqual(e["id"], "ex-songshan-x1")
        self.assertEqual(e["title"], "十二生肖展")
        self.assertEqual(e["place"], "藝思空間")
        self.assertEqual((e["tab"], e["city"], e["venueId"]), ("expo", "臺北市", "songshan"))
        self.assertIsNone(e["url"], "only http(s) links are kept")

    def test_same_title(self):
        self.assertTrue(X.same_title("國立中正紀念堂管理處「她的民主路」常設展", "她的民主路"))
        self.assertTrue(X.same_title("坂本龍一︱觀音．聽時", "坂本龍一：觀音・聽時（特展）"))
        self.assertFalse(X.same_title("幾米25週年活動", "家扶基金會家庭寄養安置服務45週年特展"))
        self.assertFalse(X.same_title("大廳", "大廳計畫"), "very short titles must match exactly")


class FinalizeTests(unittest.TestCase):
    def rec(self, source, title, venue_id=None, venue="X館", start="2026-12-01", end="2026-12-31", **kw):
        return dict({"id": f"{source}-{title}-{start}", "source": source, "venueId": venue_id, "venue": venue,
                     "title": title, "start": start, "end": end, "tab": "expo"}, **kw)

    def test_culture_copy_of_an_official_record_is_dropped(self):
        own = self.rec("ex-cksmh", "她的民主路", "cksmh", "國立中正紀念堂")
        copy = self.rec(X.CULTURE, "國立中正紀念堂管理處「她的民主路」常設展", "cksmh", "國立中正紀念堂")
        other = self.rec(X.CULTURE, "胡克敏水墨展", None, "某藝廊")
        out = X.finalize([copy, own, other], TODAY, HORIZON)
        self.assertEqual(sorted(e["id"] for e in out), sorted([own["id"], other["id"]]))

    def test_split_records_are_merged(self):
        a = self.rec(X.CULTURE, "從前從前－繪說童話郵票特展", start="2026-07-11", end="2026-12-31")
        b = self.rec(X.CULTURE, "從前從前－繪說童話郵票特展", start="2027-01-01", end="2027-01-03")
        out = X.finalize([a, b], TODAY, HORIZON)
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0]["start"], out[0]["end"]), ("2026-07-11", "2027-01-03"))
        self.assertEqual(a["end"], "2026-12-31", "inputs are not modified")
        open_ended = self.rec(X.CULTURE, "從前從前－繪說童話郵票特展", start="2026-12-05", end=None)
        merged = X.finalize([a, open_ended], TODAY, HORIZON)[0]
        self.assertEqual((merged["start"], merged["end"]), ("2026-07-11", None))

    def test_window_dedupe_and_order(self):
        items = [self.rec("ex-a", "已結束", end="2026-12-02"), self.rec("ex-a", "太晚", start="2027-07-01", end=None),
                 self.rec("ex-a", "B展", start="2026-12-10"), self.rec("ex-a", "A展", start="2026-12-10"),
                 self.rec("ex-a", "長期展", start=None, end=None)]
        items.append(dict(items[2]))
        out = X.finalize(items, TODAY, HORIZON)
        self.assertEqual([e["title"] for e in out], ["長期展", "A展", "B展"])


class NuxtTests(unittest.TestCase):
    def page(self, table) -> str:
        return ('<script type="application/json" id="__NUXT_DATA__" data-ssr="true">'
                + json.dumps(table, ensure_ascii=False) + "</script>")

    def test_devalue_references(self):
        table = [{"data": 1, "gone": -1}, ["ShallowReactive", 2], {"list": 3, "when": 4, "tags": 5, "map": 6},
                 [7, 8], ["Date", "2026-12-03T00:00:00.000Z"], ["Set", 7], ["null", "k", 8], "甲", "乙"]
        self.assertEqual(X.nuxt_data(self.page(table)), {
            "data": {"list": ["甲", "乙"], "when": "2026-12-03T00:00:00.000Z", "tags": ["甲"], "map": {"k": "乙"}},
            "gone": None,
        })

    def test_shared_and_cyclic_references(self):
        table = [{"a": 1, "b": 1}, {"self": 0, "v": 2}, "x"]
        root = X.nuxt_data(self.page(table))
        self.assertIs(root["a"], root["b"])
        self.assertIs(root["a"]["self"], root)

    def test_missing_payload(self):
        with self.assertRaises(ValueError):
            X.nuxt_data("<html></html>")


class CultureTests(unittest.TestCase):
    def setUp(self):
        self.items = X.parse_culture(json.loads(fixture("expo_culture.json")), CFG, "6")
        self.t = by_title(self.items)

    def test_only_taipei_and_new_taipei_offline_exhibitions(self):
        self.assertEqual(len(self.items), 10)
        self.assertNotIn("《定格微光》線上攝影展", self.t, "online-only exhibitions are skipped")
        self.assertFalse([e for e in self.items if "一座博物館的誕生" in e["title"]], "南投 is not 雙北")
        self.assertTrue(all(e["city"] in ("臺北市", "新北市") for e in self.items))
        self.assertTrue(all(e["source"] == X.CULTURE for e in self.items))

    def test_venue_mapping(self):
        e = self.t["傳承─梓作坊師生斲琴展"]
        self.assertEqual((e["venue"], e["place"], e["tab"]), ("國立臺灣藝術教育館", "第3展覽廳", "art"))
        e = next(e for e in self.items if "她的民主路" in e["title"])
        self.assertEqual((e["venueId"], e["venue"], e["place"]), ("cksmh", "國立中正紀念堂", "三樓多媒體人權展區"))
        e = next(e for e in self.items if e["title"].startswith("幾米25週年"))
        self.assertEqual((e["venueId"], e["tab"]), ("huashan", "expo"))
        self.assertEqual(self.t["【療癒停靠站】AI 時代裡的手感溫度"]["venue"], "松山機場國際線候機室")
        e = self.t["胡克敏水墨百花圖集原作展"]
        self.assertEqual((e["venue"], e["address"]), ("臺北市大安區", "臺北市大安區"), "placeholder venue names")
        e = self.t["陳彥廷 創作個展【微光】"]
        self.assertEqual((e["venue"], e["tab"], e["venueId"]), ("金車文藝中心臺北南京館", "art", None))

    def test_kid_flags_and_fields(self):
        kid = {e["title"]: e["kidWhy"] for e in self.items if e["kid"]}
        self.assertEqual(kid, {
            "幾米25週年活動！《幾米快閃店》、《與幾米頭碰頭》": "兒童向主題「幾米」",
            "從前從前－繪說童話郵票特展": "展名提到「童話」",
            "常設展 《魔幻森林─文山劇場工作坊》": "介紹提到「兒童」「親子」",
        })
        e = next(e for e in self.items if e["title"].startswith("幾米25週年"))
        self.assertEqual(e["fee"], "需購票（票價詳見官網）")
        self.assertTrue(e["url"].startswith("https://cloud.culture.tw/frontsite/inquiry/eventInquiryAction.do?"),
                        "without an event site, link to the culture.tw event page")
        self.assertEqual((e["start"], e["end"]), ("2026-10-09", "2026-12-20"))

    def test_pop_up_shops_are_kept_only_when_kid_related(self):
        def item(uid, title):
            return {"UID": uid, "title": title, "startDate": "2026/12/01", "endDate": "2026/12/31",
                    "showInfo": [{"location": "臺北市中正區八德路一段1號", "locationName": "某展場"}]}
        items = X.parse_culture([item("a", "Hello Kitty台灣感性 快閃店"), item("b", "早午餐兄弟BRUNCH CAFÉ 放空所"),
                                 item("c", "TOMICA 快閃店"), item("d", "城市光影展")], CFG, "6")
        self.assertEqual([e["title"] for e in items], ["TOMICA 快閃店", "城市光影展"])

    def test_other_categories_need_an_exhibition_title(self):
        items = X.parse_culture(json.loads(fixture("expo_culture_other.json")), CFG, "15")
        self.assertEqual([e["title"] for e in items], ["留美旅法畫家 李萬全個展"], "影展 and tours are not exhibitions")
        self.assertEqual((items[0]["address"], items[0]["tab"]), ("臺北市民生東路二段24號", "art"))


class VenueParserTests(unittest.TestCase):
    def test_tfam(self):
        items = by_title(X.parse_tfam(json.loads(fixture("expo_tfam.json")), VENUES["tfam"]))
        self.assertEqual(len(items), 3)
        e = items["I Spy Love，發現愛"]
        self.assertEqual((e["kid"], e["kidWhy"]), (True, "兒童展區：兒童藝術教育中心"))
        self.assertEqual((e["start"], e["end"], e["tab"]), ("2026-10-03", "2027-02-21", "art"))
        self.assertEqual(e["url"], "https://www.tfam.museum/Exhibition/Exhibition_Special.aspx?ddlLang=zh-tw&id=816")
        self.assertFalse(items["坂本龍一︱觀音．聽時"]["kid"])
        self.assertNotIn("<p>", items["坂本龍一︱觀音．聽時"]["desc"])
        with self.assertRaises(ValueError):
            X.parse_tfam({"Status": "0"}, VENUES["tfam"])

    def test_ntcam(self):
        items = by_title(X.parse_ntcam(json.loads(fixture("expo_ntcam.json")), VENUES["ntcam"]))
        self.assertEqual(len(items), 4, "current and upcoming exhibitions")
        e = items["2026 套圈圈：藝術共感行動"]
        self.assertEqual((e["place"], e["kid"], e["kidWhy"]), ("探索基地 L4", True, "兒童展區：探索基地"))
        self.assertEqual((e["start"], e["end"], e["fee"]), ("2026-11-28", "2027-03-21", "免費"))
        self.assertEqual(items["畫外拓徑：李梅樹．楊三郎．李石樵"]["fee"], "NT$100")
        self.assertEqual(items["無主之歌──在廢墟與體系之間"]["start"], "2026-12-19")
        self.assertEqual(e["url"], "https://ntcart.museum/exhibition_content.aspx?id=H2611001")
        with self.assertRaises(ValueError):
            X.parse_ntcam({"error": "x"}, VENUES["ntcam"])

    def test_juming(self):
        page = fixture("expo_juming.html")
        items = by_title(X.parse_juming(page, VENUES["juming"]))
        self.assertEqual(len(items), 2)
        e = items["我喜歡在這裡"]
        self.assertEqual((e["start"], e["end"], e["place"]), ("2026-02-10", "2027-01-17", "兒童藝術中心"))
        self.assertEqual((e["kid"], e["kidWhy"]), (True, "兒童展區：兒童藝術中心"))
        self.assertIn("生態池", e["desc"])
        self.assertEqual(e["url"], "https://www.juming.org.tw/main/modules/MySpace/index.php?xmlid=386629")
        self.assertFalse(items["臺灣當代雕塑展《恆形—雕塑作為方法》"]["kid"])
        self.assertNotIn("MsgUserName", page, "the fixture carries no staff names")
        with self.assertRaises(ValueError):
            X.parse_juming("<html></html>", VENUES["juming"])

    def test_cksmh(self):
        venue = VENUES["cksmh"]
        items = by_title(X.parse_cksmh(fixture("expo_cksmh.html"), venue, venue["url"]))
        self.assertEqual(len(items), 4)
        self.assertTrue(all(e["fee"] == "免費" for t, e in items.items() if t != "TOMICA & PLARAIL交通慶典 in TAIPEI"))
        e = items["自由花蕊"]
        self.assertEqual((e["start"], e["end"], e["place"]), ("2025-11-24", "2030-12-31", "常設展廳"))
        self.assertEqual(e["url"], "https://www.cksmh.gov.tw/cp.aspx?n=9398", "the exhibition's own page")
        self.assertIsNone(e["desc"], "a description that only held the link is dropped")
        e = items["第十一屆全國學藝競賽孩子的藝想世界公益畫展"]
        self.assertEqual((e["kid"], e["kidWhy"]), (True, "展名提到「孩子」"))
        self.assertTrue(e["url"].endswith("actId=61186"))
        self.assertEqual(items["TOMICA & PLARAIL交通慶典 in TAIPEI"]["kidWhy"], "兒童向主題「TOMICA」")
        with self.assertRaises(ValueError):
            X.parse_cksmh("<html></html>", venue, venue["url"])

    def test_ntsec(self):
        venue = VENUES["ntsec"]
        items = by_title(X.parse_ntsec(fixture("expo_ntsec.html"), venue, venue["url"]))
        self.assertEqual(len(items), 4)
        self.assertTrue(all(e["kid"] and e["kidWhy"] == venue["kidNote"] for e in items.values()))
        e = items["「想．玩：好奇球之旅」特展"]
        self.assertEqual((e["start"], e["end"], e["desc"]), ("2026-11-07", "2027-11-14", None))
        self.assertEqual(e["url"], "https://www.ntsec.gov.tw/article/detail.aspx?a=6182")
        self.assertEqual((items["無中生有料理站"]["start"], items["無中生有料理站"]["end"]), ("2026-10-29", "2026-12-27"))
        e = items["《VR探索虛實穿越》小王子奇幻星旅"]
        self.assertEqual((e["start"], e["end"], e["desc"]), (None, "2027-04-30", None))
        e = items["設計我們的世界-科技性別化創新"]
        self.assertEqual((e["start"], e["end"], e["place"]), (None, None, "3F"))
        with self.assertRaises(ValueError):
            X.parse_ntsec("<html></html>", venue, venue["url"])

    def test_songshan(self):
        base = VENUES["songshan"]["url"]
        items, last = X.parse_songshan_list(fixture("expo_songshan_list.html"), base)
        self.assertEqual((len(items), last), (5, 2))
        z = next(i for i in items if i["title"] == "THE ZODIAC｜十二生肖展")
        self.assertEqual((z["start"], z["end"]), ("2026-11-26", "2027-01-31"))
        self.assertEqual(z["url"], base + "/activity/0615ab13-a65d-4c72-974b-5b378a184a8d")
        detail = X.parse_songshan_detail(fixture("expo_songshan_detail.html"))
        self.assertEqual(detail["place"], "松山文創園區 藝思空間")
        self.assertIn("十二生肖，承載千年東方文化", detail["desc"])
        with self.assertRaises(ValueError):
            X.parse_songshan_list("<html></html>", base)

    def test_huashan(self):
        items, pages = X.parse_huashan_list(fixture("expo_huashan_list.html"))
        self.assertEqual(pages, 1)
        self.assertEqual([i["title"] for i in items], ["家扶基金會家庭寄養安置服務45週年特展", "膽大黨 Animation Works展"],
                         "workshops (活動) and theatre shows are skipped")
        first, second = items
        self.assertEqual((first["start"], first["end"]), ("2026-12-05", "2026-12-13"), "UTC dates are converted")
        self.assertEqual(first["place"], "中7B館 維修工場")
        self.assertEqual(second["url"], "https://www.huashan1914.com/exhibition/DAN%20DA%20DAN")
        self.assertEqual(second["place"], "東2A館、東2B館")
        self.assertEqual(X._huashan_url("a.b c"), "https://www.huashan1914.com/exhibition/a%2Eb%20c")
        detail = X.parse_huashan_detail(fixture("expo_huashan_detail.html"))
        self.assertTrue(detail["desc"].startswith("家扶寄養45週年特展"))
        self.assertEqual(detail["hours"], "(平日) 10:30 ~18:30 / (假日) 10:30 ~19:00")
        with self.assertRaises(ValueError):
            X.parse_huashan_list("<html></html>")


class ScrapeTests(unittest.TestCase):
    def scrape(self, src: str, fail: tuple[str, ...] = ()):
        logs: list[str] = []
        fx = FakeFetcher(fail=fail)
        items = X.scrape(src, fx, CFG, TODAY, HORIZON, logs.append)
        return by_title(items), fx, logs

    def test_labels(self):
        labels = X.labels(CFG)
        self.assertEqual(list(labels)[0], X.CULTURE)
        self.assertEqual(set(labels), {X.CULTURE} | {f"ex-{v}" for v in VENUES})

    def test_culture_reads_every_category(self):
        items, fx, _ = self.scrape(X.CULTURE)
        self.assertEqual(len(fx.calls), len(CFG["culture"]["categories"]))
        self.assertIn("留美旅法畫家 李萬全個展", items)
        self.assertTrue(all(e["end"] is None or e["end"] >= "2026-12-03" for e in items.values()))

    def test_tfam_reads_current_and_upcoming(self):
        items, fx, _ = self.scrape("ex-tfam")
        self.assertEqual(len(fx.calls), 2)
        self.assertEqual(len(items), 3)

    def test_songshan_filters_and_details(self):
        items, fx, logs = self.scrape("ex-songshan")
        self.assertEqual(sorted(items), ["THE ZODIAC｜十二生肖展", "松菸夜光花園 光影展 THE LUMINOUS GARDEN"],
                         "guides, pop-up stores and one-day talks are skipped; page 2 repeats are merged")
        z = items["THE ZODIAC｜十二生肖展"]
        self.assertEqual(z["place"], "藝思空間")
        self.assertFalse(z["desc"].startswith("日期"), "date and place lines are removed from the description")
        self.assertIn("夜幕降臨", items["松菸夜光花園 光影展 THE LUMINOUS GARDEN"]["desc"], "falls back to the summary")
        self.assertEqual(len([u for u in fx.calls if "/activity/" in u]), 2)
        self.assertEqual(logs[-1], "  松山文創園區：2 檔展覽，親子相關 0 檔")

    def test_songshan_detail_failure_is_not_fatal(self):
        items, _, logs = self.scrape("ex-songshan", fail=("/activity/0615ab13",))
        self.assertEqual(items["THE ZODIAC｜十二生肖展"]["desc"], "THE ZODIAC｜十二生肖展")
        self.assertTrue(any("松菸展覽介紹讀取失敗" in m for m in logs))

    def test_huashan_details(self):
        items, _, logs = self.scrape("ex-huashan")
        e = items["家扶基金會家庭寄養安置服務45週年特展"]
        self.assertIn("休止符", e["desc"])
        self.assertTrue(e["hours"].startswith("(平日)"))
        self.assertIsNone(items["膽大黨 Animation Works展"]["desc"])
        self.assertTrue(any("華山展覽介紹讀取失敗" in m for m in logs), "a broken detail page is only logged")

    def test_unknown_source(self):
        with self.assertRaises(ValueError):
            X.scrape("ex-nowhere", FakeFetcher(), CFG, TODAY, HORIZON, _log)


if __name__ == "__main__":
    unittest.main()
