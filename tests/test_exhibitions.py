"""展覽／美術館（臺北、新北、桃園、臺中、臺南）：解析、親子判斷、去除重複（tests/fixtures/expo_* 為官網資料的精簡樣本）。"""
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
        self.assertEqual(X.city_of("桃園市中壢區中大路300號"), "桃園市")
        self.assertEqual(X.city_of("臺中市西區五權西路一段2號"), "臺中市")
        self.assertEqual(X.city_of("700台南市中西區忠義路二段1號"), "臺南市")
        self.assertEqual(X.city_of("臺中縣豐原區"), "臺中市", "former county names")
        self.assertEqual(X.city_of("中市西屯區市政北七路100號"), "臺中市")
        self.assertEqual(X.city_of("70041南市中西區"), "臺南市")
        self.assertEqual(X.city_of("桃市桃園區縣府路21號"), "桃園市")

    def test_district_only(self):
        self.assertEqual(X.city_of("中正區八德路一段一號"), "臺北市")
        self.assertEqual(X.city_of("10048中正區中山南路21號"), "臺北市")
        self.assertEqual(X.city_of("板橋區縣民大道二段7號"), "新北市")
        self.assertEqual(X.city_of("中正區桃園街10號"), "臺北市", "a street named after another city")
        self.assertEqual(X.city_of("西屯區中科路2201號"), "臺中市")
        self.assertEqual(X.city_of("安平區光州路1號"), "臺南市")
        self.assertEqual(X.city_of("中壢區中大路300號"), "桃園市", "not 臺中市中區")

    def test_shared_districts_need_coordinates(self):
        self.assertEqual(X.city_of("北區館前路1號", lng="120.6661", lat="24.1573"), "臺中市")
        self.assertEqual(X.city_of("北區公園南路1號", lng="120.2055", lat="23.0050"), "臺南市")
        self.assertEqual(X.city_of("西區五權西路一段2號", lng="120.6631", lat="24.1414"), "臺中市")
        self.assertIsNone(X.city_of("西區民族路1號", lng="120.4400", lat="23.4800"), "嘉義市西區")
        self.assertIsNone(X.city_of("東區光復路二段1號", lng="120.9900", lat="24.8000"), "新竹市東區")
        self.assertIsNone(X.city_of("東區大學路1號"), "no coordinates: the city is unknown")
        self.assertEqual(X.city_of("大安區信義路三段1號"), "臺北市", "臺北市大安區 without coordinates")
        self.assertEqual(X.city_of("大安區中山南路1號", lng="120.5860", lat="24.3470"), "臺中市")

    def test_other_places(self):
        self.assertIsNone(X.city_of("埔里鎮中台路8號"))
        self.assertIsNone(X.city_of("新竹市東區光復路二段1號"))
        self.assertIsNone(X.city_of("高雄市鼓山區美術館路80號"))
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

    def test_age_text_from_description(self):
        """介紹寫到的適合年齡：同一句要提到兒童等字詞；票價說明、不是孩子年齡的「歲」不算；VR 體驗提醒年齡限制"""
        cases = [
            ("動力夢工廠", "探索基地的親子互動教育展，提供3至10歲兒童與陪伴者一個自在探索的藝術教育空間。", "介紹寫 3–10 歲"),
            ("小小建築師", "適合 4-12 歲的小朋友動手做。", "介紹寫 4–12 歲"),
            ("科學遊樂園", "建議6歲以上兒童在家長陪同下體驗。", "介紹寫 6 歲以上"),
            ("奇幻自然", "踏進展場首先映入眼簾是一件逾400歲的巨大臺灣雲杉標本，小朋友可以用觸覺感受。", None),
            ("關鍵字", "本展聚焦35歲左右新世代雕塑家。", None),
            ("恐龍展", "兒童票 6 歲以下免費入場。", None),
            ("《VR探索虛實穿越》小王子奇幻星旅", None, "VR 體驗多有年齡限制，請查官網"),
            ("XR 沉浸玩家｜三大 VR 節目", "適合 7-12 歲兒童。", "介紹寫 7–12 歲"),
            ("DIVERSE 藝術展", None, None),
        ]
        for title, desc, want in cases:
            with self.subTest(title=title):
                self.assertEqual(X.age_text(title, desc), want)
        rec = X.make({"id": "v", "name": "館"}, "ex-x", 1, "動力夢工廠", desc="提供3至10歲兒童自在探索的空間。")
        self.assertEqual(rec["ageText"], "介紹寫 3–10 歲")
        self.assertNotIn("ageText", X.make({"id": "v", "name": "館"}, "ex-x", 2, "油畫個展", desc="作品三十件。"))

    def test_sports_events_are_not_exhibitions(self):
        """匹克球巡迴賽、路跑等運動賽事不是展覽（例如松菸的 SNOOPY PICKLEBALL TOUR）"""
        for title in ("SNOOPY PICKLEBALL TOUR 台北松菸站", "史努比匹克球體驗", "親子路跑", "城市馬拉松"):
            self.assertTrue(X.NOT_EXHIBIT.search(title), title)
        for title in ("史努比特展", "運動科學特展", "球的藝術"):
            self.assertIsNone(X.NOT_EXHIBIT.search(title), title)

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


class DescriptionTests(unittest.TestCase):
    def test_labels_and_headings_are_removed(self):
        self.assertEqual(X.clean_desc("策展人：本館\n展覽顧問：本館\n\n展覽概述：\n篆刻是一門藝術"), "篆刻是一門藝術")
        self.assertEqual(X.clean_desc("展覽簡介：本展介紹山林"), "本展介紹山林")
        self.assertEqual(X.clean_desc("展覽簡介｜\n本展介紹山林\n展覽日期｜ 2026/11/27–2027/01/24\n展覽地點｜新板藝廊"),
                         "本展介紹山林", "新北市文化局的頁面以全形直線分隔標題與內容")
        self.assertEqual(X.clean_desc("時間的形狀是本展的主題"), "時間的形狀是本展的主題", "a label word without a colon")
        long_line = "地點：" + "很長的說明" * 20
        self.assertEqual(X.clean_desc(long_line), long_line, "long lines are text, not labels")
        self.assertIsNone(X.clean_desc(""))

    def test_place_prefix(self):
        venue = VENUES["tcam"]
        self.assertEqual(X.make(venue, "ex-tcam", 1, "甲", place="綠美圖的各個角落")["place"], "綠美圖的各個角落",
                         "a phrase that starts with the venue name is kept")
        self.assertEqual(X.make(venue, "ex-tcam", 1, "甲", place="綠美圖｜文化之森")["place"], "文化之森")
        self.assertEqual(X.make(venue, "ex-tcam", 1, "甲", place="臺中市立美術館 展覽室D、E")["place"], "展覽室D、E")
        self.assertIsNone(X.make(venue, "ex-tcam", 1, "甲", place="臺中市立美術館")["place"])

    def test_kid_hint_comes_last(self):
        self.assertEqual(X.kid_reason({}, "角落任務", None, None, "館方分類"), (True, "館方分類"))
        self.assertEqual(X.kid_reason({}, "角落任務", None, "適合親子", "館方分類"), (True, "介紹提到「親子」"))
        self.assertEqual(X.kid_reason({}, "大人的童話", None, None, "館方分類"), (False, None))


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

    def test_only_offline_exhibitions_in_the_five_cities(self):
        self.assertEqual(len(self.items), 10)
        self.assertNotIn("《定格微光》線上攝影展", self.t, "online-only exhibitions are skipped")
        self.assertFalse([e for e in self.items if "一座博物館的誕生" in e["title"]], "南投 is not covered")
        self.assertTrue(all(e["city"] in X.CITIES for e in self.items))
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

    def test_central_and_southern_cities(self):
        def item(uid, title, location, name, lng="", lat=""):
            return {"UID": uid, "title": title, "startDate": "2026/12/01", "endDate": "2026/12/31",
                    "showInfo": [{"location": location, "locationName": name, "longitude": lng, "latitude": lat}]}
        items = by_title(X.parse_culture([
            item("a", "城市光影展", "中市西屯區市政北七路100號", "某藝廊"),
            item("b", "恐龍特展", "北區館前路1號", "第一特展室", "120.6661", "24.1573"),
            item("c", "府城老照片展", "北區公園南路1號", "某文化中心", "120.2055", "23.0050"),
            item("d", "竹塹風華展", "東區光復路二段1號", "某藝文空間", "120.9900", "24.8000"),
        ], CFG, "6"))
        self.assertEqual(sorted(items), ["城市光影展", "府城老照片展", "恐龍特展"], "新竹市東區 is not covered")
        e = items["城市光影展"]
        self.assertEqual((e["city"], e["address"], e["tab"]), ("臺中市", "臺中市西屯區市政北七路100號", "art"))
        e = items["恐龍特展"]
        self.assertEqual((e["venueId"], e["venue"], e["place"], e["city"]),
                         ("nmns", "國立自然科學博物館", "第一特展室", "臺中市"), "the hall is matched by address")
        self.assertTrue(e["kid"])
        e = items["府城老照片展"]
        self.assertEqual((e["city"], e["address"]), ("臺南市", "臺南市北區公園南路1號"))

    def test_museums_go_to_the_exhibition_tab(self):
        self.assertEqual(X.culture_tab("桃園市立大溪木藝生態博物館-工藝師宿舍"), "expo")
        self.assertEqual(X.culture_tab("臺中市纖維工藝博物館"), "expo")
        self.assertEqual(X.culture_tab("臺中市港區藝術中心"), "art")
        self.assertEqual(X.culture_tab("某美術博物館"), "art")
        self.assertEqual(X.culture_tab("國立臺灣史前文化博物館南科考古館"), "expo")

    def test_ticket_products_are_skipped(self):
        def item(uid, title):
            return {"UID": uid, "title": title, "startDate": "2026/12/01", "endDate": "2026/12/31",
                    "showInfo": [{"location": "臺中市西區五權西路一段2號", "locationName": "某展場"}]}
        items = X.parse_culture([item("a", "恐龍親子特展 無限卡及無限卡組"), item("b", "恐龍親子特展 雙人套票"),
                                 item("c", "恐龍親子特展")], CFG, "6")
        self.assertEqual([e["title"] for e in items], ["恐龍親子特展"])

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
        items = by_title(X.parse_moc(fixture("expo_cksmh.html"), venue, venue["url"]))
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
            X.parse_moc("<html></html>", venue, venue["url"])

    def test_ntmofa(self):
        venue = VENUES["ntmofa"]
        items = by_title(X.parse_moc(fixture("expo_ntmofa_current.html"), venue, venue["urls"][0]))
        self.assertEqual(sorted(items), ["「文字跑進作品裡了!」2026藝術教育展", "時代印記：國美典藏常設展"],
                         "online and off-site (airport) exhibitions are skipped")
        e = items["「文字跑進作品裡了!」2026藝術教育展"]
        self.assertEqual((e["start"], e["end"], e["tab"], e["city"]), ("2026-09-29", "2027-08-29", "art", "臺中市"))
        self.assertEqual((e["kid"], e["kidWhy"]), (True, "介紹提到「兒童」「大小朋友」「親子」"))
        self.assertEqual(e["url"], "https://event.culture.tw/mocweb/reg/NTMOFA/Detail.init.ctr?actId=60146")
        self.assertFalse(items["時代印記：國美典藏常設展"]["kid"])
        self.assertEqual(X.parse_moc(fixture("expo_ntmofa_upcoming.html"), venue, venue["urls"][1]), [],
                         "an empty 展覽預告 list is not an error")

    def test_nmns(self):
        venue = VENUES["nmns"]
        items = by_title(X.parse_nmns(fixture("expo_nmns.html"), venue, venue["url"]))
        self.assertEqual(len(items), 3)
        self.assertTrue(all(e["kid"] and e["kidWhy"] == venue["kidNote"] for e in items.values()))
        e = items["聖誕．紅妝花展"]
        self.assertEqual((e["id"], e["start"], e["end"], e["place"]),
                         ("ex-nmns-Exhibition-000621", "2026-12-03", "2027-01-03", "植物園/特展室"))
        self.assertEqual(e["hours"], "定時解說場次 13:00（週六、日及國定假日）")
        self.assertEqual(e["url"], "https://www.nmns.edu.tw/ch/exhibitions/special-exhibitions/Exhibition-000621/")
        self.assertIsNone(items["碳鎖未來：碳捕捉、應用與封存"]["hours"])
        with self.assertRaises(ValueError):
            X.parse_nmns("<html></html>", venue, venue["url"])

    def test_tnam(self):
        base = VENUES["tnam"]["base"]
        items, last = X.parse_tnam_list(fixture("expo_tnam_current.html"), base)
        self.assertEqual(last, 2)
        self.assertEqual(items, [{"id": "726", "title": "迴圈．超展開：第一屆臺南藝術雙年展",
                                  "url": "https://www.tnam.museum/exhibition/detail/726", "start": "2026-10-31",
                                  "end": "2027-03-01", "place": "16 核心展館 + 16 衛星展館"}],
                         "the Japanese/Korean edition and the repeated banner item are skipped")
        items, _ = X.parse_tnam_list(fixture("expo_tnam_current_2.html"), base)
        self.assertEqual([i["title"] for i in items], ["搜查記：警察異能館"], "the English title is removed")
        self.assertEqual(X.parse_tnam_list(fixture("expo_tnam_upcoming.html"), base), ([], 1))
        desc = X.parse_tnam_detail(fixture("expo_tnam_detail.html"))
        self.assertTrue(desc.startswith("當昔日警察署轉化為今日的美術館"))
        self.assertNotIn("藝術家甲", desc, "only the first tab (展覽介紹) is used")
        self.assertEqual(X.parse_tnam_detail('<meta name="description" content="展覽摘要">'), "展覽摘要")
        with self.assertRaises(ValueError):
            X.parse_tnam_list("<html></html>", base)

    def test_zh_title(self):
        self.assertEqual(X.zh_title("16 核心展館 + 16 衛星展館╱16 Main Venues + 16 Satellite Venues"),
                         "16 核心展館 + 16 衛星展館")
        self.assertEqual(X.zh_title("梅澤捨次郎—檔案中的生命軌跡 Umezawa Sutejirou-Echoes in the Archive"),
                         "梅澤捨次郎—檔案中的生命軌跡")
        self.assertEqual(X.zh_title("「島嶼」 Island"), "「島嶼」")
        self.assertEqual(X.zh_title("Hello World"), "Hello World", "English-only text is kept")

    def test_nmth(self):
        venue = VENUES["nmth"]
        items = by_title(X.parse_nmth(fixture("expo_nmth.html"), venue, venue["url"]))
        self.assertEqual(len(items), 2)
        e = items["山的呼喚：臺灣登山百年軌跡特展"]
        self.assertEqual((e["start"], e["end"], e["place"]), ("2026-12-01", "2027-08-29", "展示教育大樓4樓第2特展室"))
        self.assertTrue(e["desc"].startswith("臺灣是一座多山的島嶼"), "the 展覽總說 heading is removed")
        self.assertTrue(e["desc"].endswith("…"))
        self.assertEqual(e["url"], "https://www.nmth.gov.tw/News_Content2.aspx?n=4105&s=265750")
        self.assertFalse(e["kid"])
        e = items["第五回台江流域學習故事展「環境守護者」"]
        self.assertEqual((e["kid"], e["kidWhy"], e["tab"]), (True, "介紹提到「幼兒」", "expo"))
        with self.assertRaises(ValueError):
            X.parse_nmth("<html></html>", venue, venue["url"])

    def test_tcam(self):
        items = X.parse_tcam_list(json.loads(fixture("expo_tcam_current.json")))
        self.assertEqual([i["title"] for i in items], ["蠍子與青蛙：國巨基金會典藏展", "庫房裡的光", "角落任務"],
                         "posts without a title are skipped")
        self.assertEqual((items[1]["start"], items[1]["end"], items[1]["categories"]), ("2025-10-28", None, ["藝術教育"]))
        detail = X.parse_tcam_detail(json.loads(fixture("expo_tcam_detail.json")))
        self.assertEqual(detail["categories"], ["藝術教育"])
        self.assertTrue(detail["desc"].startswith("角落任務 Play Space Plug-in"))
        self.assertNotIn("主辦單位", detail["desc"], "only the first editor block is used")
        self.assertEqual(X.parse_tcam_detail({"status": 404}), {"desc": None, "categories": []})
        self.assertIsNone(X.tcam_date("2026-1-5"))
        with self.assertRaises(ValueError):
            X.parse_tcam_list({"status": 500})

    def test_tmofa(self):
        venue = VENUES["tmofa"]
        items = by_title(X.parse_tmofa(fixture("expo_tmofa.html"), venue, TODAY))
        self.assertEqual(sorted(items), ["典藏常設展：看見桃園", "巴魯巴的謎題", "時．潮 印記"], "English rows are skipped")
        e = items["巴魯巴的謎題"]
        self.assertEqual((e["id"], e["venue"], e["address"], e["place"]),
                         ("ex-tmofa-163", "桃園市兒童美術館", "桃園市中壢區高鐵南路二段90號", None))
        self.assertEqual((e["start"], e["end"], e["kid"], e["kidWhy"]),
                         ("2026-12-23", "2027-05-23", True, "兒童美術館展覽（以兒童與親子為對象）"))
        self.assertEqual(e["url"], venue["upcomingUrl"])
        e = items["時．潮 印記"]
        self.assertEqual((e["venue"], e["address"], e["kid"]), ("橫山書法藝術館", "桃園市大園區大仁路100號", False))
        self.assertEqual(e["desc"], "篆刻，是一門以文字為創作核心的藝術，它結合篆法、章法與刀法。",
                         "curator lines and the 展覽概述 heading are removed")
        e = items["典藏常設展：看見桃園"]
        self.assertEqual((e["venue"], e["place"], e["url"]), ("桃園市立美術館", "展覽室1", venue["listUrl"]))
        with self.assertRaises(ValueError):
            X.parse_tmofa("<html></html>", venue, TODAY)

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


class XinbanTests(unittest.TestCase):
    """新板藝廊（新北市文化局）：當期展覽列表、展演訊息的展覽預告與內文頁。"""

    def test_lists(self):
        venue = VENUES["xinban"]
        (row,) = X.parse_xinban_list(fixture("expo_xinban_list.html"), venue["url"])
        self.assertEqual(row, {
            "sid": "0Q321492691548018933", "category": "轉知訊息", "title": "凝視日常—王慶成、簡川特雙個展",
            "url": "https://www.culture.ntpc.gov.tw/newtaipeigallery/xceventsnews/cont"
                   "?xsmsid=0M196515472283063557&sid=0Q321492691548018933"})
        notices = X.parse_xinban_list(fixture("expo_xinban_notices.html"), venue["noticesUrl"])
        self.assertEqual([(r["category"], r["title"]) for r in notices][:2],
                         [("展覽資訊", "Prism14+ 我們所見之處：台日韓藝術交流展"), ("轉知訊息", "失智友善環境宣導")],
                         "「【展覽預告】」與英文展名不列入展名")
        self.assertEqual(notices[2]["title"], "【轉知】演唱會安全購票守則", "only preview tags are removed")
        with self.assertRaises(ValueError):
            X.parse_xinban_list("<html><body>網站維護中</body></html>", venue["url"])

    def test_detail(self):
        d = X.parse_xinban_detail(fixture("expo_xinban_detail.html"))
        self.assertEqual((d["start"], d["end"]), ("2026-11-27", "2027-01-24"))
        e = X.make(VENUES["xinban"], "ex-xinban", "x", "凝視日常—王慶成、簡川特雙個展", start=d["start"], end=d["end"],
                   desc=d["desc"])
        self.assertTrue(e["desc"].startswith("最平凡的景致"), "the heading and the date/place lines are removed")
        self.assertNotIn("展覽日期", e["desc"])
        self.assertEqual((e["kid"], e["tab"], e["city"]), (False, "art", "新北市"), "a general art exhibition")
        self.assertEqual(X.parse_xinban_detail("<html><body>沒有內容</body></html>"),
                         {"start": None, "end": None, "desc": None})

    def test_childrens_festival_exhibition_is_kid_related(self):
        page = fixture("expo_xinban_detail.html").replace(
            "最平凡的景致，蘊藏深厚的人文底蘊。", "新北市兒童藝術節：邀請小朋友發揮想像力，召喚屬於自己的小怪獸。")
        d = X.parse_xinban_detail(page)
        e = X.make(VENUES["xinban"], "ex-xinban", "x", "魔幻森林裡的藝術家", start=d["start"], end=d["end"], desc=d["desc"])
        self.assertEqual((e["kid"], e["kidWhy"]), (True, "介紹提到「兒童」「小朋友」"))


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

    def test_ntmofa_reads_current_and_upcoming(self):
        items, fx, _ = self.scrape("ex-ntmofa")
        self.assertEqual(len(fx.calls), 2)
        self.assertEqual(len(items), 2)

    def test_tnam_pages_and_details(self):
        items, fx, logs = self.scrape("ex-tnam")
        self.assertEqual(sorted(items), ["搜查記：警察異能館", "迴圈．超展開：第一屆臺南藝術雙年展"])
        self.assertIn("https://www.tnam.museum/exhibition/current?page=2", fx.calls)
        self.assertTrue(items["搜查記：警察異能館"]["desc"].startswith("當昔日警察署"))
        self.assertIsNone(items["迴圈．超展開：第一屆臺南藝術雙年展"]["desc"], "an empty detail page gives no text")
        self.assertEqual({e["tab"] for e in items.values()}, {"art"})

    def test_tcam_categories_and_details(self):
        items, fx, logs = self.scrape("ex-tcam", fail=("/exhibition/thescorpionandthefrog",))
        self.assertEqual(len(items), 3)
        e = items["角落任務"]
        self.assertEqual((e["kid"], e["kidWhy"]), (True, "中美館藝術教育展（全齡互動）"))
        self.assertEqual(e["url"], "https://www.tcam.museum/zh/exhibition/"
                                   "%E8%A7%92%E8%90%BD%E4%BB%BB%E5%8B%99-play-space-plug-in")
        self.assertTrue(e["desc"].startswith("角落任務"))
        self.assertTrue(items["庫房裡的光"]["kid"], "the category on the list is enough")
        e = items["蠍子與青蛙：國巨基金會典藏展"]
        self.assertEqual((e["kid"], e["desc"], e["place"]), (False, None, "展覽室D、E"))
        self.assertTrue(any("中美館展覽介紹讀取失敗" in m for m in logs), "a broken detail page is only logged")
        self.assertEqual(len([u for u in fx.calls if "/exhibition/" in u and "exhibition-post" not in u]), 3)

    def test_tmofa_drops_finished_exhibitions(self):
        items, fx, _ = self.scrape("ex-tmofa")
        self.assertEqual(fx.calls, [VENUES["tmofa"]["url"]], "only the home page is read")
        self.assertEqual(sorted(items), ["巴魯巴的謎題", "時．潮 印記"])

    def test_nmns_and_nmth(self):
        items, _, _ = self.scrape("ex-nmns")
        self.assertEqual(len(items), 3)
        items, _, _ = self.scrape("ex-nmth")
        self.assertEqual(len(items), 2)

    def test_xinban_reads_previews_and_drops_finished(self):
        items, fx, logs = self.scrape("ex-xinban")
        self.assertEqual(sorted(items), ["凝視日常—王慶成、簡川特雙個展"], "the October preview has ended")
        e = items["凝視日常—王慶成、簡川特雙個展"]
        self.assertEqual((e["fee"], e["hours"], e["address"]),
                         ("免費", VENUES["xinban"]["hours"], "新北市板橋區漢生東路166號3樓"))
        self.assertEqual(len(fx.calls), 4, "two lists, the current exhibition and the one 展覽資訊 preview")
        self.assertEqual(logs[-1], "  新板藝廊：1 檔展覽，親子相關 0 檔")

    def test_unknown_source(self):
        with self.assertRaises(ValueError):
            X.scrape("ex-nowhere", FakeFetcher(), CFG, TODAY, HORIZON, _log)


if __name__ == "__main__":
    unittest.main()
