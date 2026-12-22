"""Offline stand-in for scraper.common.Fetcher that serves the files in tests/fixtures."""
from __future__ import annotations

import json
import re
import urllib.parse
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures"
# 有介紹頁樣本的展覽（其餘展覽的介紹頁模擬為讀不到內容）
HUASHAN_DETAIL = urllib.parse.quote("家扶基金會家庭寄養安置服務45週年特展", safe="")
SONGSHAN_DETAIL = "0615ab13-a65d-4c72-974b-5b378a184a8d"
TCAM_DETAIL = urllib.parse.quote("角落任務-play-space-plug-in", safe="-")
TNAM_DETAIL = "/exhibition/detail/718"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeFetcher:
    """Routes the URLs the scraper uses to fixture files.

    ``fail`` lists URL fragments that should raise, to simulate an outage of one source.
    ``replace`` maps URL fragments to the body to serve instead, e.g. an incomplete response.
    """

    def __init__(self, *args, fail: tuple[str, ...] = (), replace: dict[str, str] | None = None, **kwargs):
        self.fail = fail
        self.replace = replace or {}
        self.count = 0
        self.calls: list[str] = []

    def request(self, url: str, *, form=None, json_body=None, headers=None) -> str:
        self.count += 1
        self.calls.append(url)
        if any(f in url for f in self.fail):
            raise RuntimeError(f"simulated outage: {url}")
        for fragment, body in self.replace.items():
            if fragment in url:
                return body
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
        if url.endswith("/FriendlyChild/FriendlyChildcareAboutUs"):  # 育兒友善園
            return fixture("friendly.html")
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
        # 文化部：親子類（4）供活動與展覽共用；展覽類（6）、其他類（15）只供展覽
        if "cloud.culture.tw" in url:
            category = (re.search(r"[?&]category=(\w+)", url) or [None, None])[1]
            return {"4": lambda: fixture("culture.json"),
                    "6": lambda: fixture("expo_culture.json"),
                    "15": lambda: fixture("expo_culture_other.json")}.get(category, lambda: "[]")()
        # 展館官網
        if "www.tfam.museum/ashx/Exhibition.ashx" in url:
            if (json_body or {}).get("Type") == "1":
                return fixture("expo_tfam.json")
            return json.dumps({"Method": "GetEx", "Status": "1", "Data": []})
        if "ntcart.museum/exhibition.aspx" in url:
            return fixture("expo_ntcam.json")
        if "juming.org.tw" in url:
            return fixture("expo_juming.html")
        if "www.huashan1914.com/exhibition?" in url:
            return fixture("expo_huashan_list.html")
        if "www.huashan1914.com/exhibition/" in url:
            if HUASHAN_DETAIL in url:
                return fixture("expo_huashan_detail.html")
            return "<html><body>改版中</body></html>"  # 介紹頁讀不到：只影響該檔展覽的介紹
        if "www.songshanculturalpark.org/exhibition/activity/" in url:
            if SONGSHAN_DETAIL in url:
                return fixture("expo_songshan_detail.html")
            return "<html><body></body></html>"
        if "www.songshanculturalpark.org/exhibition" in url:
            return fixture("expo_songshan_list.html")
        if "www.cksmh.gov.tw" in url:
            return fixture("expo_cksmh.html")
        if "www.ntsec.gov.tw" in url:
            return fixture("expo_ntsec.html")
        # 桃園、臺中、臺南的展館官網
        if "tmofa.tycg.gov.tw" in url:
            return fixture("expo_tmofa.html")
        if "www.ntmofa.gov.tw" in url:
            return fixture("expo_ntmofa_current.html" if "n=1462" in url else "expo_ntmofa_upcoming.html")
        if "www.tcam.museum/wp-json/api/exhibition-post?" in url:
            return fixture("expo_tcam_current.json" if "sort=current" in url else "expo_tcam_upcoming.json")
        if "www.tcam.museum/wp-json/api/exhibition/" in url:
            if url.endswith(TCAM_DETAIL):
                return fixture("expo_tcam_detail.json")
            return json.dumps({"status": 200, "data": {"pageData": {"info_data": {"categories": []},
                                                                    "exhibition_content": {"article_builder": []}}}})
        if "www.nmns.edu.tw" in url:
            return fixture("expo_nmns.html")
        if "www.tnam.museum/exhibition/detail/" in url:
            return fixture("expo_tnam_detail.html") if url.endswith(TNAM_DETAIL) else "<html><body></body></html>"
        if "www.tnam.museum/exhibition/current?page=2" in url:
            return fixture("expo_tnam_current_2.html")
        if url.endswith("www.tnam.museum/exhibition/current"):
            return fixture("expo_tnam_current.html")
        if url.endswith("www.tnam.museum/exhibition/upcoming"):
            return fixture("expo_tnam_upcoming.html")
        if "www.nmth.gov.tw" in url:
            return fixture("expo_nmth.html")
        # 臺中市親子館名冊（臺中市政府資料開放平台）
        if "newdatacenter.taichung.gov.tw" in url:
            return fixture("tc_venues.json")
        # 新北市立圖書館
        if "www.library.ntpc.gov.tw/branch/libraryBranch/gmap/" in url:
            return fixture("lib_ntpc_branches.html")
        if url.endswith("atpass.ntpclib.gov.tw/activities/8e109e8bb57a4b44b21e31c34db87dba"):
            name = f"lib_atpass_{(form or {}).get('searchTownshipdist', '').lower()}_{(form or {}).get('page')}.html"
            if (FIXTURES / name).exists():
                return fixture(name)
            return "<html><body><div class=\"paging\"><p>總共 1 頁，0 筆資料</p></div></body></html>"
        if "atpass.ntpclib.gov.tw/activities/detail" in url:
            if "cntId=b3e84d95c14d4653867c851ecd7bf6e4" in url:
                return fixture("lib_atpass_detail.html")
            return "<html><body><p>本活動資料維護中</p></body></html>"  # 讀不到詳情：只用列表上的資訊
        if url.endswith("www.library.ntpc.gov.tw/multiplehtml/ActvInfo"):
            return fixture("lib_ntpc_posts.html") if (form or {}).get("categoryCode") == "006" else ""
        if "www.library.ntpc.gov.tw/singlehtml/ActvInfo?cntId=" in url:
            return fixture(f"lib_post_{url.rsplit('=', 1)[1]}.html")  # 沒有樣本的公告不應被讀取
        # 國家兒童未來館籌備處：活動列表、參觀資訊；有樣本的公告回傳樣本，其餘公告模擬為沒有活動資訊的內文
        if url.startswith("https://www.ncfm.gov.tw/News.aspx?n=8024&sms=15745&_CSN=452"):
            return fixture("ncfm_list.html")
        if url.startswith("https://www.ncfm.gov.tw/cp.aspx?n=9003"):
            return fixture("ncfm_visit.html")
        if url.startswith("https://www.ncfm.gov.tw/News_Content.aspx?n=8024&s="):
            name = f"ncfm_{url.rsplit('=', 1)[1]}.html"
            if (FIXTURES / name).exists():
                return fixture(name)
            return '<html><body><div class="essay"><p>相關說明請見附件。</p></div></body></html>'
        # 新北市玩具銀行（玩聚窩）：玩聚窩專區內容、活動報報第 1 頁
        if url == "https://toybank.ntpc.gov.tw/toybank/model/model_playground.php":
            return fixture("toybank_playground.json")
        if url == "https://toybank.ntpc.gov.tw/toybank/model/model_event.php":
            if (json_body or {}).get("action") == "list" and (json_body or {}).get("p") == 1:
                return fixture("toybank_events.json")
            return json.dumps({"status": 1, "result": []})
        # 新板藝廊（新北市文化局）：當期展覽、展演訊息與內文頁
        if "www.culture.ntpc.gov.tw/newtaipeigallery/xceventsnews?xsmsid=0M196515472283063557" in url:
            return fixture("expo_xinban_list.html")
        if "www.culture.ntpc.gov.tw/newtaipeigallery/xceventsnews?xsmsid=0H341609922922237852" in url:
            return fixture("expo_xinban_notices.html")
        if "www.culture.ntpc.gov.tw/newtaipeigallery/xceventsnews/cont?" in url:
            if url.endswith("sid=0Q321492691548018933"):
                return fixture("expo_xinban_detail.html")
            if url.endswith("sid=0Q259537004679660023"):
                return fixture("expo_xinban_preview.html")
            raise AssertionError(f"only 展覽資訊 announcements should be read: {url}")
        # 政府行政機關辦公日曆表（新北市資料開放平台，依日期分頁；樣本只有一頁）
        if "data.ntpc.gov.tw/api/datasets/308DCD75-6434-45BC-A95F-584DA4FED251/json" in url:
            return fixture("holidays.json") if "page=0&" in url else "[]"
        # 臺北市立圖書館
        if "data.taipei/api/dataset/43772803-6504-469c-894d-35904342a53b/" in url:
            return fixture("lib_tpml_branches.csv")
        if "tpml.gov.taipei/cp.aspx?n=F4BBE17D3087D721" in url:
            return fixture("lib_tpml_monthly.html")
        raise AssertionError(f"unexpected URL in test: {url}")

    def get_json(self, url: str, **kw):
        return json.loads(self.request(url, **kw))
