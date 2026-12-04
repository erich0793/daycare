"""公共圖書館的兒童、親子活動與親職講座。

* 新北市立圖書館：「活動報名網」（結構化場次、名額與報名起訖）＋各分館「說故事」公告（自由參加的
  故事屋等，公告是自由格式文字，只收錄能明確辨識日期與時間的場次）。
* 臺北市立圖書館：「每月藝文活動表」（說故事、親子讀書會、講座、影片欣賞），分館座標取自臺北市
  資料大平臺。

只收錄距離各地點 radiusKm 內的分館，分館本身以 type=library 的場館呈現。
"""
from __future__ import annotations

import calendar
import csv
import hashlib
import io
import re
from datetime import date, datetime, timedelta

from .common import Fetcher, age_text, infer_year, nearby, squash, strip_tags, truncate

# ---------------------------------------------------------------- 分類

KID = re.compile(r"親子|兒童|幼兒|嬰幼|寶寶|baby|繪本|說故事|故事屋|故事時間|故事列車|聽故事|童書|童樂|"
                 r"小朋友|孩子|小小|國小|學齡|幼稚園|幼兒園|\d+\s*[-~～至]\s*\d+\s*歲", re.I)
PARENT = re.compile(r"親職|教養|家長講座")
NOT_KID = re.compile(r"樂齡|銀髮|長青|長者|成人")
FREE = re.compile(r"自由參加|自由入場|免費入場|[無毋免]須?需?(?:事先)?報名|不[用須需](?:事先)?報名|免報名")
PHONE_REG = re.compile(r"電話報名|臨櫃報名|電話、臨櫃|臨櫃或電話")
ONSITE_REG = re.compile(r"現場報名")
NEEDS_FEE = re.compile(r"材料費|酌收|費用\s*\d|\d+\s*元")
STOP = re.compile(r"暫停|停課|停辦|取消|停止|休館|延期|改期|順延|閉館")
SKIP_CELL = re.compile(r"報名|截止|公告|發布|發佈|更新|錄取|抽籤|點閱")
NOT_EVENT_TITLE = re.compile(r"嘉年華|閱讀節|書展|閉館|服務據點|徵選|招募|志工")

_FW = str.maketrans("０１２３４５６７８９：～－／（）　—–", "0123456789:~-/() --")
WEEKDAYS = "一二三四五六日"


def norm(text: str | None) -> str:
    """全形數字與標點轉半形、空白壓成一格。"""
    return re.sub(r"\s+", " ", (text or "").translate(_FW).replace("\xa0", " ")).strip()


def classify(text: str) -> str | None:
    """'kid'（兒童、親子）、'parent'（親職講座）或 None（不收錄）。開頭的【館別】不列入判斷。"""
    t = re.sub(r"^\s*【[^】]*】", "", text or "")
    if NOT_KID.search(t):
        return None
    if PARENT.search(t):
        return "parent"
    if KID.search(t):
        return "kid"
    return None


def age_range(text: str) -> tuple[int | None, int | None]:
    """'0-3歲' -> (0, 47)；'6-18個月' -> (6, 18)；'3歲以下' -> (0, 47)。單位為月。"""
    t = norm(text)
    m = re.search(r"(\d{1,2})\s*(?:個月)?\s*[-~至到]\s*(\d{1,2})\s*個月", t)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.search(r"(\d{1,2})\s*(?:歲)?\s*[-~至到]\s*(\d{1,2})\s*歲", t)
    if m and int(m.group(1)) <= int(m.group(2)) <= 12:
        return int(m.group(1)) * 12, int(m.group(2)) * 12 + 11
    m = re.search(r"(\d{1,2})\s*歲以下", t)
    if m:
        return 0, int(m.group(1)) * 12 + 11
    return None, None


def _id(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:8]


# ---------------------------------------------------------------- 日期與時間

_HM = r"(\d{1,2})\s*:\s*(\d{2})"
_TIME = re.compile(r"(上午|早上|中午|下午|晚上)?\s*" + _HM +
                   r"(?:\s*(?:-|~|至|到)+\s*(上午|早上|中午|下午|晚上)?\s*" + _HM + r")?")


def _hm(prefix: str | None, h: str, m: str) -> str | None:
    hh, mm = int(h), int(m)
    if prefix in ("下午", "晚上") and hh < 12:
        hh += 12
    if hh > 23 or mm > 59:
        return None
    return f"{hh:02d}:{mm:02d}"


def find_times(text: str) -> list[tuple[str, str | None]]:
    """'下午2:00-4:00' -> [('14:00', '16:00')]；'14:00起' -> [('14:00', None)]。"""
    out = []
    for m in _TIME.finditer(norm(text)):
        start = _hm(m.group(1), m.group(2), m.group(3))
        end = _hm(m.group(4) or m.group(1), m.group(5), m.group(6)) if m.group(5) else None
        if not start or (end and end <= start):
            end = None
        if start:
            out.append((start, end))
    return out


_WD = r"(?:\s*\(\s*(?:星期|週|周)?\s*([一二三四五六日天])\s*\))?"
_D_ROC = re.compile(r"(?<![\d.])(1\d{2})\.(\d{1,2})\.(\d{1,2})(?![\d.])" + _WD)
_D_CN = re.compile(r"(?:(\d{3,4})\s*年\s*)?(\d{1,2})\s*月\s*(\d{1,2})\s*日" + _WD)
_D_SLASH = re.compile(r"(?<![\d/.])(\d{1,2})/(\d{1,2})(?![\d/])" + _WD)


def _year(text: str | None) -> int | None:
    if not text:
        return None
    y = int(text)
    return y + 1911 if y < 1000 else y


def _weekday_ok(d: date, wd: str | None) -> bool:
    return not wd or WEEKDAYS[d.weekday()] == wd.replace("天", "日")


def find_dates(text: str, year: int | None, ref: date) -> list[date]:
    """文字中的日期。有年份就照用，沒有則用 year（公告標題的年份），再沒有就取最接近 ref 的年份。
    標示的星期與日期不符時視為誤判而捨棄。"""
    t = norm(text)
    found: list[tuple[int, date]] = []
    spans: list[tuple[int, int]] = []

    def add(m, y, mo, d, wd):
        if any(a < m.end() and m.start() < b for a, b in spans):
            return
        try:
            day = date(y, mo, d) if y else infer_year(mo, d, ref)
        except ValueError:
            return
        if day and _weekday_ok(day, wd):
            found.append((m.start(), day))
            spans.append((m.start(), m.end()))

    for m in _D_ROC.finditer(t):
        add(m, _year(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4))
    for m in _D_CN.finditer(t):
        add(m, _year(m.group(1)) or year, int(m.group(2)), int(m.group(3)), m.group(4))
    for m in _D_SLASH.finditer(t):
        if 1 <= int(m.group(1)) <= 12:
            add(m, year, int(m.group(1)), int(m.group(2)), m.group(3))
    found.sort()
    out: list[date] = []
    for _, d in found:
        if d not in out:
            out.append(d)
    return out


def strip_dates(text: str) -> str:
    t = norm(text)
    for rx in (_D_ROC, _D_CN, _D_SLASH, _TIME):
        t = rx.sub(" ", t)
    return t


def title_period(title: str) -> tuple[int | None, set[int] | None]:
    """公告標題提到的年份與月份：'115年10-12月' -> (2026, {10, 11, 12})；'115年度' -> (2026, None)。"""
    t = norm(title)
    m = _D_ROC.search(t)
    if m:
        return _year(m.group(1)), {int(m.group(2))}
    m = re.search(r"(\d{3,4})\s*年(?:度)?\s*(?:(\d{1,2})\s*月?\s*(?:[-~至到]\s*(\d{1,2})\s*月)?)?", t)
    if not m:
        return None, None
    year = _year(m.group(1))
    if not m.group(2):
        return year, None
    lo = int(m.group(2))
    hi = int(m.group(3)) if m.group(3) else lo
    if not (1 <= lo <= 12 and 1 <= hi <= 12):
        return year, None
    return year, set(range(lo, hi + 1)) if lo <= hi else {lo}


def relevant_post(title: str, published: date | None, today: date, horizon: date) -> bool:
    """公告是否可能含有 today～horizon 之間的場次：依標題的年月判斷；標題沒寫年份時看發布日期。"""
    year, months = title_period(title)
    if year is None:
        return published is not None and published >= today - timedelta(days=45)
    for mo in sorted(months) if months else range(1, 13):
        first = date(year, mo, 1)
        last = date(year, mo, calendar.monthrange(year, mo)[1])
        if first <= horizon and last >= today:
            return True
    return False


# ---------------------------------------------------------------- 分館名稱比對

NTPC_SUFFIX = re.compile(r"(分館|圖書閱覽室|閱覽室|紀念圖書館|智慧圖書館|區立圖書館|圖書館|智慧型借還書站|借還書站)$")
TPML_SUFFIX = re.compile(r"(分館|民眾閱覽室|紀念館|兒童圖書館|數位圖書館|智慧圖書館|圖書館|借還書工作站|借還書站|智慧館)$")


def branch_core(name: str, city: str) -> str:
    if "總館" in name:
        return "總館"
    name = re.sub(r"\(.*?\)|（.*?）", "", name).strip()
    core = (NTPC_SUFFIX if city == "ntpc" else TPML_SUFFIX).sub("", name)
    return core or name


def branches_in(text: str, branches: list[dict]) -> list[dict]:
    """文字中提到的分館（以最長名稱優先比對，'土城柑林埤' 不會同時算成 '土城'）。"""
    t = norm(text)
    taken: list[tuple[int, int]] = []
    hits: list[tuple[int, dict]] = []
    for b in sorted(branches, key=lambda x: -len(x["core"])):
        for m in re.finditer(re.escape(b["core"]), t):
            if any(a < m.end() and m.start() < e for a, e in taken):
                continue
            taken.append((m.start(), m.end()))
            if all(h[1] is not b for h in hits):
                hits.append((m.start(), b))
    hits.sort(key=lambda h: h[0])
    return [b for _, b in hits]


def one_branch(text: str, branches: list[dict]) -> dict | None:
    found = branches_in(text, branches)
    return found[0] if len(found) == 1 else None


def clean_title(title: str) -> str:
    """去掉館別、年月、日期等前綴與括號註記：'【總館】115年12月彩虹故事屋' -> '彩虹故事屋'。"""
    t = norm(title)
    t = re.sub(r"^\s*【[^】]*】\s*", "", t)
    t = re.sub(r"\((?:暫停|停|每週|每周|[^)]*暫停)[^)]*\)", "", t)
    t = _D_ROC.sub("", t)
    t = _D_CN.sub("", t)
    t = re.sub(r"\d{3,4}\s*年(?:度)?\s*(?:\d{1,2}\s*月?\s*(?:[-~至到]\s*\d{1,2}\s*月)?\s*份?)?", "", t)
    t = re.sub(r"^\s*\d{1,2}\s*月\s*份?", "", t)
    t = _D_SLASH.sub("", t)
    t = _TIME.sub("", t)
    t = re.sub(r"(?<=[^\s])\s*[-~]\s*$", "", t)
    t = re.sub(r"【([^】]*)】", r"「\1」", t)
    t = re.sub(r"^[\s.．、,，:：/|-]+|[\s.．、,，:：/|-]+$", "", t)
    if t.startswith("「") and t.endswith("」") and t.count("「") == 1:
        t = t[1:-1]
    return t.strip() or norm(title)


# ---------------------------------------------------------------- 場館

def library_venue(branch: dict, city: str, cfg: dict, locations: list[dict]) -> dict:
    is_ntpc = city == "ntpc"
    org = "新北市立圖書館" if is_ntpc else "臺北市立圖書館"
    name = branch["name"]
    if is_ntpc and branch["core"] == "總館":
        name = "總館"
    links = cfg.get("links") or []
    return {
        "id": f"lb-{'nt' if is_ntpc else 'tp'}-{_id(branch['name'])}",
        "source": "lib-ntpc" if is_ntpc else "lib-tpml",
        "type": "library",
        "name": org + name,
        "city": "新北市" if is_ntpc else "臺北市",
        "address": branch.get("address"),
        "phone": branch.get("phone"),
        "lat": branch["lat"],
        "lng": branch["lng"],
        "hours": None,
        "fee": "免費",
        "regRule": cfg.get("regRule"),
        "regSchedule": [],
        "booking": cfg.get("booking"),
        "links": links,
        "calendars": [],
        "closures": branch.get("closures") or [],
        "approx": False,
        "near": nearby(locations, branch["lat"], branch["lng"]),
    }


def _event(venue: dict, **kw) -> dict:
    base = {
        "source": venue["source"],
        "venueId": venue["id"],
        "kind": "library",
        "end": None,
        "ageMin": None,
        "ageMax": None,
        "ageText": None,
        "adultOnly": False,
        "fee": 0,
        "feeText": "免費",
        "capacity": None,
        "remaining": None,
        "regStart": None,
        "regEnd": None,
        "place": None,
        "condition": None,
        "desc": None,
    }
    base.update(kw)
    if base["ageText"] is None and not base["adultOnly"]:
        base["ageText"] = age_text(base["ageMin"], base["ageMax"])
    if base["adultOnly"]:
        base["ageText"] = age_text(None, None, adult=True)
    return base


# ================================================================ 新北市立圖書館

def ntpc_branches(page: str, cfg: dict) -> list[dict]:
    exclude = re.compile(cfg["exclude"])
    out = []
    for title, address, lat, lng in re.findall(
            r'"Title":"([^"]*)",\s*"Address":"([^"]*)",\s*"Latitude":([\d.]+),\s*"Longitude":([\d.]+)', page):
        title, address = squash(title), squash(address)
        if exclude.search(title):
            continue
        address = re.sub(r"^\d{3,6}", "", address)
        address = re.sub(r"^臨時服務據點.*?地址[:：]", "", address)
        if not address.startswith("新北市"):
            address = "新北市" + address
        out.append({"name": title, "core": branch_core(title, "ntpc"), "address": address,
                    "lat": float(lat), "lng": float(lng)})
    if not out:
        raise ValueError("新北市立圖書館分館清單沒有資料（網頁格式可能已改變）")
    return out


# --- 活動報名網 -----------------------------------------------------------------

def _dt(text: str) -> str | None:
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})\s+(\d{2}):(\d{2})", text or "")
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}T{m.group(4)}:{m.group(5)}" if m else None


def parse_atpass_list(page: str) -> tuple[list[dict], int]:
    """活動報名網列表的一頁：每筆是一個場次。回傳 (場次, 總頁數)。"""
    items = []
    for li in re.findall(r'<div class="eventsApplyListDetail">(.*?)</li>', page, re.S):
        head = re.search(r'listDetailTitleText">(.*?)</p>', li, re.S)
        if not head:
            continue
        parts = [squash(strip_tags(p)) for p in re.split(r"<br\s*/?>", head.group(1))]
        act = re.sub(r"^活動[:：]\s*", "", parts[0]) if parts else ""
        session = re.sub(r"^場次[:：]\s*", "", parts[1]) if len(parts) > 1 else ""
        when = re.search(r'listDetailDataTime">\s*<span>([^<]*)</span>', li)
        quota = re.search(r'listMessageQuota">.*?<p>\s*(\d+)\s*/\s*(\d+)\s*</p>', li, re.S)
        reg = re.search(r'listMessageTimeText">\s*<p>([^<]*)</p>\s*<span>~</span>\s*<p>([^<]*)</p>', li)
        state = re.search(r'<div class="listMessageState">(.*?)</div>\s*</div>', li, re.S)
        state_html = state.group(1) if state else ""
        label = re.search(r'(?:aria-label|alt)="([^"，]+)，', state_html)
        cnt = re.search(r"showSessionDetail\('(\w+)'\)", li)
        start = _dt(when.group(1) if when else "")
        if not act or not start:
            continue
        items.append({
            "activity": act,
            "session": session,
            "start": start,
            "registered": int(quota.group(1)) if quota else None,
            "capacity": int(quota.group(2)) if quota else None,
            "regStart": _dt(reg.group(1)) if reg else None,
            "regEnd": _dt(reg.group(2)) if reg else None,
            "state": label.group(1) if label else "",
            "cntId": cnt.group(1) if cnt else None,
            "summary": squash(strip_tags(re.search(r'eventsApplyListContainerText">(.*?)</p>', li, re.S).group(1)))
            if re.search(r'eventsApplyListContainerText">(.*?)</p>', li, re.S) else "",
        })
    m = re.search(r"總共\s*(\d+)\s*頁", page)
    return items, int(m.group(1)) if m else 1


def parse_atpass_detail(page: str) -> dict:
    """活動詳情：說明、費用、資格與各場次（地點、對象、狀態）。"""
    def box(label):
        m = re.search(r'<div class="articleContentTitleStateBox">\s*<span>' + label +
                      r'</span>\s*<p>(.*?)</p>', page, re.S)
        return squash(strip_tags(m.group(1))) if m else None

    title = re.search(r'<li class="articleContentTitle">\s*<h1>(.*?)</h1>', page, re.S)
    desc = re.search(r'<div class="articleContentBox">\s*<p[^>]*>(.*?)</p>', page, re.S)
    sessions = []
    for tr in re.findall(r'<tr>\s*<td class="t-c" data-title="場次">(.*?)</tr>', page, re.S):
        def col(name):
            m = re.search(r'data-title="' + name + r'">(.*?)</td>', tr, re.S)
            return m.group(1) if m else ""
        when = squash(strip_tags(col("場次時間")))
        m = re.search(r"(\d{4}-\d{2}-\d{2})\s+(\d{1,2}:\d{2})\s*~?\s*(\d{1,2}:\d{2})?", when)
        if not m:
            continue
        place = squash(strip_tags(re.split(r'<div class="information">', col("活動地點"))[0]))
        who = re.search(r"showInfo\('([^']*)'\)", tr)
        tail = squash(strip_tags(re.split(r'data-title="報名對象">', tr)[-1].split("</td>", 1)[-1]))
        left = re.search(r"正取剩\s*(\d+)\s*名", tail)
        sessions.append({
            "name": squash(strip_tags(col("場次名稱"))),
            "date": m.group(1),
            "start": f"{int(m.group(2).split(':')[0]):02d}:{m.group(2).split(':')[1]}",
            "end": (f"{int(m.group(3).split(':')[0]):02d}:{m.group(3).split(':')[1]}" if m.group(3) else None),
            "place": place or None,
            "target": squash(who.group(1)) if who else None,
            "state": tail,
            "remaining": int(left.group(1)) if left else None,
        })
    text = strip_tags(desc.group(1)) if desc else ""
    head = squash(strip_tags(title.group(1))) if title else ""
    lines = [ln for ln in text.splitlines() if ln and squash(ln) != head]
    return {
        "title": head or None,
        "desc": truncate(" ".join(lines), 300),
        "fee": box("費用資訊"),
        "qualify": box("資格條件"),
        "sessions": sessions,
    }


def _session_label(session: str, activity: str) -> str | None:
    """場次名稱裡有意義的部分（去掉日期、時間、年齡、報名時間）。"""
    s = norm(session)
    s = re.sub(r"開放報名時間.*$", "", s)
    s = re.sub(r"\(\s*第\s*\d+\s*場\s*\)", "", s)
    s = re.sub(r"\(\s*\d+\s*[-~]\s*\d+\s*歲\s*\)", "", s)
    s = strip_dates(s)
    s = re.sub(r"[()\s/|:：、,，-]+", " ", s).strip()
    if not s or len(s) < 2:
        return None
    if s in norm(activity) or s.replace(" ", "") in norm(activity).replace(" ", ""):
        return None
    return s


def atpass_status(item: dict, detail_session: dict | None, now: datetime) -> tuple[str, str, int | None]:
    stamp = now.strftime("%Y-%m-%dT%H:%M")
    state = (detail_session or {}).get("state") or ""
    remaining = (detail_session or {}).get("remaining")
    if remaining is None and item.get("capacity") is not None and item.get("registered") is not None:
        remaining = max(item["capacity"] - item["registered"], 0)
    if "取消" in state:
        return "cancelled", "場次取消", remaining
    if item.get("regStart") and stamp < item["regStart"]:
        rs = item["regStart"]
        return "upcoming", f"{int(rs[5:7])}/{int(rs[8:10])} {rs[11:16]} 開放報名", remaining
    if "截止" in state or "結束" in state or (item.get("regEnd") and stamp > item["regEnd"]):
        return "closed", "報名截止", remaining
    if "已額滿" in state or "已額滿" in item.get("state", "") or (remaining is not None and remaining <= 0):
        return "full", "額滿", 0
    return "open", "報名中", remaining


def atpass_events(items: list[dict], details: dict[str, dict], branch_of, venues: dict[str, dict],
                  list_url: str, detail_url: str, today: date, horizon: date, now: datetime) -> list[dict]:
    events = []
    for it in items:
        day = it["start"][:10]
        if not (today.isoformat() <= day <= horizon.isoformat()):
            continue
        branch = branch_of(it)
        if not branch:
            continue
        venue = venues[branch["name"]]
        kind = it["kind"]
        detail = details.get(it.get("actId") or "") or {}
        ds = next((s for s in detail.get("sessions") or []
                   if s["date"] == day and s["start"] == it["start"][11:16]
                   and (not it["session"] or norm(s["name"]) == norm(it["session"]))), None)
        if ds is None:
            ds = next((s for s in detail.get("sessions") or []
                       if s["date"] == day and s["start"] == it["start"][11:16]), None)
        status, status_text, remaining = atpass_status(it, ds, now)
        title = clean_title(it["activity"])
        if len(title) > 36:
            title = re.split(r"(?<=.{10})[，,!！]", title, maxsplit=1)[0]
        label = _session_label(it["session"], it["activity"])
        if label:
            title = f"{title}：{label}"
        amin, amax = age_range(" ".join(filter(None, [(ds or {}).get("target"), it["session"]])))
        fee_text = detail.get("fee")
        fee = 0 if (fee_text or "免費") == "免費" else None
        qualify = detail.get("qualify")
        end = (ds or {}).get("end")
        if not end:
            times = find_times(it["session"]) or find_times(it["activity"])
            end = times[0][1] if times and times[0][0] == it["start"][11:16] else None
        url = detail_url.format(id=it["actId"]) if it.get("actId") and len(it["actId"]) == 32 else list_url
        events.append(_event(
            venue,
            id=f"lb-nt-{(it.get('actId') or _id(it['activity']))[:10]}-{day.replace('-', '')}"
               f"{it['start'][11:16].replace(':', '')}-{_id(it['session'])[:4]}",
            title=truncate(title, 80),
            category="親職講座" if kind == "parent" else "親子活動",
            date=day,
            start=it["start"][11:16],
            end=end,
            ageMin=amin,
            ageMax=amax,
            adultOnly=kind == "parent",
            fee=fee,
            feeText=fee_text or "免費",
            capacity=it.get("capacity"),
            remaining=remaining,
            status=status,
            statusText=status_text,
            regStart=it.get("regStart"),
            regEnd=it.get("regEnd"),
            place=(ds or {}).get("place"),
            condition=f"資格：{qualify}" if qualify and qualify != "不限" else None,
            desc=detail.get("desc") or truncate(it.get("summary"), 200),
            url=url,
        ))
    return events


def scrape_atpass(fx: Fetcher, cfg: dict, towns: list[str], branches: list[dict], near_names: set[str],
                  horizon: date, log) -> tuple[list[dict], dict[str, dict]]:
    """依行政區分頁抓取活動報名網（依報名開始時間排序，超過 horizon 即停止），只抓親子相關活動的詳情。"""
    items: list[dict] = []
    for town in towns:
        page, pages = 1, 1
        while page <= min(pages, cfg.get("maxPages", 8)):
            html_text = fx.request(cfg["activitiesUrl"], form={
                "page": str(page), "isPage": "true", "pageSize": "10", "searchTownshipdist": town,
                "orderField": "registrationStart", "orderType": "asc"})
            rows, pages = parse_atpass_list(html_text)
            items.extend(rows)
            if not rows or all((r.get("regStart") or "")[:10] > horizon.isoformat() for r in rows[-1:]):
                break
            page += 1
    # 同一活動的場次共用一個 cntId（額滿的場次列表上沒有按鈕，從同名活動補上）
    act_ids: dict[str, str] = {}
    for it in items:
        if it["cntId"]:
            act_ids.setdefault(it["activity"], it["cntId"])
    groups: dict[str, list[dict]] = {}
    for it in items:
        it["actId"] = act_ids.get(it["activity"])
        groups.setdefault(it["activity"], []).append(it)
    details: dict[str, dict] = {}
    kept: list[dict] = []
    for act, rows in groups.items():
        kind = classify(act + " " + " ".join(r["session"] for r in rows))
        if not kind or NOT_EVENT_TITLE.search(act):
            continue
        prefix = re.match(r"\s*【([^】]*)】", act)
        branch = one_branch(prefix.group(1), branches) if prefix else None
        act_id = rows[0]["actId"]
        if (branch is None or branch["name"] in near_names) and act_id and act_id not in details:
            details[act_id] = parse_atpass_detail(fx.request(cfg["detailUrl"].format(id=act_id)))
        if branch is None and act_id:
            places = [s["place"] for s in details[act_id]["sessions"] if s.get("place")]
            branch = one_branch(places[0], branches) if places else None
        if branch is None or branch["name"] not in near_names:
            continue
        for r in rows:
            r["kind"] = kind
            r["branch"] = branch
            kept.append(r)
    log(f"  活動報名網：{len(items)} 個場次，鄰近分館的親子相關場次 {len(kept)} 個")
    return kept, details


# --- 說故事公告 -------------------------------------------------------------------

def parse_post_list(page: str) -> list[dict]:
    posts = []
    for cnt, title, unit, published in re.findall(
            r"<a href=\"/singlehtml/ActvInfo\?cntId=(\w+)\"\s+title='([^']*)'.*?發布單位</label>\s*<span>([^<]*)</span>"
            r".*?發佈時間</label>\s*<span>([^<]*)</span>", page, re.S):
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})", published)
        posts.append({"id": cnt, "title": squash(title), "unit": squash(unit),
                      "published": date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None})
    return posts


def _cell(inner: str) -> str:
    return squash(strip_tags(re.sub(r"<br\s*/?>|</p>|</div>", " ", inner, flags=re.I)))


def table_lines(fragment: str) -> list[str]:
    """HTML 片段轉成文字行；表格每列一行，儲存格以 ' | ' 分隔。"""
    def row(m):
        cells = [_cell(c) for c in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", m.group(0), re.S | re.I)]
        return "<br>" + " | ".join(cells) + "<br>"
    body = re.sub(r"<tr\b.*?</tr>", row, fragment, flags=re.S | re.I)
    body = re.sub(r"<hr\s*/?>", "<br>", body, flags=re.I)
    return [norm(ln) for ln in strip_tags(body).splitlines() if norm(ln)]


def parse_post_page(page: str) -> tuple[str, list[str], list[str]]:
    """公告頁：(標題, 內文各行, 承辦館別)。"""
    m = re.search(r'<span class="span-page-title">(.*?)</span>', page, re.S)
    title = squash(strip_tags(m.group(1))) if m else ""
    start = m.end() if m else 0
    end = page.find('<div class="info">', start)
    body = page[start:end if end > 0 else len(page)]
    info = page[end:end + 4000] if end > 0 else ""
    units = re.search(r"承辦館別[:：]\s*([^<]*)<", info)
    return title, table_lines(body), [u.strip() for u in re.split(r"[,，、]", units.group(1))] if units else []


_LABEL = re.compile(r"(活動)?(日期|時間|場次)[:：]?|說故事日期|\d{1,2}\s*月|[()（）|:：、,，.。\s*＊●◎※♦•·-]")


def _has_text(line: str) -> bool:
    return bool(_LABEL.sub("", strip_dates(line)))


_NOTE = re.compile(r"^[◎※♦●▲★*＊•·(]|地址|電話|交通|https?:|保有|權利|異動|為準|禁止|注意|備註|報名方式|洽詢|"
                   r"捷運|公車|出口|步行|下車|路線|轉搭")


def parse_post(title: str, lines: list[str], branches: list[dict], default_branch: dict | None,
               published: date | None, today: date) -> list[dict]:
    """把說故事公告的文字轉成場次 [{branch, date, start, end, title, place, desc}]。

    規則（保守：無法確定日期與時間的就不收）：
    * 「時間：每週六14:00-15:00」這類沒有日期的時間行設定「目前時間」。
    * 只有日期的行先記著，等到下一行時間（該日期的時段），或在遇到下一段、結尾時套用目前時間。
    * 日期後面接著書名等文字的行，直接套用目前時間；同一行有時間就用該時間。
    * 含暫停、停課、取消等字樣的行，裡面的日期一律排除。
    * 以【某分館】開頭的行代表新的一段，之後的場次歸該分館。
    """
    year, months = title_period(title)
    ref = published or today
    if year and months:
        ref = date(year, min(months), 15)

    def dates_of(text):
        return find_dates(text, year, ref)

    sessions: list[dict] = []
    excluded: set[date] = set(dates_of(title)) if STOP.search(title) else set()
    sec = {"branch": default_branch, "title": clean_title(title), "place": None, "desc": None}
    sections = [sec]
    base_time: tuple | None = None
    cur_time: tuple | None = None
    pending: list[date] = []
    last_was_time = False
    seen_section = False

    def emit(days, times, s):
        for d in days:
            for st, en in times:
                sessions.append({"date": d, "start": st, "end": en, "sec": s})

    def flush():
        nonlocal pending
        if pending and cur_time:
            emit(pending, [cur_time], sec)
        pending = []

    for raw in lines:
        cells = [c.strip() for c in raw.split(" | ")]
        if len(cells) > 1:
            cells = [c for c in cells if c and not (SKIP_CELL.search(c) and not FREE.search(c))]
            line = " | ".join(cells)
        else:
            line = raw
            if SKIP_CELL.search(line) and not FREE.search(line) and dates_of(line):
                last_was_time = False
                continue
        if not line:
            continue
        if STOP.search(line):
            excluded.update(dates_of(line))
            last_was_time = False
            continue
        head = re.match(r"\s*【([^】]+)】(.*)", line)
        if head:
            b = one_branch(head.group(1), branches)
            if b is not None and len(branches_in(head.group(1), branches)) == 1:
                flush()
                if not seen_section:
                    base_time = cur_time
                    seen_section = True
                sub = clean_title(head.group(2)) if head.group(2).strip() else ""
                sec = {"branch": b, "title": sub or sections[0]["title"], "place": None, "desc": None}
                sections.append(sec)
                cur_time = base_time
                last_was_time = False
                continue
        place = re.match(r"^[●◎※♦*＊\s]*(?:活動)?(?:地點|場地)\s*[:：]\s*(.+)", line)
        if place:
            sec["place"] = sec["place"] or place.group(1)
            last_was_time = False
            continue
        days = [d for d in dates_of(line)]
        times = find_times(line)
        if days and times:
            flush()
            emit(days, times, sec)
            if cur_time is None:
                cur_time = times[0]
            last_was_time = False
        elif days:
            if _has_text(line) and cur_time:
                flush()
                emit(days, [cur_time], sec)
            else:
                pending.extend(d for d in days if d not in pending)
            last_was_time = False
        elif times:
            if pending:
                emit(pending, times, sec)
                pending = []
                if cur_time is None:
                    cur_time = times[0]
                last_was_time = False
            else:
                if last_was_time and cur_time:
                    st = min(cur_time[0], times[0][0])
                    ends = [e for e in (cur_time[1], times[-1][1]) if e]
                    cur_time = (st, max(ends) if ends else None)
                else:
                    cur_time = times[0]
                last_was_time = True
        else:
            if (sec["desc"] is None and len(line) >= 25 and re.search(r"[，。]", line)
                    and not _NOTE.search(line) and " | " not in line):
                sec["desc"] = truncate(re.sub(r"^(活動)?(內容|簡介|說明)[:：]\s*", "", line), 160)
            last_was_time = False
    flush()

    post_place = next((s["place"] for s in sections if s["place"]), None)
    post_desc = next((s["desc"] for s in sections if s["desc"]), None)
    out = []
    for s in sessions:
        if s["date"] in excluded or s["sec"]["branch"] is None:
            continue
        out.append({"branch": s["sec"]["branch"], "date": s["date"], "start": s["start"], "end": s["end"],
                    "title": s["sec"]["title"], "place": s["sec"]["place"] or post_place,
                    "desc": s["sec"]["desc"] or post_desc})
    return merge_sessions(out)


def merge_sessions(sessions: list[dict]) -> list[dict]:
    """同一分館同一天時間重疊或相連的場次合併成一場（例如同時段的兩本故事書）。"""
    out: list[dict] = []
    for s in sorted(sessions, key=lambda x: (x["branch"]["name"], x["date"], x["start"])):
        prev = out[-1] if out else None
        if (prev and prev["branch"] is s["branch"] and prev["date"] == s["date"]
                and s["start"] <= (prev["end"] or prev["start"])):
            ends = [e for e in (prev["end"], s["end"]) if e]
            prev["end"] = max(ends) if ends else None
            continue
        out.append(dict(s))
    return out


def post_status(text: str) -> tuple[str, str]:
    if FREE.search(text):
        return "info", "自由參加"
    if PHONE_REG.search(text):
        return "phone", "電話或臨櫃報名"
    if ONSITE_REG.search(text):
        return "onsite", "現場報名"
    if "報名" in text:
        return "info", "需報名（詳見公告）"
    return "info", "詳見公告"


def _place_text(place: str | None, branch: dict) -> str | None:
    if not place:
        return None
    p = norm(place)
    p = re.sub(r"^新北市立圖書館\S*?(?:分館|閱覽室|總館)\s*[/／]?\s*", "", p)
    p = re.sub(r"[(（]\s*(?:新北市)?\S+?[區市]\S*?(?:號|樓)\S*?[)）]\s*$", "", p).strip()
    return truncate(p, 40) or None


def post_events(post: dict, page: str, branches: list[dict], venues: dict[str, dict], url: str,
                today: date, horizon: date) -> list[dict]:
    title, lines, units = parse_post_page(page)
    title = title or post["title"]
    head = re.match(r"\s*【([^】]+)】", title)
    default = one_branch(head.group(1), branches) if head else None
    if default is None and len(units) == 1:
        default = one_branch(units[0], branches)
    text = "\n".join(lines)
    status, status_text = post_status(text)
    amin, amax = age_range(text)
    paid = bool(NEEDS_FEE.search(text))
    events = []
    for s in parse_post(title, lines, branches, default, post["published"], today):
        if s["branch"]["name"] not in venues or not (today <= s["date"] <= horizon):
            continue
        venue = venues[s["branch"]["name"]]
        day = s["date"].isoformat()
        events.append(_event(
            venue,
            id=f"lb-nt-p{post['id'][:9]}-{day.replace('-', '')}{s['start'].replace(':', '')}-"
               f"{_id(s['branch']['name'])[:4]}",
            title=truncate(s["title"], 80),
            category="說故事" if re.search(r"故事|繪本|讀書會", s["title"]) else "親子活動",
            date=day,
            start=s["start"],
            end=s["end"],
            ageMin=amin,
            ageMax=amax,
            fee=None if paid else 0,
            feeText="詳見公告" if paid else "免費",
            status=status,
            statusText=status_text,
            place=_place_text(s["place"], s["branch"]),
            desc=s["desc"],
            url=url,
        ))
    return events


STORY_WORDS = re.compile(r"寶寶愛看書|故事屋|故事列車|故事時間|說故事|繪本|Bookstart", re.I)


def same_story(a: str | None, b: str) -> bool:
    """報名網與公告是否在講同一個說故事活動（同館同時段，且都是同類的故事活動）。"""
    if not a:
        return False
    wa = {w.lower() for w in STORY_WORDS.findall(a)}
    wb = {w.lower() for w in STORY_WORDS.findall(b)}
    return bool(wa & wb)


def scrape_ntpc(fx: Fetcher, cfg: dict, locations: list[dict], today: date, horizon: date,
                now: datetime, log) -> tuple[list[dict], list[dict]]:
    branches = ntpc_branches(fx.request(cfg["branchesUrl"]), cfg)
    near = [b for b in branches if nearby(locations, b["lat"], b["lng"])]
    near_names = {b["name"] for b in near}
    venues = {b["name"]: library_venue(b, "ntpc", cfg, locations) for b in near}
    towns = []
    for b in near:
        town = next((code for name, code in cfg["towns"].items() if name in b["address"]), None)
        if town and town not in towns:
            towns.append(town)
    log(f"  新北市立圖書館：{len(branches)} 個服務據點，鄰近 {len(near)} 個（{'、'.join(b['name'] for b in near)}）")

    items, details = scrape_atpass(fx, cfg, towns, branches, near_names, horizon, log)
    events = atpass_events(items, details, lambda it: it.get("branch"), venues, cfg["activitiesUrl"],
                           cfg["detailUrl"], today, horizon, now)

    posts = parse_post_list(fx.request(cfg["postsUrl"], form={
        "categoryCode": cfg["postsCategory"], "page": "1", "isPage": "false", "pageSize": "100",
        "orderField": "pushToTopInt,publishDate", "orderType": "desc"}))
    fetched = 0
    registered = {(e["venueId"], e["date"], e["start"]): e["title"] for e in events}
    taken: set[tuple] = set()
    for post in posts:
        head = re.match(r"\s*【([^】]+)】", post["title"])
        named = branches_in(head.group(1), branches) if head else branches_in(post["unit"], branches)
        if not named or not any(b["name"] in near_names for b in named):
            continue
        if (head and "全市" in head.group(1)) or NOT_EVENT_TITLE.search(post["title"]) \
                or NOT_KID.search(post["title"]):
            continue
        if not relevant_post(post["title"], post["published"], today, horizon):
            continue
        url = cfg["postUrl"].format(id=post["id"])
        fetched += 1
        for e in post_events(post, fx.request(url), branches, venues, url, today, horizon):
            key = (e["venueId"], e["date"], e["start"])
            if key in taken or same_story(registered.get(key), e["title"]):
                continue  # 同一場次已由其他公告或報名網收錄
            taken.add(key)
            events.append(e)
    log(f"  說故事公告：{len(posts)} 則，讀取鄰近分館 {fetched} 則；圖書館活動共 {len(events)} 場")
    used = {e["venueId"] for e in events}
    return [v for v in venues.values() if v["id"] in used], events


# ================================================================ 臺北市立圖書館

def tpml_branches(csv_text: str, cfg: dict) -> list[dict]:
    exclude = re.compile(cfg["exclude"])
    out = []
    for row in csv.DictReader(io.StringIO(csv_text.lstrip("﻿"))):
        name = squash(row.get("閱覽單位"))
        if not name or exclude.search(name):
            continue
        try:
            lat, lng = float(row.get("緯度") or ""), float(row.get("經度") or "")
        except ValueError:
            continue
        phone = squash(row.get("電話"))
        out.append({"name": name, "core": branch_core(name, "tpml"), "address": squash(row.get("地址")),
                    "phone": f"(02){phone}" if phone and not phone.startswith("(") else (phone or None),
                    "lat": lat, "lng": lng})
    if not out:
        raise ValueError("臺北市立圖書館分館清單沒有資料（檔案格式可能已改變）")
    return out


def _table_grid(table: str) -> list[list[str]]:
    """展開 rowspan 的表格內容；儲存格內的換行以 '\\n' 保留。"""
    rows: list[list[str]] = []
    carry: dict[int, list] = {}
    for tr in re.findall(r"<tr\b.*?</tr>", table, re.S | re.I):
        cells = re.findall(r"<t[dh]\b([^>]*)>(.*?)</t[dh]>", tr, re.S | re.I)
        if not cells:
            continue
        row: list[str] = []
        col, i = 0, 0
        while i < len(cells) or col in carry:
            if col in carry:
                text, left = carry[col]
                row.append(text)
                if left <= 1:
                    del carry[col]
                else:
                    carry[col][1] = left - 1
                col += 1
                continue
            attrs, inner = cells[i]
            i += 1
            text = "\n".join(squash(ln) for ln in strip_tags(inner).splitlines() if squash(ln))
            span = re.search(r'rowspan="?(\d+)', attrs)
            if span and int(span.group(1)) > 1:
                carry[col] = [text, int(span.group(1)) - 1]
            row.append(text)
            col += 1
        rows.append(row)
    return rows


def _nth_weekdays(year: int, month: int, weekday: int) -> list[date]:
    days = calendar.monthrange(year, month)[1]
    return [date(year, month, d) for d in range(1, days + 1) if date(year, month, d).weekday() == weekday]


def expand_when(text: str, year: int, month: int) -> list[tuple[date, str, str | None, str | None]]:
    """臺北市圖活動表的時間欄 -> [(日期, 開始, 結束, 附註)]。

    支援：每週六、每週六日、第1、3週週六、第2、4個週六、單週／雙週、每月最後1個週日、
    除每月第1個週六外每週六、除最後一週外、12/05（六）等明列日期（影片場次附上片名）、
    一格多個時段（第1場、第2場），以及（12/25停課1次）之類的例外。
    """
    t = "\n".join(norm(ln) for ln in (text or "").splitlines())
    ref = date(year, month, 15)
    excluded: set[date] = set()
    for m in re.finditer(r"\(([^()]*)\)", t):
        if STOP.search(m.group(1)):
            excluded.update(find_dates(m.group(1), year, ref))
    t = re.sub(r"\([^()]*(?:" + STOP.pattern + r")[^()]*\)", " ", t)
    lines = [ln.strip() for ln in t.split("\n") if ln.strip()]
    flat = " ".join(lines)
    out: list[tuple[date, str, str | None, str | None]] = []

    # 明列日期：每一行一個（或多個）日期，時間取該行或第一行
    explicit = [(ln, find_dates(ln, year, ref)) for ln in lines]
    if any(ds for _, ds in explicit) and not re.search(r"即日起|起至|至\s*\d{1,2}/\d{1,2}", flat):
        default_times = find_times(lines[0])
        for ln, ds in explicit:
            if not ds:
                continue
            times = find_times(ln) or default_times
            note = re.sub(r"^[\s()]*(?:起|以下日期)?\s*", "", strip_dates(ln)).strip(" /") or None
            for d in ds:
                for st, en in times[:3]:
                    out.append((d, st, en, note))
        return [o for o in out if o[0] not in excluded and o[0].month == month]

    times = find_times(flat)
    if not times:
        return []
    wd = re.search(r"(?:週|周|星期)\s*([一二三四五六日天](?:\s*[、,及和]\s*[一二三四五六日天])*)", flat)
    if not wd:
        return []
    weekdays = [WEEKDAYS.index(c.replace("天", "日")) for c in re.findall(r"[一二三四五六日天]", wd.group(1))]
    head = flat[:wd.start()]
    nths: set[int] | None = None
    if re.search(r"單\s*(?:週|周)", head):
        nths = {1, 3, 5}
    elif re.search(r"雙\s*(?:週|周)", head):
        nths = {2, 4}
    m = re.search(r"第\s*(\d(?:\s*[、,及和]\s*(?:第\s*)?\d)*)\s*(?:個|週|周)", head)
    if m and not re.search(r"除", head[:m.start()]):
        nths = {int(x) for x in re.findall(r"\d", m.group(1))}
    if re.search(r"最後\s*[1一]?\s*(?:個|週|周)", head) and "除" not in head:
        nths = {-1}
    skip: set[int] = set()
    ex = re.search(r"除(.*?)外", flat)
    if ex:
        skip |= {int(x) for x in re.findall(r"第\s*(\d)", ex.group(1))}
        if re.search(r"最後", ex.group(1)):
            skip.add(-1)
    for w in weekdays:
        days = _nth_weekdays(year, month, w)
        for idx, d in enumerate(days, start=1):
            last = idx == len(days)
            if nths is not None and idx not in nths and not (-1 in nths and last):
                continue
            if idx in skip or (-1 in skip and last):
                continue
            if d in excluded:
                continue
            for st, en in times[:3]:
                out.append((d, st, en, None))
    return sorted(out, key=lambda o: (o[0], o[1]))


SECTION_KINDS = {"說故事": "說故事", "親子": "親子讀書會", "講座": "講座", "影片": "影片欣賞"}


def parse_tpml_month(page: str, branches: list[dict]) -> dict:
    """每月藝文活動表 -> {year, month, closures, rows: [{section, name, when, place, topic}]}。"""
    m = re.search(r"(\d{3})年(\d{1,2})月藝文活動", page)
    if not m:
        raise ValueError("找不到臺北市立圖書館每月藝文活動表的年月（網頁格式可能已改變）")
    year, month = int(m.group(1)) + 1911, int(m.group(2))
    closures = []
    cm = re.search(r"\d{1,2}月休館資訊(.*?)(?:備註|<h[23])", page, re.S)
    if cm:
        text = norm(strip_tags(cm.group(1)))
        for dm in _D_CN.finditer(text):
            try:
                day = date(year, int(dm.group(2)), int(dm.group(3)))
            except ValueError:
                continue
            rest = text[dm.end():]
            nxt = _D_CN.search(rest)
            reason = norm(rest[:nxt.start()] if nxt else rest)[:30] or "休館"
            closures.append({"date": day.isoformat(), "text": reason})
    rows = []
    parts = re.split(r"<h3\b[^>]*>(.*?)</h3>", page, flags=re.S)
    for i in range(1, len(parts) - 1, 2):
        heading = norm(strip_tags(parts[i]))
        section = next((v for k, v in SECTION_KINDS.items() if k in heading), None)
        if not section:
            continue
        for table in re.findall(r"<table\b.*?</table>", parts[i + 1], re.S | re.I):
            grid = _table_grid(table)
            if not grid:
                continue
            header = [norm(c) for c in grid[0]]

            def idx(pattern):
                return next((k for k, h in enumerate(header) if re.search(pattern, h)), None)

            i_name, i_when, i_place, i_topic = idx("活動項目"), idx("時間|日期"), idx("地點"), idx("講題|主講")
            if i_name is None or i_when is None or i_place is None:
                continue
            for r in grid[1:]:
                if len(r) <= max(i_name, i_when, i_place):
                    continue
                rows.append({"section": section, "name": squash(r[i_name]), "when": r[i_when],
                             "place": squash(r[i_place]),
                             "topic": r[i_topic] if i_topic is not None and i_topic < len(r) else ""})
    return {"year": year, "month": month, "closures": closures, "rows": rows}


def _room(place: str, branch: dict) -> str | None:
    """活動地點只是館名時不重複顯示；有樓層、教室等資訊才保留。"""
    rest = re.sub(r"(先生)?(紀念)?(分館|圖書館|民眾閱覽室|閱覽室|紀念館)", "", place.replace(branch["core"], ""))
    return place if re.sub(r"[\s()（）]", "", rest) else None


def tpml_events(doc: dict, branches: list[dict], venues: dict[str, dict], url: str,
                today: date, horizon: date) -> list[dict]:
    closed = {c["date"] for c in doc["closures"]}
    events = []
    seen = set()
    for r in doc["rows"]:
        name = r["name"]
        if not name or "各分館" in r["place"] or "#N/A" in r["place"]:
            continue
        topic = ""
        tm = re.search(r"主\s*題\s*[:：]\s*(.+)", squash(r["topic"].replace("\n", " ")))
        if tm:
            topic = tm.group(1).strip()
        section = r["section"]
        if section == "說故事":
            kind = None if NOT_KID.search(name) else "kid"
        elif section == "講座":
            kind = classify(f"{name} {topic}")
        else:
            kind = classify(name)
            kind = kind if kind == "kid" else None
        if not kind:
            continue
        branch = one_branch(r["place"], branches)
        if branch is None or branch["name"] not in venues:
            continue
        venue = venues[branch["name"]]
        title = re.sub(r"[★＊*]", "", name).strip()
        if topic and topic not in title and section == "講座":
            title = f"{title}：{topic}"
        amin, amax = age_range(f"{name} {topic}")
        needs_reg = "★" in name or "★" in r["when"]
        for d, st, en, note in expand_when(r["when"], doc["year"], doc["month"]):
            day = d.isoformat()
            if day in closed or not (today <= d <= horizon):
                continue
            eid = f"lb-tp-{_id(branch['name'], title)[:6]}-{day.replace('-', '')}{st.replace(':', '')}"
            if eid in seen:
                continue
            seen.add(eid)
            events.append(_event(
                venue,
                id=eid,
                title=truncate(title, 80),
                category=("親職講座" if kind == "parent" else "親子講座") if section == "講座" else section,
                date=day,
                start=st,
                end=en,
                ageMin=amin,
                ageMax=amax,
                adultOnly=kind == "parent",
                status="info",
                statusText="需事先報名" if needs_reg else "自由參加",
                place=_room(r["place"], branch),
                desc=f"播映：{note}" if note and section == "影片欣賞" else None,
                url=url,
            ))
    return events


def scrape_tpml(fx: Fetcher, cfg: dict, locations: list[dict], today: date, horizon: date,
                now: datetime, log) -> tuple[list[dict], list[dict]]:
    branches = tpml_branches(fx.request(cfg["branchesUrl"]), cfg)
    near = [b for b in branches if nearby(locations, b["lat"], b["lng"])]
    doc = parse_tpml_month(fx.request(cfg["monthlyUrl"]), branches)
    for b in near:
        b["closures"] = doc["closures"]
    venues = {b["name"]: library_venue(b, "tpml", cfg, locations) for b in near}
    events = tpml_events(doc, branches, venues, cfg["monthlyUrl"], today, horizon)
    log(f"  臺北市立圖書館：{len(branches)} 個服務據點，鄰近 {len(near)} 個；{doc['year'] - 1911}年{doc['month']}月"
        f"活動表 {len(doc['rows'])} 列，鄰近分館的親子相關場次 {len(events)} 場")
    used = {e["venueId"] for e in events}
    return [v for v in venues.values() if v["id"] in used], events
