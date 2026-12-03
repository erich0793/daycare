"""Offline stand-in for scraper.common.Fetcher that serves the files in tests/fixtures."""
from __future__ import annotations

import json
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeFetcher:
    """Routes the URLs the scraper uses to fixture files.

    ``fail`` lists URL fragments that should raise, to simulate an outage of one source.
    """

    def __init__(self, *args, fail: tuple[str, ...] = (), **kwargs):
        self.fail = fail
        self.count = 0
        self.calls: list[str] = []

    def request(self, url: str, *, form=None, json_body=None, headers=None) -> str:
        self.count += 1
        self.calls.append(url)
        if any(f in url for f in self.fail):
            raise RuntimeError(f"simulated outage: {url}")
        # 臺北市
        if url.endswith("/ParentChildActivity_A_01"):
            return fixture("taipei_list.html") if (form or {}).get("pfid") == "1022" else ""
        if "/ParentChildActivityDetail/" in url:
            return fixture("taipei_detail.html")
        if url.endswith("/GetCalendarMonth"):
            return json.dumps([{"Text": "2026年12月", "Value": "202612"},
                               {"Text": "2026年11月", "Value": "202611"}])
        if url.endswith("/GetCalendarPicData"):
            if (form or {}).get("id") == "1020":
                return fixture("taipei_calendar.json")
            return json.dumps({"GetSettingResultModel": None, "GetBannerResultModels": []})
        # 新北市
        if url.endswith("/Org/GetCOrgAndImgList"):
            return fixture("ntpc_directory.json")
        if url.endswith("/Act/GetActList"):
            if (json_body or {}).get("orgid") == "Z0035":
                return fixture("ntpc_acts.json")
            return json.dumps({"state": 1, "data": {"eventlist": [], "closelist": [], "maxdate": None}})
        # 信誼
        if "/Familysquare/course/list" in url:
            return fixture("hsinyi_list.html") if "p=" not in url else ""
        if url.endswith("/Familysquare/course/2291"):
            return fixture("hsinyi_detail_open.html")
        if "/Familysquare/course/" in url:
            return fixture("hsinyi_detail_soldout.html")
        # 文化部
        if "cloud.culture.tw" in url:
            return fixture("culture.json")
        raise AssertionError(f"unexpected URL in test: {url}")

    def get_json(self, url: str, **kw):
        return json.loads(self.request(url, **kw))
