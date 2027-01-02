"""網頁本身的檢查：資料載入前的佔位要和設定、app.js 一致，粉圓體的子集要涵蓋會用到的字。"""
from __future__ import annotations

import json
import math
import re
import struct
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
INDEX = (DOCS / "index.html").read_text(encoding="utf-8")
APP = (DOCS / "assets" / "app.js").read_text(encoding="utf-8")
STYLE = (DOCS / "assets" / "style.css").read_text(encoding="utf-8")
CONFIG = json.loads((ROOT / "config" / "sites.json").read_text(encoding="utf-8"))
LOCATIONS = CONFIG["locations"]

# app.js 填入、以粉圓體顯示的文字（style.css 裡用 var(--round) 的地方）：
# 日期與時間（.dayh、.tm b、.rd b、.day .dh b、.closures li b）、數字（.dn b、.vn b）、
# 展覽分組名稱與展期（.dayh、.xd），分頁名稱另外從 app.js 讀出
DYNAMIC = (
    "0123456789/:, "
    "全天"
    "星期日一二三四五六"
    "—"
    "展出中即將開展"
    "常設展／長期展出即日起～（）"
)


class Page(HTMLParser):
    """收集標題文字、地點佔位，以及 meta 與 link 標籤。"""

    def __init__(self):
        super().__init__()
        self.headings: list[str] = []
        self.locs: list[dict] = []
        self.meta: dict[str, str] = {}
        self.links: list[dict] = []
        self._heading = 0
        self._loc: dict | None = None
        self._in_locs = False
        self._depth = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("h1", "h2", "h3"):
            self._heading += 1
            self.headings.append("")
        if tag == "nav" and a.get("id") == "locs":
            self._in_locs = True
        if self._in_locs and tag == "a":
            self._loc = {"href": a.get("href"), "title": a.get("title"), "name": "", "_span": False}
        if self._loc is not None and tag == "span":
            self._loc["_span"] = True
        if tag == "meta" and (a.get("property") or a.get("name")):
            self.meta[a.get("property") or a.get("name")] = a.get("content", "")
        if tag == "link":
            self.links.append(a)

    def handle_endtag(self, tag):
        if tag in ("h1", "h2", "h3"):
            self._heading -= 1
        if self._loc is not None and tag == "span":
            self._loc["_span"] = False
        if self._loc is not None and tag == "a":
            self._loc.pop("_span")
            self.locs.append(self._loc)
            self._loc = None
        if tag == "nav":
            self._in_locs = False

    def handle_data(self, data):
        if self._heading:
            self.headings[-1] += data
        if self._loc is not None and self._loc["_span"]:
            self._loc["name"] += data


PAGE = Page()
PAGE.feed(INDEX)


class SiteTest(unittest.TestCase):
    def test_location_placeholders_match_config(self):
        expected = [{"href": "#all", "title": "全部地點", "name": "全部地點"}] + [
            {"href": f"#{l['id']}", "title": l.get("fullName") or l["name"], "name": l["name"]} for l in LOCATIONS]
        self.assertEqual(PAGE.locs, expected,
                         "index.html 的地點佔位要和 config/sites.json 的 locations 一致（順序、名稱、說明）")

    def test_round_font_subset_covers_headings(self):
        link = next(l["href"] for l in PAGE.links if "family=Huninn" in (l.get("href") or ""))
        query = parse_qs(urlparse(link).query)
        self.assertEqual(query.get("display"), ["swap"])
        subset = set(query["text"][0])
        views = re.findall(r"name: '([^']+)'", re.search(r"const VIEWS = \[(.*?)\];", APP).group(1))
        # 展覽分頁的標題與場館資訊的標題（XTAB 的 name、venues）
        tabs = [n for pair in re.findall(r"\w+: \{ name: '([^']+)', venues: '([^']+)', lead:", APP) for n in pair]
        subs = re.findall(r"(?:name|expo): '([^']+)'", re.search(r"const SUBS = \[(.*?)\];", APP).group(1))
        self.assertEqual(views, ["親子館與圖書館", "自費場館", "展覽", "美術館"])
        self.assertEqual(subs, ["活動排程", "展覽排程", "場館資訊"])
        self.assertEqual(tabs, ["展覽", "展覽場館", "美術館", "美術館與藝廊"])
        needed = set("".join(PAGE.headings + views + tabs + subs) + DYNAMIC) - set(" \n\t ")
        missing = sorted(needed - subset)
        self.assertFalse(missing, f"粉圓體的 text= 缺少這些字（標題會混用兩種字型）：{''.join(missing)}")
        self.assertIn('media="print" onload="this.media=\'all\'"', INDEX, "字型樣式表不能擋住畫面顯示")

    def test_view_placeholders_match_app(self):
        nav = re.search(r'<nav class="views" id="views"[^>]*>(.*?)</nav>', INDEX, re.S).group(1)
        placeholders = re.findall(r'<a class="view" href="([^"]+)"><b>([^<]+)</b>', nav)
        views = re.findall(r"\{ id: '([^']+)', name: '([^']+)' \}", re.search(r"const VIEWS = \[(.*?)\];", APP).group(1))
        expected = [("#all" if vid == "events" else "#paid/all" if vid == "paid" else f"#{vid}", name) for vid, name in views]
        self.assertEqual(placeholders, expected, "index.html 預先放好的分頁要和 app.js 的 VIEWS 一致（順序、名稱、連結）")

    def test_sub_switch_placeholder_matches_app(self):
        """「活動排程｜場館資訊」切換列的佔位要和 app.js 的 SUBS 一致；場館資訊的網址結尾是 /venues。
        每個分頁都有切換列（展覽分頁的第一顆叫「展覽排程」，資料載入前由 index.html 的小程式先換好）"""
        nav = re.search(r'<nav class="subs" id="subs"[^>]*>(.*?)</nav>', INDEX, re.S).group(1)
        placeholders = re.findall(r'<a class="sub" data-sub="([^"]+)" href="([^"]+)"><b>([^<]+)</b>', nav)
        subs_src = re.search(r"const SUBS = \[(.*?)\];", APP).group(1)
        subs = re.findall(r"\{ id: '([^']+)', name: '([^']+)'", subs_src)
        expected = [(sid, "#all/venues" if sid == "venues" else "#all", name) for sid, name in subs]
        self.assertEqual(placeholders, expected)
        expo_name = re.search(r"expo: '([^']+)'", subs_src).group(1)
        self.assertIn(f"'{expo_name}'", nav, "展覽分頁的切換列佔位要換成 SUBS 的 expo 名稱")
        self.assertIn("venues$/", INDEX, "<head> 要先依網址決定顯示活動排程或場館資訊，避免載入後版面跳動")

    def test_venue_heading_placeholder_matches_app(self):
        """展覽分頁的場館資訊標題：index.html 在資料載入前先換好的名稱要和 app.js 的 XTAB.venues 相同"""
        names = dict(re.findall(r"(\w+): \{ name: '[^']+', venues: '([^']+)', lead:", APP))
        script = re.search(r"var n = \{ expo: '([^']+)', art: '([^']+)' \}", INDEX)
        self.assertTrue(script, "#ven-h 後面要有換標題的小程式")
        self.assertEqual({"expo": script.group(1), "art": script.group(2)}, names)

    def test_open_buttons_container(self):
        """「哪天開放」放在場館資訊的標題與地圖之間，按下後的摘要用 aria-live 讀出；頁尾寫明國定假日的資料來源"""
        self.assertTrue(re.search(r'id="ven-sub".*?<div class="vopen" id="vopen" hidden>.*?id="ob-row".*?'
                                  r'<p class="ob-sum" id="ob-sum" aria-live="polite"></p>.*?<div id="vmap"></div>', INDEX, re.S))
        self.assertIn("https://data.gov.tw/dataset/14718", INDEX, "頁尾要寫明國定假日（辦公日曆表）的來源")

    def test_paid_venues_complete(self):
        """「自費場館」分頁的周邊場館卡片：所屬分頁、種類與查核日期都要有，連結只用 https"""
        loc_ids = {l["id"] for l in LOCATIONS}
        ids = [v["id"] for v in CONFIG["paidVenues"]]
        self.assertEqual(len(ids), len(set(ids)), "場館 id 不可重複")
        for v in CONFIG["paidVenues"]:
            with self.subTest(v["id"]):
                self.assertTrue(v["id"].startswith("paid-"))
                for key in ("name", "city", "address", "kindLabel"):
                    self.assertTrue(v.get(key), key)
                self.assertTrue(v["locations"] and set(v["locations"]) <= loc_ids, v["locations"])
                self.assertRegex(v["checked"], r"^\d{4}-\d{2}-\d{2}$")
                urls = [v.get("booking")] + [l["url"] for l in v.get("links", [])]
                for u in filter(None, urls):
                    self.assertTrue(u.startswith("https://"), u)

    def test_mrt_data_wellformed(self):
        """「場館資訊」位置示意圖用的捷運資料（tools/build_mrt.py 產生）：每站都在某條路線上、路線上的站都有座標、
        座標落在雙北範圍、相鄰兩站不會相距太遠（站名對錯或座標錯置時會被擋下）"""
        mrt = json.loads((DOCS / "assets" / "mrt.json").read_text(encoding="utf-8"))
        self.assertRegex(mrt["updated"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertTrue(mrt["sources"])
        for src in mrt["sources"]:
            self.assertTrue(src["url"].startswith("https://data.gov.tw/dataset/"), src)
        stations = mrt["stations"]
        for name, (lng, lat) in stations.items():
            with self.subTest(name):
                self.assertTrue(121.3 < lng < 121.7 and 24.9 < lat < 25.3, (lng, lat))
        on_lines: set[str] = set()
        for line in mrt["lines"]:
            with self.subTest(line["id"]):
                self.assertRegex(line["color"], r"^#[0-9A-Fa-f]{6}$")
                self.assertTrue(line["paths"])
                for path in line["paths"]:
                    self.assertGreaterEqual(len(path), 2)
                    self.assertFalse(set(path) - set(stations), set(path) - set(stations))
                    on_lines.update(path)
                    for a, b in zip(path, path[1:]):
                        dx = (stations[a][0] - stations[b][0]) * math.cos(math.radians(stations[a][1]))
                        km = math.hypot(dx, stations[a][1] - stations[b][1]) * 111.2
                        self.assertLess(km, 3.5, f"{a}→{b} 相距 {km:.1f} 公里")  # 最長的一段是江子翠→龍山寺（約 2.9 公里）
        self.assertEqual(on_lines, set(stations), "每個車站都要在某條路線上")

    def test_rail_data_wellformed(self):
        """「場館資訊」火車沿線用的車站資料（tools/build_rail.py 產生）：由北到南排列、相鄰兩站不會相距太遠；
        app.js 的主要車站（HUBS）都在資料裡，順序也和沿線相同"""
        rail = json.loads((DOCS / "assets" / "rail.json").read_text(encoding="utf-8"))
        self.assertRegex(rail["fetched"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertIn("https://data.gov.tw/dataset/33425", [src["url"] for src in rail["sources"]])
        line, stations = rail["line"], rail["stations"]
        self.assertEqual(len(line), len(set(line)))
        self.assertEqual(set(stations) - set(line), {"高鐵桃園"})
        for name, (lng, lat) in stations.items():
            with self.subTest(name):
                self.assertTrue(120.1 < lng < 121.8 and 22.6 < lat < 25.2, (lng, lat))
        for a, b in zip(line, line[1:]):
            dx = (stations[a][0] - stations[b][0]) * math.cos(math.radians(stations[a][1]))
            km = math.hypot(dx, stations[a][1] - stations[b][1]) * 111.2
            self.assertLess(km, 12, f"{a}→{b} 相距 {km:.1f} 公里")
        hubs = re.findall(r"(\S+): \d", re.search(r"const HUBS = \{(.*?)\};", APP).group(1))
        self.assertFalse(set(hubs) - set(stations), set(hubs) - set(stations))
        on_line = [h for h in hubs if h in line]
        self.assertEqual(on_line, sorted(on_line, key=line.index), "HUBS 要依沿線由北到南")

    def test_venue_map_container(self):
        """地圖容器在周邊場館的標題與場館卡片之間；地圖只讀自己的 assets/mrt.json 與 rail.json、不載入第三方地圖；資料來源寫在頁尾"""
        self.assertTrue(re.search(r'id="ven-h".*?<div id="vmap"></div>\s*<div id="venues"', INDEX, re.S), "#vmap 要在標題與 #venues 之間")
        for name in ("mrt", "rail"):
            self.assertIn(f"get('assets/{name}.json'", APP)
        for third_party in ("openstreetmap", "leaflet", "mapbox", "{z}/{x}/{y}"):
            self.assertNotIn(third_party, APP.lower(), "位置示意圖由 app.js 自己畫成 SVG，不使用第三方地圖或圖磚")
        for dataset in ("131734", "131326", "128428", "33425"):
            self.assertIn(f"https://data.gov.tw/dataset/{dataset}", INDEX, "頁尾要寫明捷運與火車站資料的來源")

    def test_strip_placeholder_matches_dot_limit(self):
        placeholder = re.search(r"var max = (\d+), n = max", INDEX)
        limit = re.search(r"const MAX = (\d+);", APP)
        self.assertTrue(placeholder and limit)
        self.assertIn("new Array(n + 1).join('<i class=\"dot\"></i>')", INDEX)
        self.assertIn("localStorage.getItem('daycare-strip')", INDEX)
        self.assertIn("const STRIP_DOTS = 'daycare-strip';", APP)
        self.assertEqual(int(placeholder.group(1)), int(limit.group(1)),
                         "空白日期格的圓點數要和 app.js 的 MAX 相同，佔位高度才會一樣")

    def test_expo_lead_placeholder_matches_app(self):
        tab = lambda k: re.search(k + r": \{ name: '([^']+)', venues: '[^']+', lead: '([^']+)', more: '([^']*)' \}", APP).groups()
        _, lead, more = tab("expo")
        cities = [c for c in re.findall(r"'([^']*)'", re.search(r"const CITIES = \[(.*?)\];", APP).group(1)) if c]
        self.assertIn(f'<p id="x-lead" class="x-lead"><span class="lg">{"、".join(cities)}的</span><span>{lead}</span><span class="lg">{more}</span>。</p>', INDEX,
                      "index.html 預先放好的展覽說明要和 app.js 的 CITIES、XTAB.expo 相同")
        name, lead, more = tab("art")
        for text in (f"getElementById('x-h').textContent = '{name}';", f"s[1].textContent = '{lead}';", f"s[2].textContent = '{more}';"):
            self.assertIn(text, INDEX, "index.html 預先換好的美術館標題與說明要和 app.js 的 XTAB.art 相同")

    def test_phone_layout(self):
        """手機版面：日期列在切換列下方，切到場館資訊時整塊收起，地圖不會被推到下面；報名提醒與近期休館可以收合，
        窄畫面在畫面出現前就收合，標題列寫出最近一次；地圖高度不超過看得到的畫面"""
        self.assertTrue(re.search(r'id="subs".*?</nav>.*?<section class="days ev-only" id="days".*?id="strip".*?id="we".*?id="favs".*?'
                                  r'</section>\s*<div class="wrap alerts" id="alerts">', INDEX, re.S), "日期列要在切換列與提醒之間")
        hidden = re.search(r"\[data-sub=venues\] :is\(([^)]*)\) \{ display: none; \}", STYLE).group(1)
        self.assertIn(".days", hidden, "場館資訊不顯示日期列")
        panels = re.findall(r'<details class="pd" open>\s*<summary><h2 id="[\w-]+">([^<]+)</h2><span class="pn" id="([^"]+)">', INDEX)
        self.assertEqual(panels, [("報名提醒", "rm-next"), ("近期休館", "cl-next")])
        narrow = re.search(r"const narrow = window\.matchMedia \? window\.matchMedia\('([^']+)'\)", APP).group(1)
        phone = re.search(r"const phone = window\.matchMedia \? window\.matchMedia\('([^']+)'\)", APP).group(1)
        self.assertIn(f"if (window.matchMedia && matchMedia('{narrow}').matches) document.querySelectorAll('.pd')", INDEX,
                      "收合面板的寬度要和 app.js 的 narrow 相同")
        for _, pid in panels:
            self.assertIn(f"$('#{pid}')", APP)
        # 手機用的短文字（.sm）與較寬畫面的文字（.lg）用同一個寬度切換，也和 app.js 的 phone 相同
        self.assertIn(f"@media {phone} {{ .lg {{ display: none !important; }} }}", STYLE)
        self.assertIn("@media (min-width: 601px) { .sm { display: none !important; } }", STYLE)
        draw = re.search(r"function renderVenueMap\(list, o\) \{(.*?)\n  \}", APP, re.S).group(1)
        self.assertIn("const vh = viewHeight();", draw, "地圖高度要依看得到的畫面高度決定")
        self.assertRegex(draw, r"const H = .*vh \* 0\.55")
        # 來源更新失敗的提醒：手機只佔一行，點開才列出來源；手機橫放時另外縮小頁首
        self.assertIn('<details class="alert sm"><summary>', APP)
        self.assertIn('<p class="alert lg" role="status">', APP)
        self.assertIn("@media (min-width: 601px) and (max-height: 480px) {", STYLE)

    def test_loading_text_stays_in_place(self):
        """「載入中…」放在清單與場館卡片外面，載入後隱藏：放在裡面的話，資料到位時會跟著移動，算成版面位移。
        窄畫面的欄位另外指定順序，載入中的文字要和清單同一個順序，不然會排到篩選條件上面"""
        for box, cls in (("list", "empty loading vload"), ("venues", "empty vload")):
            self.assertIn(f'<p class="{cls}">載入中…</p>', INDEX)
            self.assertRegex(INDEX, rf'<div id="{box}" class="{box}"></div>', f"#{box} 在資料載入前要是空的")
        self.assertIn(".ready .vload, .failed .vload { display: none; }", STYLE)
        self.assertRegex(STYLE, r"\.results-head,[^{}]*\.vload,[^{}]*\.list,[^{}]*\{ order: 3; \}")

    def test_open_day_keeps_date_input(self):
        """「其他日期」：選日期時只更新按鈕的狀態、不重畫日期欄位，手機的日期選擇器才不會一選就關閉"""
        bar = re.search(r"function renderOpenBar\(.*?\n  \}\n", APP, re.S).group(0)
        self.assertIn("if (row.dataset.days !== quick.join()) {", bar)
        self.assertEqual(bar.count('id="ob-date"'), 1)
        self.assertNotIn("bar.innerHTML", bar)

    def test_filter_labels_match_options(self):
        """「已隱藏圖書館活動」「也列出已截止／取消的場次」等標籤用的名稱，要和篩選條件裡的勾選項目相同，
        使用者看到標籤才找得到對應的選項"""
        for name, const in (("g", "GROUP_NAMES"), ("k", "KIND_NAMES")):
            names = dict(re.findall(r"(\w+): '([^']+)'", re.search(rf"const {const} = \{{(.*?)\}};", APP).group(1)))
            boxes = dict(re.findall(rf'<input type="checkbox" name="{name}" value="(\w+)"> ([^<]+)</label>', INDEX))
            self.assertTrue(names)
            self.assertEqual(names, boxes)

    def test_baby_facility_labels_match_scraper(self):
        """場館卡片的嬰幼兒設施：app.js 的 FAC 要和 scraper/facilities.py 的 KINDS 一致（種類、順序、名稱）；
        篩選按鈕放在「哪天開放」下方，按下後的摘要用 aria-live 讀出"""
        from scraper import facilities
        fac = re.findall(r"(\w+): '([^']+)'", re.search(r"const FAC = \{(.*?)\};", APP).group(1))
        self.assertEqual(fac, list(facilities.KINDS.items()))
        kinds = re.findall(r"'(\w+)'", re.search(r"const FAC_FILTER = \[(.*?)\];", APP).group(1))
        self.assertTrue(kinds and set(kinds) <= set(facilities.KINDS) - {"other"})
        self.assertTrue(re.search(r'id="ob-sum" aria-live="polite"></p>\s*<!--[^>]*-->\s*'
                                  r'<div class="ob-row ob-fac" id="ob-fac" role="group" aria-label="[^"]+" hidden></div>\s*'
                                  r'<p class="ob-sum" id="fac-sum" aria-live="polite"></p>', INDEX))
        self.assertIn("https://data.gov.tw/dataset/128668", INDEX, "頁尾要寫明臺北市哺集乳室資料的來源")
        self.assertIn("https://data.gov.tw/dataset/125055", INDEX, "頁尾要寫明新北市哺集乳室清冊的來源")

    def test_favourites_stay_on_device(self):
        """收藏只存在這台裝置：<head> 先寫好收藏數的小程式和 app.js 用同一個 localStorage 鍵；「只看收藏」不記住"""
        key = re.search(r"const FAV_STORE = '([^']+)';", APP).group(1)
        self.assertNotEqual(key, re.search(r"const STORE = '([^']+)';", APP).group(1))
        self.assertIn(f"localStorage.getItem('{key}')", INDEX)
        self.assertIn('<button type="button" class="we fv" id="favs" aria-pressed="false">', INDEX)
        keep = re.search(r"function saveState\(\) \{\s*const \{ ([^}]+) \} = S;", APP).group(1)
        self.assertIn("fav", [k.strip() for k in keep.split(",")], "「只看收藏」不存進篩選條件，下次打開回到一般列表")
        # 來源暫時缺漏（文化部親子展演常在清晨到中午暫不列出）時，不可以把查不到的收藏刪掉：只有使用者取消時才刪除
        self.assertEqual(APP.count("FAV.delete("), 1)
        toggle = re.search(r"function toggleFav\(id\) \{(.*?)\n  \}", APP, re.S).group(1)
        self.assertIn("FAV.delete(id)", toggle)

    def test_day_in_url_and_share_text(self):
        """網址的 ?day= 只記住「只看某天」：<head> 的小程式判斷分頁前要先去掉；分享的網址只用網站首頁，不帶地點"""
        self.assertIn("location.hash.slice(1).split('?')[0]", INDEX)
        self.assertIn("decodeURIComponent(location.hash.slice(1)).split('?')[0]", INDEX)
        self.assertIn("const SITE = location.origin + location.pathname;", APP)
        share = re.search(r"function shareText\(x\) \{(.*?)\n  \}", APP, re.S).group(1)
        self.assertNotIn("location.hash", share)
        self.assertNotIn("location.href", share)
        self.assertIn("${SITE}", share)
        self.assertIn('<p class="toast" id="toast" role="status" aria-live="polite"></p>', INDEX)
        # 行事曆：Android 開 Google 日曆（臺灣時間），其他裝置下載 .ics；LINE 用官方的分享網址
        self.assertIn("https://calendar.google.com/calendar/render?", APP)
        self.assertIn("ctz: 'Asia/Taipei'", APP)
        self.assertIn("https://line.me/R/share?text=", APP)
        self.assertIn("type: 'text/calendar;charset=utf-8'", APP)

    def test_share_preview_image(self):
        self.assertEqual(PAGE.meta.get("og:image"), "https://erich0793.github.io/daycare/assets/og.png")
        data = (DOCS / "assets" / "og.png").read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        width, height = struct.unpack(">II", data[16:24])
        self.assertEqual((width, height), (int(PAGE.meta["og:image:width"]), int(PAGE.meta["og:image:height"])))
        self.assertEqual((width, height), (1200, 630))
        self.assertLess(len(data), 300_000, "分享圖片太大，LINE 等通訊軟體可能不顯示")


if __name__ == "__main__":
    unittest.main()
