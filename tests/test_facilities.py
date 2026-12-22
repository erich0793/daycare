"""嬰幼兒設施與 1 大 1 嬰票價（config/facilities.json → 場館的 fac 欄位）。"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from scraper import facilities

ROOT = Path(__file__).resolve().parent.parent
CFG = facilities.load(ROOT / "config" / "facilities.json")
SITES = json.loads((ROOT / "config" / "sites.json").read_text(encoding="utf-8"))

SOURCES = {
    "a": {"label": "來源甲", "url": "https://a.example/"},
    "b": {"label": "來源乙", "url": "https://b.example/"},
}


class ConfigTests(unittest.TestCase):
    def test_config_is_valid(self):
        self.assertEqual(facilities.problems(CFG), [])

    def test_only_official_sources(self):
        """來源只放政府機關、政府資料開放平臺與場館自己的官網，不放臉書分享連結或部落格。"""
        hosts = {s["url"].split("/")[2] for s in CFG["sources"].values()}
        allowed = {"welfare.gov.taipei", "data.gov.tw", "lovebaby.sw.ntpc.gov.tw", "toybank.ntpc.gov.tw",
                   "www.ncfm.gov.tw", "store.kimy.com.tw", "www.cksmh.gov.tw", "www.songshanculturalpark.org"}
        self.assertLessEqual(hosts, allowed)
        used = set()
        for entry in CFG["venues"].values():
            for it in entry["items"]:
                used.update(it["src"] if isinstance(it["src"], list) else [it["src"]])
            if "price" in entry:
                used.add(entry["price"]["src"])
        self.assertEqual(used, set(CFG["sources"]), "每個來源都有用到")

    def test_shared_rooms_are_labelled(self):
        """商場或同棟大樓的哺乳室，卡片標籤要註明，不能寫成館內設施。"""
        for vid, entry in CFG["venues"].items():
            for it in entry["items"]:
                if it["k"] == "nursing" and ("所在的" in it["t"] or "同一棟" in it["t"]):
                    self.assertRegex(it.get("c", ""), r"（(商場|同棟)）", vid)

    def test_paid_venue_ids_match_the_site_config(self):
        paid = {p["id"] for p in SITES["paidVenues"]}
        for vid in CFG["venues"]:
            if vid.startswith("paid-"):
                self.assertIn(vid, paid)

    def test_hsinyi_baby_price(self):
        """信誼小太陽：未滿 1 歲 1 大 1 嬰 NT$225（館方不建議入館），1–6 歲親子票 NT$250。"""
        price = CFG["venues"]["paid-hsinyi-sun"]["price"]
        rules = {(r.get("minMonths", 0), r.get("maxMonths")): r["price"] for r in price["rules"]}
        self.assertEqual(rules, {(0, 12): 225, (12, 84): 250})
        self.assertIn("不建議", price["rules"][0]["t"])


class CardTests(unittest.TestCase):
    def test_items_are_sorted_and_sources_indexed(self):
        cfg = {"sources": SOURCES, "venues": {"v1": {"name": "甲館", "checked": "2026-12-22", "items": [
            {"k": "parking", "t": "地下停車場", "src": "b"},
            {"k": "nursing", "c": "哺乳室（商場）", "t": "所在的商場 5 樓", "src": ["a", "b"]},
            {"k": "baby", "t": "0–2 歲區", "src": "a"},
        ]}}}
        venues = [{"id": "v1", "name": "甲館"}]
        self.assertEqual(facilities.attach(venues, cfg), [])
        fac = venues[0]["fac"]
        self.assertEqual([it["k"] for it in fac["items"]], ["nursing", "baby", "parking"])
        self.assertEqual(fac["sources"], [SOURCES["a"], SOURCES["b"]], "依排序後第一次出現的順序")
        self.assertEqual([it["src"] for it in fac["items"]], [[0, 1], [0], [1]])
        self.assertEqual(fac["items"][0]["c"], "哺乳室（商場）")
        self.assertNotIn("c", fac["items"][1])
        self.assertEqual(fac["checked"], "2026-12-22")

    def test_price_rules(self):
        cfg = {"sources": SOURCES, "venues": {"v1": {"name": "甲館", "checked": "2026-12-22", "items": [],
               "price": {"src": "b", "more": "多 1 位大人 NT$100。", "rules": [
                   {"maxMonths": 12, "price": 225, "t": "未滿 1 歲"},
                   {"minMonths": 12, "maxMonths": 84, "price": 250, "t": "1–6 歲"}]}}}}
        venues = [{"id": "v1", "name": "甲館"}]
        facilities.attach(venues, cfg)
        price = venues[0]["fac"]["price"]
        self.assertEqual(price["rules"], [{"price": 225, "t": "未滿 1 歲", "maxMonths": 12},
                                          {"price": 250, "t": "1–6 歲", "minMonths": 12, "maxMonths": 84}])
        self.assertEqual((price["src"], price["more"]), ([0], "多 1 位大人 NT$100。"))
        self.assertEqual(venues[0]["fac"]["items"], [])

    def test_name_fallback_missing_and_stale(self):
        cfg = {"sources": SOURCES, "venues": {
            "lb-old-id": {"name": "乙圖書館", "checked": "2026-12-22", "items": [{"k": "nursing", "t": "3 樓", "src": "a"}]},
            "gone": {"name": "丙館", "checked": "2026-12-22", "items": [{"k": "nursing", "t": "1 樓", "src": "a"}]},
        }}
        venues = [{"id": "lb-new-id", "name": "乙圖書館"}, {"id": "x", "name": "丁館", "fac": {"items": ["舊資料"]}}]
        self.assertEqual(facilities.attach(venues, cfg), ["丙館"])
        self.assertEqual(venues[0]["fac"]["items"][0]["t"], "3 樓", "代號對不上時用館名比對")
        self.assertNotIn("fac", venues[1], "設定檔拿掉的館不留舊資料")

    def test_problems(self):
        bad = {"sources": {"a": {"label": "", "url": "http://a.example/"}}, "venues": {
            "v1": {"name": "", "checked": "2026/12/22", "items": [{"k": "toilet", "t": "", "src": "zz"}],
                   "price": {"src": "zz", "rules": [{"price": 0, "t": "", "minMonths": 12, "maxMonths": 6}]}},
            "v2": {"name": "乙館", "checked": "2026-12-22", "items": []},
        }}
        msgs = "\n".join(facilities.problems(bad))
        for want in ["來源 a 沒有名稱", "不是 https", "v1 沒有館名", "查核日期格式不對", "不明的種類：toilet",
                     "沒有說明", "來源不明：zz", "票價來源不明", "不是正整數", "票價規則沒有說明", "月齡範圍不對",
                     "v2 沒有任何設施"]:
            self.assertIn(want, msgs)

    def test_missing_config_file(self):
        self.assertEqual(facilities.load(ROOT / "config" / "no-such-file.json"), {"sources": {}, "venues": {}})


if __name__ == "__main__":
    unittest.main()
