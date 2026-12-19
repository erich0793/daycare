"""新北市親子館（新北育兒資訊網 lovebaby.sw.ntpc.gov.tw）。

Endpoints (public JSON API used by the site's own front end):
  GET  /webapi/Org/GetCOrgAndImgList  -> 全部親子館（含座標、地址、開放時間、粉專）
  POST /webapi/Act/GetActList         -> 指定親子館的活動 {eventlist, closelist, maxdate}
"""
from __future__ import annotations

from datetime import date, timedelta

from .common import Fetcher, age_text, all_distances, nearby, squash

BASE = "https://lovebaby.sw.ntpc.gov.tw"
API = BASE + "/webapi"
SPACE_SUBTYPES = {"08"}  # 官網分類「親子自由探索活動」；其他 subtype 為「主題活動」
# malewith = "1" 是官網圖例的「男性幸福陪伴場（鼓勵男性家長陪同）」：鼓勵爸爸參加，不是只限男性家長
MALE_TAG = "男性幸福陪伴場（鼓勵男性家長陪同）"


def course_page(distno: str, orgid: str) -> str:
    # 官網是 hash 路由（/#/…）；少了 # 只會開到首頁。活動詳情是頁內彈窗，沒有個別網址，
    # 所以這是能連到最細的一層：該館的課程報名頁
    return f"{BASE}/#/course-signupcourse/{distno}/{orgid}"


def fetch_directory(fx: Fetcher) -> list[dict]:
    data = fx.get_json(API + "/Org/GetCOrgAndImgList", headers={"Accept": "application/json"})
    if not isinstance(data, dict) or data.get("state") != 1:
        raise RuntimeError(f"unexpected directory response: {str(data)[:200]}")
    return data.get("data") or []


def venue_hours(openhour: str | None, default: str) -> str:
    """Keep only the 親子館 part of 'openhour'.

    The field often describes the co-located 托嬰中心 (e.g. '托嬰中心7:30-18:30 親子館週二至週日…');
    when it does not mention 親子館 at all it is the nursery's hours, so the generic text is used.
    """
    text = squash(openhour)
    i = text.find("親子館")
    if i < 0:
        return default
    part = text[i + 3:].lstrip("：: ").strip()
    return part or default


def build_venue(org: dict, cfg: dict, locations: list[dict]) -> dict | None:
    try:
        lat, lng = float(org["latitude"]), float(org["longitude"])
    except (KeyError, TypeError, ValueError):
        return None
    short = squash(org.get("orgshort"))
    district = squash(org.get("distdesc"))
    links = []
    if org.get("fblink"):
        links.append({"label": "Facebook 粉專", "url": org["fblink"].strip()})
    return {
        "id": f"nt-{org['orgid']}",
        "source": "ntpc",
        "type": "public",
        "name": f"{short}親子館",
        "orgName": squash(org.get("orgname")),
        "city": "新北市",
        "address": f"新北市{district}{squash(org.get('addr'))}",
        "phone": squash(org.get("cmethod")),
        "lat": lat,
        "lng": lng,
        "approx": False,
        "hours": venue_hours(org.get("openhour"), cfg["hours"]),
        "fee": cfg["fee"],
        "regRule": cfg["calendarRule"],
        "regSchedule": [
            {"days": [1], "time": cfg["regTime"], "label": "公告下月活動行事曆"},
            {"days": [cfg["regDay"]], "time": cfg["regTime"], "label": "下月活動報名開放"},
        ],
        "booking": course_page(org.get("distno", ""), org["orgid"]),
        "links": links,
        "calendars": [],
        "closures": [],
        "distances": all_distances(locations, lat, lng),
        "orgid": org["orgid"],
        "distno": org.get("distno", ""),
    }


def select_venues(directory: list[dict], cfg: dict, locations: list[dict]) -> list[dict]:
    out = []
    for org in directory:
        v = build_venue(org, cfg, locations)
        if v and nearby(locations, v["lat"], v["lng"]):
            out.append(v)
    out.sort(key=lambda v: v["orgid"])  # 依館別代碼，不依遠近：公開的更新紀錄依這個順序列出各館
    return out


def _search_body(orgid: str, distno: str) -> dict:
    return {
        "orgid": orgid, "distno": distno, "subtype": "", "feeflag": "",
        "ages": [False] * 7, "subtypes": [False] * 9, "opensign_date": "",
        "malewith": False, "flash": False, "actdesc": "",
    }


def registration_open(event_day: date, reg_day: int, reg_time: str) -> str:
    first = event_day.replace(day=1)
    prev = first - timedelta(days=1)
    return f"{prev.year:04d}-{prev.month:02d}-{reg_day:02d}T{reg_time}"


def map_event(e: dict, venue: dict, cfg: dict) -> dict:
    subtype = e.get("subtype") or ""
    sub_desc = squash(e.get("subtypedesc"))
    kind = "space" if subtype in SPACE_SUBTYPES or "空間" in sub_desc else "activity"
    cap = e.get("numup") or None
    enrolled = e.get("enrollnum")
    remaining = max(cap - enrolled, 0) if (cap and isinstance(enrolled, int)) else None  # 候補者會讓報名數超過名額
    act, onsite, signup = str(e.get("actstatus")), str(e.get("registonsite")), str(e.get("signup"))
    reg_start = None
    url = None  # 前端改用場館的報名頁（venue.booking），省下每筆重複的網址
    if act == "2":
        status, text = "cancelled", "活動取消"
    elif act == "4":
        status, text = "closed", "報名結束"
    elif act == "3":
        status, text = "closed", "報名截止"
    elif onsite == "1":
        status, text = "onsite", "現場報名"
    elif onsite == "2":
        status, text = "phone", "電話預約"
    elif onsite == "3":  # 官網顯示「前往活動報名」，連到館方另外提供的報名網址
        status, text = "info", "外部報名"
        url = squash(e.get("extra_link")) or None
    elif signup == "1":
        if remaining is not None and remaining <= 0:
            # 與官網相同：正取額滿後，備取剩餘 = 正取 + 備取 − 已報名；備取也滿才是真正額滿
            waitlist_left = max(cap + (e.get("numbk") or 0) - enrolled, 0)
            status, text = "full", "額滿（可候補）" if waitlist_left > 0 else "額滿"
        else:
            status, text = "open", "報名中"
    else:
        status, text = "upcoming", "尚未開放報名"
        reg_start = registration_open(date.fromisoformat(e["actdate"]), cfg["regDay"], cfg["regTime"])

    fee = e.get("feeamt") or 0
    speaker = squash(e.get("speaker"))
    title = squash(e.get("eventdesc")) or squash(e.get("actdesc")) or sub_desc
    lo, hi = e.get("agestart"), e.get("ageend")
    place = squash(e.get("actplace")) or None
    return {
        "id": f"nt-{e.get('actid')}-{e['actdate']}-{(e.get('stime') or '').replace(':', '')}",
        "source": "ntpc",
        "venueId": venue["id"],
        "kind": kind,
        "title": title,
        "category": sub_desc or None,
        "date": e["actdate"],
        "start": e.get("stime") or None,
        "end": e.get("etime") or None,
        "ageText": age_text(lo, hi),
        "ageMin": lo,
        "ageMax": hi,
        "adultOnly": False,
        "fee": fee,
        "feeText": "免費" if not fee else f"NT${fee}",
        "capacity": cap,
        "remaining": remaining,
        "status": status,
        "statusText": text,
        "regStart": reg_start,
        "regEnd": None,
        "place": place if place != venue["name"] else None,
        "speaker": None if speaker in ("", "無") else speaker,
        "condition": MALE_TAG if str(e.get("malewith")) == "1" and "男性" not in sub_desc else None,
        "desc": None,
        "url": url,
    }


def scrape(fx: Fetcher, venues: list[dict], cfg: dict, today: date, horizon: date,
           space_horizon: date, log) -> list[dict]:
    events: list[dict] = []
    for v in venues:
        data = fx.get_json(API + "/Act/GetActList", json_body=_search_body(v["orgid"], v["distno"]))
        if not isinstance(data, dict) or data.get("state") != 1:
            raise RuntimeError(f"{v['name']}: unexpected response {str(data)[:200]}")
        payload = data.get("data") or {}
        count = 0
        for e in payload.get("eventlist") or []:
            day = e.get("actdate") or ""
            if not (today.isoformat() <= day <= horizon.isoformat()):
                continue
            ev = map_event(e, v, cfg)
            if ev["kind"] == "space" and day > space_horizon.isoformat():
                continue
            events.append(ev)
            count += 1
        closures = []
        for c in payload.get("closelist") or []:
            if c.get("orgid") not in ("all", v["orgid"]):
                continue
            day = c.get("closedate") or ""
            if day < today.isoformat():
                continue
            label = squash(c.get("datenamedesc")) or "休館"
            part = squash(c.get("datetypedesc"))
            closures.append({"date": day, "text": label if part in ("", "整天") else f"{label}（{part}）"})
        v["closures"] = sorted(closures, key=lambda c: c["date"])
        log(f"  新北 {v['name']}: {count} 筆（含空間時段）")
    return events
