"""臺北市親子館（台北育兒網 welfare.gov.taipei）活動與月行事曆。

Endpoints (public, no login required):
  POST /Kids/ParentChild/ParentChildActivity_A_01   pfid=<館別>&cate=0   -> HTML 活動列表
  GET  /Kids/ParentChild/ParentChildActivityDetail/<id>?pfid=..&cate=0 -> HTML 活動詳情
  POST /Kids/ParentChild/GetCalendarMonth           pfid=<館別>          -> JSON 可選月份
  POST /Kids/ParentChild/GetCalendarPicData         id=<館別>&ActivityYM=YYYYMM -> JSON 行事曆圖片
"""
from __future__ import annotations

import html
import re
from datetime import date

from .common import (Fetcher, age_text, all_distances, norm_time, parse_taipei_age,
                     squash, strip_tags, to_int, truncate)

BASE = "https://welfare.gov.taipei"
LIST_URL = BASE + "/Kids/ParentChild/ParentChildActivity_A_01"
PAGE_URL = BASE + "/Kids/ParentChild/ParentChildActivity"
AJAX = {"X-Requested-With": "XMLHttpRequest", "Referer": PAGE_URL}

STATUS = {
    "我要報名": "open",
    "報名額滿": "full",
    "報名結束": "closed",
    "尚未開始報名": "upcoming",
}

_BLOCK_SPLIT = '<div class="p-gray mb-4 bgc-gray p-4">'
_GAP = r"(?:\s|&nbsp;)*"


def _field_div(label: str, block: str) -> str | None:
    m = re.search(label + r"\s*</div>" + _GAP + r"<div>([^<]*)</div>", block)
    return squash(m.group(1)) if m else None


def _field_span(label: str, block: str) -> str | None:
    m = re.search(label + r"</span>" + _GAP + r"<span>([^<]*)</span>", block)
    return squash(m.group(1)) if m else None


def parse_list(page: str, pfid: str) -> list[dict]:
    """Parse the activity-list HTML fragment into dicts."""
    items = []
    for block in page.split(_BLOCK_SPLIT)[1:]:
        title_m = re.search(r'<h5 class="title-pink">(.*?)</h5>', block, re.S)
        when = _field_div("活動日期", block)
        if not title_m or not when:
            continue
        dm = re.search(r"(\d{4})/(\d{1,2})/(\d{1,2})", when)
        if not dm:
            continue
        times = re.findall(r"\d{1,2}:\d{2}", when)
        reg = _field_div("報名日期", block) or ""
        rm = re.search(r"(\d{4})/(\d{1,2})/(\d{1,2})\s+(\d{1,2}:\d{2})\s*~\s*"
                       r"(\d{4})/(\d{1,2})/(\d{1,2})\s+(\d{1,2}:\d{2})", reg)
        href_m = re.search(r'href="(/Kids/ParentChild/ParentChildActivityDetail/(\d+)\?[^"]*)"', block)
        buttons = [squash(b) for b in re.findall(r"<button[^>]*>([^<]*)</button>", block)]
        status_text = next((b for b in reversed(buttons) if b and b != "詳情"), "")
        audience = _field_span("活動對象", block) or ""
        age = parse_taipei_age(audience)

        reg_start = reg_end = None
        if rm:
            y1, m1, d1, t1, y2, m2, d2, t2 = rm.groups()
            reg_start = f"{int(y1):04d}-{int(m1):02d}-{int(d1):02d}T{norm_time(t1)}"
            reg_end = f"{int(y2):04d}-{int(m2):02d}-{int(d2):02d}T{norm_time(t2)}"

        act_id = href_m.group(2) if href_m else None
        items.append({
            "id": f"tp-{act_id}" if act_id else None,
            "actId": act_id,
            "title": squash(html.unescape(title_m.group(1))),
            "date": f"{int(dm.group(1)):04d}-{int(dm.group(2)):02d}-{int(dm.group(3)):02d}",
            "start": norm_time(times[0]) if times else None,
            "end": norm_time(times[1]) if len(times) > 1 else None,
            "regStart": reg_start,
            "regEnd": reg_end,
            "capacity": to_int(_field_span("活動名額", block)),
            "ageRaw": audience,
            "ageMin": age["min"],
            "ageMax": age["max"],
            "adultOnly": age["adult"],
            "ageText": age_text(age["min"], age["max"], age["adult"]),
            "status": STATUS.get(status_text, "info"),
            "statusText": status_text or None,
            "url": BASE + html.unescape(href_m.group(1)) if href_m else f"{PAGE_URL}?pfid={pfid}",
            "pfid": pfid,
        })
    return items


def _detail_value(label: str, page: str) -> str | None:
    m = re.search(r'<div class="col-md-3 col-4">\s*' + label + r'\s*</div>\s*'
                  r'<div class="col-md-9 col-8">(.*?)</div>', page, re.S)
    return squash(strip_tags(m.group(1))) if m else None


def parse_detail(page: str) -> dict:
    intro = None
    m = re.search(r'class="[^"]*intro"[^>]*data-intro="([^"]*)"', page, re.S)
    if m:
        intro = strip_tags(html.unescape(m.group(1)))
    remaining = _detail_value("剩餘名額", page)
    return {
        "place": _detail_value("活動地點", page),
        "remaining": to_int(remaining),
        "condition": _detail_value("參加條件", page),
        "desc": truncate(intro, 700),
    }


def calendar_image_url(item: dict) -> str | None:
    """Turn a GetCalendarPicData banner record into an absolute URL (or None)."""
    name = (item.get("image_name") or "").strip()
    if name and ("\\" in name or "/" in name):
        path = name.replace("\\", "/")
        if not path.startswith("/"):
            path = "/" + path
        return BASE + path
    doc = (item.get("docName") or "").strip()
    if doc and doc.lower() != "null":
        return BASE + "/Kids/ParentChild/Download?download=" + doc
    return None


def fetch_calendars(fx: Fetcher, pfid: str, today: date) -> list[dict]:
    months = fx.get_json(BASE + "/Kids/ParentChild/GetCalendarMonth", form={"pfid": pfid}, headers=AJAX)
    current = today.year * 100 + today.month
    out = []
    for row in months or []:
        ym = str(row.get("Value") or "")
        if not ym.isdigit() or int(ym) < current:
            continue
        data = fx.get_json(BASE + "/Kids/ParentChild/GetCalendarPicData",
                           form={"id": pfid, "ActivityYM": ym}, headers=AJAX)
        for banner in (data or {}).get("GetBannerResultModels") or []:
            url = calendar_image_url(banner)
            if url:
                out.append({
                    "month": f"{ym[:4]}-{ym[4:]}",
                    "url": url,
                    "title": squash(banner.get("image_description")) or f"{int(ym[4:])}月活動行事曆",
                })
    out.sort(key=lambda c: c["month"])
    return out


def build_venue(cfg_venue: dict, cfg: dict, locations: list[dict]) -> dict:
    pfid = cfg_venue["pfid"]
    days = "、".join(f"{d}日" for d in cfg_venue["regDays"])
    return {
        "id": f"tp-{pfid}",
        "source": "taipei",
        "type": "public",
        "name": cfg_venue["name"],
        "city": "臺北市",
        "address": cfg_venue["address"],
        "phone": cfg_venue["phone"],
        "lat": cfg_venue["lat"],
        "lng": cfg_venue["lng"],
        "approx": True,
        "hours": cfg["hours"],
        "fee": cfg["fee"],
        "regRule": f"活動報名：每月{days} {cfg['regTime']} 開放（{cfg['calendarRule']}）",
        "regSchedule": [
            {"days": [15], "time": "", "label": "公告下月活動行事曆"},
            {"days": cfg_venue["regDays"], "time": cfg["regTime"], "label": "活動報名開放"},
        ],
        "booking": f"{PAGE_URL}?pfid={pfid}",  # 直接選好該館的活動報名列表
        "links": [],
        "calendars": [],
        "closures": [],
        "distances": all_distances(locations, cfg_venue["lat"], cfg_venue["lng"]),
    }


def scrape(fx: Fetcher, venues: list[dict], today: date, horizon: date, log) -> tuple[list, dict]:
    """Return (events, calendars_by_venue_id)."""
    events: list[dict] = []
    calendars: dict[str, list] = {}
    for v in venues:
        pfid = v["id"].split("-", 1)[1]
        page = fx.request(LIST_URL, form={"pfid": pfid, "cate": "0"}, headers=AJAX)
        items = [it for it in parse_list(page, pfid) if today.isoformat() <= it["date"] <= horizon.isoformat()]
        log(f"  臺北 {v['name']}: {len(items)} 筆活動")
        for it in items:
            detail = {}
            if it["actId"] and it["status"] != "closed":
                try:
                    detail = parse_detail(fx.request(it["url"]))
                except Exception as exc:  # detail is optional
                    log(f"    ! 詳情失敗 {it['url']}: {exc}")
            events.append({
                "id": it["id"] or f"tp-{pfid}-{it['date']}-{it['start']}-{it['title']}",
                "source": "taipei",
                "venueId": v["id"],
                "kind": "activity",
                "title": it["title"],
                "category": None,
                "date": it["date"],
                "start": it["start"],
                "end": it["end"],
                "ageText": it["ageText"],
                "ageMin": it["ageMin"],
                "ageMax": it["ageMax"],
                "adultOnly": it["adultOnly"],
                "fee": 0,
                "feeText": "免費",
                "capacity": it["capacity"],
                "remaining": detail.get("remaining"),
                "status": it["status"],
                "statusText": it["statusText"],
                "regStart": it["regStart"],
                "regEnd": it["regEnd"],
                "place": detail.get("place"),
                "condition": detail.get("condition"),
                "desc": detail.get("desc"),
                "url": it["url"],
            })
        try:
            calendars[v["id"]] = fetch_calendars(fx, pfid, today)
        except Exception as exc:
            log(f"    ! 行事曆失敗 {v['name']}: {exc}")
    return events, calendars
