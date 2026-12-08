"""信誼好好生活廣場的課程與活動：臺北的信誼小太陽親子館，以及台中信誼親子書房。

  GET https://store.kimy.com.tw/Familysquare/course/list?p=N   課程列表（伺服器端 HTML，兩館共用）
  GET https://store.kimy.com.tw/Familysquare/course/<id>       課程詳情（含「地點」與「場次」表格）

課程標題或「地點」含設定檔 branches 的關鍵字（例如「台中」）時歸到該館，其餘歸 venueId。
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date

from .common import Fetcher, PRESCHOOL_MAX, infer_year, norm_time, squash, strip_tags, to_int, truncate

BASE = "https://store.kimy.com.tw"
VENUE_ID = "paid-hsinyi-sun"  # 設定檔沒有 venueId 時的預設（臺北小太陽親子館）


def parse_list(page: str) -> tuple[list[dict], int]:
    items = []
    for m in re.finditer(r'<li>\s*<div class="listA_imgbox">(.*?)</li>', page, re.S):
        block = m.group(1)
        link = re.search(r'href="(/Familysquare/course/(\d+))"', block)
        title = re.search(r'<div class="list_title">(.*?)</div>', block, re.S)
        if not link or not title:
            continue
        summary = re.search(r'<div class="listA_ct">(.*?)</div>', block, re.S)
        items.append({
            "courseId": link.group(2),
            "url": BASE + link.group(1),
            "title": squash(strip_tags(title.group(1))),
            "summary": squash(strip_tags(summary.group(1))) if summary else "",
        })
    pages = 1
    pm = re.search(r'class="pageBar_info">\s*(\d+)\s*/\s*(\d+)', page)
    if pm:
        pages = int(pm.group(2))
    return items, pages


def _header_value(label: str, page: str) -> str | None:
    m = re.search(r"<strong>" + label + r"</strong>\s*[：:](.*?)</li>", page, re.S)
    return squash(strip_tags(m.group(1))) if m else None


def parse_age(text: str | None) -> tuple[int | None, int | None, bool]:
    if not text:
        return None, None, False
    if "成人" in text and "歲" not in text:
        return None, None, True
    nums = re.findall(r"(\d+)\s*歲", text)
    if not nums:
        return None, None, False
    lo = int(nums[0]) * 12
    hi = int(nums[-1]) * 12 + 11 if len(nums) > 1 else None
    if hi is not None and hi > PRESCHOOL_MAX and lo < 72:
        hi = max(hi, PRESCHOOL_MAX)
    return lo, hi, False


def parse_detail(page: str, today: date) -> dict:
    age_raw = _header_value("適合年齡", page)
    target = _header_value("對象", page)
    place = _header_value("地點", page)
    fee_m = re.search(r'<span class="price1">([^<]*)</span>', page)
    fee_text = squash(fee_m.group(1)) if fee_m else None

    desc = None
    dm = re.search(r'<div class="CT3"[^>]*>(.*?)<div class="CT3_btn">', page, re.S)
    if dm:
        body = re.sub(r"<img[^>]*>", "", dm.group(1))
        desc = truncate(strip_tags(body), 600)

    sessions = []
    tm = re.search(r'<table[^>]*class="CT2_d"[^>]*>(.*?)</table>', page, re.S)
    if tm:
        for row in re.findall(r"<tr>(.*?)</tr>", tm.group(1), re.S):
            cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
            if len(cells) < 5 or "CT4_d_4" in row:
                continue
            name = squash(strip_tags(cells[0]))
            dmatch = re.search(r"(\d{1,2})/(\d{1,2})", strip_tags(cells[1]))
            if not dmatch:
                continue
            day = infer_year(int(dmatch.group(1)), int(dmatch.group(2)), today)
            action = squash(strip_tags(cells[6])) if len(cells) > 6 else ""
            rem_text = squash(strip_tags(cells[4]))
            code = re.search(r"AddToCart\('([^']+)'", row)
            sessions.append({
                "name": name,
                "date": day.isoformat() if day else None,
                "time": norm_time(strip_tags(cells[2])),
                "price": to_int(strip_tags(cells[3])),
                "remaining": 0 if "額滿" in rem_text else to_int(rem_text),
                "closed": "截止" in rem_text or "截止" in action,
                "action": action,
                "code": code.group(1) if code else None,
            })
    lo, hi, adult = parse_age(age_raw or target)
    return {"ageRaw": age_raw, "target": target, "place": place, "feeText": fee_text,
            "ageMin": lo, "ageMax": hi, "adultOnly": adult, "desc": desc, "sessions": sessions}


def plan_label(name: str) -> str:
    """'12/24(四)10:30入場券＋豆豆坐偶組' -> '入場券＋豆豆坐偶組'（無方案名稱時為「一般」）。"""
    rest = re.sub(r"^\s*\d{1,2}/\d{1,2}\s*(?:\([^)]*\)|（[^）]*）)?\s*(?:\d{1,2}[:：]\d{2})?\s*", "", name or "")
    return squash(rest) or "一般"


def _age_text(lo, hi, adult, raw):
    if adult:
        return "限成人"
    if raw:
        return raw.replace(" ", "").replace("~", "～")
    return None


def venue_for(title: str, place: str | None, cfg: dict) -> str:
    """課程歸屬的場館：標題或「地點」含某分館的關鍵字時歸該館（例如「台中場」「台中信誼親子書房」），其餘歸主館。"""
    text = f"{title} {place or ''}"
    for branch in cfg.get("branches") or []:
        if any(k in text for k in branch.get("keywords") or []):
            return branch["venueId"]
    return cfg.get("venueId") or VENUE_ID


def scrape(fx: Fetcher, cfg: dict, today: date, horizon: date, log) -> list[dict]:
    first, pages = parse_list(fx.request(cfg["courseListUrl"]))
    courses = list(first)
    for p in range(2, min(pages, cfg.get("maxPages", 4)) + 1):
        more, _ = parse_list(fx.request(f"{cfg['courseListUrl']}?p={p}"))
        courses.extend(more)
    exclude = cfg.get("excludeKeywords", [])
    events: list[dict] = []
    for c in courses:
        if any(k in c["title"] for k in exclude):
            continue
        d = parse_detail(fx.request(c["url"]), today)
        if any(k in (d["place"] or "") for k in exclude):
            continue
        venue_id = venue_for(c["title"], d["place"], cfg)
        groups: dict[tuple, list] = {}
        for s in d["sessions"]:
            if s["date"] and today.isoformat() <= s["date"] <= horizon.isoformat():
                groups.setdefault((s["date"], s["time"]), []).append(s)
        for (day, start), rows in sorted(groups.items()):
            prices = [r["price"] for r in rows if r["price"] is not None]
            rem = [r["remaining"] for r in rows if r["remaining"] is not None]
            remaining = sum(rem) if rem else None
            can_book = any("報名" in r["action"] for r in rows)
            if all(r["closed"] for r in rows):
                status, text = "closed", "報名截止"
            elif remaining == 0:
                status, text = "full", "額滿"
            elif can_book:
                status, text = "open", "報名中"
            else:
                status, text = "info", next((r["action"] for r in rows if r["action"]), None) or "詳見頁面"
            lo_p, hi_p = (min(prices), max(prices)) if prices else (None, None)
            fee_text = None
            if lo_p is not None:
                fee_text = f"NT${lo_p}" if lo_p == hi_p else f"NT${lo_p}–{hi_p}"
            plans = [plan_label(r["name"]) for r in rows] if len(rows) > 1 else []
            events.append({
                "id": f"hy-{c['courseId']}-{day}-{(start or '').replace(':', '')}",
                "source": "hsinyi",
                "venueId": venue_id,
                "kind": "course",
                "title": c["title"],
                "category": "信誼課程／活動",
                "date": day,
                "start": start,
                "end": None,
                "ageText": _age_text(d["ageMin"], d["ageMax"], d["adultOnly"], d["ageRaw"]),
                "ageMin": d["ageMin"],
                "ageMax": d["ageMax"],
                "adultOnly": d["adultOnly"],
                "fee": lo_p,
                "feeText": fee_text or (f"NT${d['feeText']}" if d["feeText"] else None),
                "capacity": None,
                "remaining": remaining,
                "status": status,
                "statusText": text,
                "regStart": None,
                "regEnd": None,
                "place": d["place"],
                "condition": ("方案：" + "、".join(plans)) if plans else (d["target"] and f"對象：{d['target']}"),
                "desc": d["desc"] or c["summary"] or None,
                "url": c["url"],
            })
    per_venue = Counter(e["venueId"] for e in events)
    log(f"  信誼：{len(courses)} 個課程/活動，{len(events)} 個近期場次"
        + (f"（{'、'.join(f'{v} {n}' for v, n in per_venue.items())}）" if per_venue else ""))
    return events
