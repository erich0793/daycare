"""國家兒童未來館籌備處（www.ncfm.gov.tw）：願景館與活動公告。

  GET https://www.ncfm.gov.tw/News.aspx?n=8024&sms=15745&_CSN=452   新聞與公告的「活動」類別（第 1 頁，最新 10 則）
  GET https://www.ncfm.gov.tw/News_Content.aspx?n=8024&s=<id>        公告內文
  GET https://www.ncfm.gov.tw/cp.aspx?n=9003                         願景館參觀資訊（最後開館日）

願景館（新北市板橋區漢生東路64號）免費參觀，籌備處公告於 115年12月27日（日）後結束現階段營運服務：
參觀資訊寫的最後開館日過了以後就不再列出這館；讀不到參觀資訊時改用設定檔 ncfm.venue.lastOpenDay。
開放時間、費用等由設定檔提供（人工查核，卡片註明查核日期），所屬的地點分頁也由設定檔指定（ncfm.venue.locations）。

活動公告沒有固定格式，只讀「活動日期｜」「時間｜」「地點｜」「報名時間｜」這類帶標籤的行（標籤後接 ｜ 或 ：），
而且只讀最近 lookbackDays 天內發布的公告。看不出日期、或地點不在願景館（例如到其他縣市辦理）的活動不列出，
並在更新紀錄提示。公告裡的電子郵件與聯絡人不收錄。
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from .common import Fetcher, infer_year, squash, strip_tags, truncate

BASE = "https://www.ncfm.gov.tw/"
SOURCE = "ncfm"
MAX_RANGE_DAYS = 14  # 「3.28－3.29」這類連續數天的活動逐日列出；期間更長的（像展期）不當成活動場次
SKIP_TITLES = ("錄取名單", "抽籤結果", "中籤")  # 結果公告，不是活動

# 欄位與可能的標籤；同一欄位取第一個出現的標籤行
LABELS = {
    "name": ("活動名稱",),
    "date": ("活動日期", "日期"),
    "time": ("活動時間", "活動時段", "時間"),
    "place": ("舉辦地點", "活動地點", "地點"),
    "target": ("活動對象", "招募對象", "參加對象", "報名資格", "對象"),
    "fee": ("活動費用", "費用"),
    "reg": ("報名日期", "報名時間", "報名期間"),
    "how": ("報名方式",),
    "link": ("報名網址", "報名"),
}
_FIELD_OF = {label: key for key, labels in LABELS.items() for label in labels}
# 行首只能有符號或表情（例如「📅 」「▋」），所以「報到時間｜」「服務時間：」「發布日期：」不會被當成欄位
_LINE = re.compile(r"^[^\w]*(" + "|".join(sorted(_FIELD_OF, key=len, reverse=True)) + r")\s*[｜|：:]\s*(.*)$")
# 時間欄位的下一行若是「8月30日（日） 09:00－17:00」或「第二時段｜15:00－16:30」，也屬於時間欄位
_TIME_MORE = re.compile(r"^[^\w]*(?:(?:\d{3,4}\s*[年/.]\s*)?\d{1,2}\s*[月/.]\s*\d{1,2}|第?[一二三四五六七八九十\d]+\s*(?:時段|場))")

_DATE = re.compile(r"(?:(\d{3,4})\s*[年/.\-]\s*)?(\d{1,2})\s*[月/.]\s*(\d{1,2})(?!\d)\s*日?")
_PAREN = re.compile(r"[（(][^）)]*[）)]")
_WEEKDAY = re.compile(r"[（(]\s*(?:星期|週|周)?[一二三四五六日天]\s*[)）]")
_RANGE_SEP = re.compile(r"[－–—‒−\-~～至到]")
_DASH = "－–—‒−\\-~～至到"
_TIME_RANGE = re.compile(rf"(上午|中午|下午|晚上|晚間)?\s*(\d{{1,2}})\s*[:：]\s*(\d{{2}})\s*[{_DASH}]+\s*"
                         rf"(上午|中午|下午|晚上|晚間)?\s*(\d{{1,2}})\s*[:：]\s*(\d{{2}})")
_CLOCK = re.compile(r"^\s*(?:[（(][^)）]{1,4}[)）])?\s*(上午|中午|下午|晚上|晚間)?\s*(\d{1,2})\s*[:：]\s*(\d{2})")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_LAST_DAY = re.compile(r"最後開館日\s*(?:為|：|:)?\s*(\d{3,4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")


# ---------------------------------------------------------------- 頁面

def parse_list(page: str) -> list[dict]:
    """「活動」類別列表的每一則：[{id, title, category, published, url}]（依網站順序，新的在前）。"""
    rows = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        link = re.search(r'<a[^>]+href="([^"]*News_Content\.aspx\?[^"]*\bs=(\d+)[^"]*)"[^>]*>(.*?)</a>', row, re.S)
        day = re.search(r'data-title="發布日期"[^>]*>(.*?)</td>', row, re.S)
        if not link or not day:
            continue
        published = re.search(r"(\d{4})-(\d{2})-(\d{2})", strip_tags(day.group(1)))
        if not published:
            continue
        cat = re.search(r'data-title="類別"[^>]*>(.*?)</td>', row, re.S)
        rows.append({
            "id": link.group(2),
            "title": squash(strip_tags(link.group(3))),
            "category": squash(strip_tags(cat.group(1))) if cat else "",
            "published": date(*map(int, published.groups())),
            "url": f"{BASE}News_Content.aspx?n=8024&s={link.group(2)}",
        })
    if not rows and "CCMS_jGridView" not in page:
        raise ValueError("國家兒童未來館活動列表格式改變（找不到公告列表）")
    return rows


def content_lines(page: str) -> list[str]:
    """公告內文（class="essay"）的每一行文字。"""
    start = page.find('class="essay"')
    if start < 0:
        start = page.find('id="CCMS_Content"')
    if start < 0:
        raise ValueError("國家兒童未來館公告格式改變（找不到內文）")
    start = page.find(">", start) + 1
    ends = [i for i in (page.find(m, start) for m in ('class="area-editor system-info"', 'class="group page-footer"'))
            if i > 0]
    return [ln for ln in strip_tags(page[start:min(ends) if ends else None]).splitlines() if ln.strip()]


def fields(lines: list[str]) -> dict[str, list[str]]:
    """{欄位: [標籤後的文字, 續行…]}；只有時間欄位收續行（逐日時間或分時段）。"""
    out: dict[str, list[str]] = {}
    for i, line in enumerate(lines):
        m = _LINE.match(line)
        if not m or _FIELD_OF[m.group(1)] in out:
            continue
        key = _FIELD_OF[m.group(1)]
        values = [m.group(2).strip()]
        if key == "time":
            for more in lines[i + 1:i + 5]:
                if _LINE.match(more) or not _TIME_MORE.match(more):
                    break
                values.append(more)
        out[key] = values
    return out


def parse_last_day(page: str) -> date | None:
    """參觀資訊的「最後開館日為115年12月27日」-> date(2026, 12, 27)。"""
    m = _LAST_DAY.search(strip_tags(page))
    if not m:
        return None
    year = int(m.group(1))
    try:
        return date(year + 1911 if year < 1911 else year, int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


# ---------------------------------------------------------------- 欄位

def _year(text: str) -> int:
    y = int(text)
    return y + 1911 if y < 1911 else y


def date_tokens(text: str, ref: date) -> list[tuple[date, int, int]]:
    """文字裡的日期（含民國年與沒寫年份的「9月5日」）：[(日期, 起點, 終點)]，後面的日期沿用前面的年份。"""
    out: list[tuple[date, int, int]] = []
    year = None
    for m in _DATE.finditer(text):
        month, day = int(m.group(2)), int(m.group(3))
        if m.group(1):
            year = _year(m.group(1))
        try:
            d = date(year, month, day) if year else infer_year(month, day, ref)
        except ValueError:
            continue
        if d is None:
            continue
        if out and not m.group(1) and d < out[-1][0]:  # 「12月31日、1月2日」跨年
            try:
                d = d.replace(year=d.year + 1)
            except ValueError:
                continue
        out.append((d, m.start(), m.end()))
    return out


def parse_dates(text: str, ref: date) -> list[date] | None:
    """活動日期：「2026年6月27日（六）、6月28日（日）」逐一列出；「2026.3.28（六）－3.29（日）」逐日展開。
    期間超過 MAX_RANGE_DAYS 天時傳回 None（不是單場活動）。"""
    toks = date_tokens(text, ref)
    days: list[date] = []
    for i, (d, start, _end) in enumerate(toks):
        between = _WEEKDAY.sub("", text[toks[i - 1][2]:start]) if i else ""
        if i and _RANGE_SEP.search(between) and not re.search(r"\d{1,2}\s*[:：]\s*\d{2}", between):
            span = (d - toks[i - 1][0]).days
            if span > MAX_RANGE_DAYS:
                return None
            days.extend(toks[i - 1][0] + timedelta(days=n) for n in range(1, span + 1))
        else:
            days.append(d)
    return sorted(set(days))


def _hm(period: str | None, hh: str, mm: str) -> str | None:
    h, m = int(hh), int(mm)
    if period in ("下午", "晚上", "晚間") and h < 12:
        h += 12
    if h > 23 or m > 59:
        return None
    return f"{h:02d}:{m:02d}"


def time_ranges(text: str) -> list[tuple[str, str]]:
    out = []
    for m in _TIME_RANGE.finditer(text):
        start, end = _hm(m.group(1), m.group(2), m.group(3)), _hm(m.group(4) or m.group(1), m.group(5), m.group(6))
        if start and end:
            out.append((start, end))
    return out


def parse_times(values: list[str], ref: date) -> tuple[dict[date, tuple[str, str]], list[tuple[str, str]]]:
    """時間欄位：({日期: (開始, 結束)}, 不分日期的時段)。
    「8月15日（六） 13:30－16:30」這種寫在日期後的時間只屬於那天；其餘（例如「第一時段｜13:00－14:30」）各日通用。"""
    per_day: dict[date, tuple[str, str]] = {}
    common: list[tuple[str, str]] = []
    for value in values:
        value = _PAREN.sub(" ", value)
        ranges = time_ranges(value)
        if not ranges:
            continue
        toks = date_tokens(value, ref)
        if toks and toks[0][1] < _TIME_RANGE.search(value).start():
            for d, _s, _e in toks:
                per_day.setdefault(d, ranges[0])
        else:
            common.extend(r for r in ranges if r not in common)
    return per_day, common


def parse_reg(text: str, ref: date) -> tuple[str | None, str | None]:
    """報名期間 -> (開始, 截止)，ISO 格式到分鐘；沒寫時間時開始為 00:00、截止為 23:59。
    「2026年7月 30日（四） 16:00 起至2026年8月7日（五）15:00 止」「2026/9/21(一)12:00—9/27(日) 23:59截止」。"""
    points = []
    for d, _start, end in date_tokens(text, ref):
        clock = _CLOCK.match(text[end:end + 16])
        after = text[end + (clock.end() if clock else 0):]
        points.append((d, _hm(clock.group(1), clock.group(2), clock.group(3)) if clock else None, after))
    if not points:
        return None, None
    if len(points) == 1:  # 「12月1日（二）10:00起」是開始；「即日起至12月20日止」「12月20日截止」是截止
        d, t, after = points[0]
        if re.match(r"\s*(?:[（(][^)）]{1,4}[)）])?\s*起", after) and "止" not in after:
            return f"{d.isoformat()}T{t or '00:00'}", None
        return None, f"{d.isoformat()}T{t or '23:59'}"
    (d1, t1, _a1), (d2, t2, _a2) = points[0], points[-1]
    return f"{d1.isoformat()}T{t1 or '00:00'}", f"{d2.isoformat()}T{t2 or '23:59'}"


def parse_ages(text: str | None) -> tuple[int | None, int | None, str | None]:
    """「9–12歲（國小中高年級）」「本活動建議年齡為8 –10 歲」-> 以月計的年齡範圍與簡短的文字。"""
    if not text:
        return None, None, None
    m = re.search(rf"(\d{{1,2}})\s*[{_DASH}]\s*(\d{{1,2}})\s*歲", text)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        if lo <= hi:
            return lo * 12, hi * 12 + 11, f"{lo}–{hi}歲"
    m = re.search(r"(\d{1,2})\s*歲\s*(?:以上|起)", text)
    if m:
        return int(m.group(1)) * 12, None, f"{int(m.group(1))}歲以上"
    return None, None, None


def parse_fee(text: str | None) -> tuple[int | None, str | None]:
    if not text:
        return None, None
    if re.search(r"免費|自由入場|免費入場", text):
        return 0, "免費"
    m = re.search(r"(\d[\d,]*)\s*元", text)
    if m:
        fee = int(m.group(1).replace(",", ""))
        return fee, f"NT${fee}"
    return None, truncate(text, 30)


def clean_title(title: str) -> str:
    """去掉標題末尾的報名提示：「…未來島嶼生活 開始報名」「…實驗室 開放報名中！」「…－即日起開始報名」「…｜活動內容公告」。"""
    t = re.sub(r"\s*[｜|]\s*活動內容公告\s*$", "", squash(title))
    t = re.sub(rf"\s*[{_DASH}]?\s*(?:即日起)?\s*(?:開始|開放)?報名(?:中)?\s*[！!]*\s*$", "", t)
    return t.strip() or squash(title)


def clean_place(text: str | None) -> str | None:
    """「國家兒童未來館願景館及尋夢之森（新北市板橋區漢生東路64號）」-> 「願景館及尋夢之森」；只有願景館時為 None。"""
    if not text:
        return None
    t = _PAREN.sub("", text)
    t = re.sub(r"[（(].*$", "", t)  # 沒有收尾的括號
    t = re.sub(r"\s+", "", t).replace("國家兒童未來館", "").strip("：:，,。")
    return None if t in ("", "願景館") else t


def category_of(title: str) -> str:
    if "講座" in title:
        return "專題講座"
    if re.search(r"工作坊|實驗室|自造營|營隊", title):
        return "工作坊"
    return "兒童活動"


def intro(lines: list[str]) -> str | None:
    """內文開頭到第一個欄位或小標（▋）之前的介紹文字；去掉發布日期與電子郵件。"""
    out = []
    for line in lines:
        if _LINE.match(line) or "活動資訊" in line or "報名資訊" in line:
            break
        if line.lstrip().startswith("▋") or line.startswith("發布日期"):
            continue
        out.append(_EMAIL.sub("", line).strip())
    return truncate(" ".join(x for x in out if x), 300)


def status_for(reg_start: str | None, reg_end: str | None, now: str, body: str) -> tuple[str, str]:
    if reg_start and now < reg_start:
        return "upcoming", "尚未開放報名"
    if reg_end and now > reg_end:
        return "closed", "報名截止"
    if reg_start or reg_end:
        return "open", "報名中"
    if re.search(r"自由入場|免報名|自由參加", body):
        return "info", "自由參加"
    return "info", "詳見公告"


def conditions(body: str, date_text: str, sessions: list[tuple[str, str]]) -> str | None:
    parts = []
    if re.search(r"連續參加|連續參與", body + date_text):
        parts.append("須連續參加各日")
    if len(sessions) > 1:
        parts.append(f"分 {len(sessions)} 個時段：" + "、".join(f"{s}–{e}" for s, e in sessions))
    if re.search(r"兒童獨立參與|不開放家長陪同|恕不開放家長", body):
        parts.append("兒童獨立參與（家長不陪同）")
    if "抽籤" in body:
        parts.append("報名人數超過名額時抽籤")
    if re.search(r"藝文(?:活動)?平台", body):
        parts.append("在藝文活動平台報名（連結見公告）")
    return "；".join(parts) or None


# ---------------------------------------------------------------- 組合

def build_events(row: dict, page: str, venue_ids: dict[str, str], today: date, horizon: date,
                 now: datetime, log) -> list[dict]:
    """一則活動公告 -> 近期（today 到 horizon）的場次。"""
    lines = content_lines(page)
    f = fields(lines)
    body = "\n".join(lines)
    title = clean_title((f.get("name") or [row["title"]])[0] or row["title"])
    date_text = (f.get("date") or [""])[0]
    days = parse_dates(date_text, row["published"]) if date_text else []
    if not days:
        log(f"  ! 國家兒童未來館：看不出活動日期，未列出：{row['title']}")
        return []
    place_text = (f.get("place") or [""])[0]
    venue_id = next((vid for key, vid in venue_ids.items() if key in place_text), None)
    if venue_id is None:
        log(f"  ! 國家兒童未來館：活動不在願景館，未列出：{row['title']}（地點：{place_text or '未寫明'}）")
        return []
    per_day, common = parse_times(f.get("time") or [date_text], row["published"])
    if not per_day and not common:
        per_day, common = parse_times([date_text], row["published"])
    # 報名期間多半寫在「報名日期｜」「報名時間｜」，也有寫在「報名方式：」的
    reg_text = next((v[0] for v in (f.get("reg"), f.get("how"), f.get("link")) if v and _DATE.search(v[0])), "")
    reg_start, reg_end = parse_reg(reg_text, row["published"])
    status, status_text = status_for(reg_start, reg_end, now.strftime("%Y-%m-%dT%H:%M"), body)
    lo, hi, age_text = parse_ages((f.get("target") or [None])[0])
    lecture = "講座" in title
    fee, fee_text = parse_fee((f.get("fee") or [None])[0])
    condition = conditions(body, date_text, common)
    events = []
    for day in days:
        if not today <= day <= horizon:
            continue
        start, end = per_day.get(day) or (common and (common[0][0], common[-1][1])) or (None, None)
        events.append({
            "id": f"nc-{row['id']}-{day.isoformat()}-{(start or '').replace(':', '')}",
            "source": SOURCE,
            "venueId": venue_id,
            "kind": "activity",
            "title": title,
            "category": category_of(title),
            "date": day.isoformat(),
            "start": start,
            "end": end,
            "ageText": age_text,
            "ageMin": lo,
            "ageMax": hi,
            "adultOnly": lecture and lo is None,  # 講座以大人為對象（網站歸在「親職講座」）
            "fee": fee,
            "feeText": fee_text,
            "status": status,
            "statusText": status_text,
            "regStart": reg_start,
            "regEnd": reg_end,
            "place": clean_place(place_text),
            "condition": condition,
            "desc": intro(lines),
            "url": row["url"],
        })
    return events


def build_venue(vcfg: dict, last_day: date | None) -> dict:
    """願景館的場館卡片：內容來自設定檔，最後開館日來自參觀資訊頁（讀不到時用設定檔）。"""
    hours = vcfg.get("hours")
    if last_day:
        hours = f"{hours}；最後開館日 {last_day.month}/{last_day.day}（{'一二三四五六日'[last_day.weekday()]}）"
    return {
        "id": vcfg["id"],
        "source": SOURCE,
        "type": "public",
        "kindLabel": vcfg.get("kindLabel"),
        "name": vcfg["name"],
        "district": vcfg.get("district"),
        "address": vcfg.get("address"),
        "phone": vcfg.get("phone"),
        "lat": vcfg.get("lat"),
        "lng": vcfg.get("lng"),
        "hours": hours,
        "fee": vcfg.get("fee"),
        "regRule": vcfg.get("regRule"),
        "regSchedule": [],
        "booking": vcfg.get("booking"),
        "links": [dict(link) for link in vcfg.get("links") or []],
        "calendars": [],
        "closures": [],
        "operator": vcfg.get("operator"),
        "hint": vcfg.get("hint"),
        "checked": vcfg.get("checked"),
        "lastOpenDay": last_day.isoformat() if last_day else None,
        "near": list(vcfg.get("locations") or []),  # 地點分頁由設定檔指定
    }


def config_last_day(vcfg: dict) -> date | None:
    try:
        return date.fromisoformat(vcfg["lastOpenDay"]) if vcfg.get("lastOpenDay") else None
    except ValueError:
        return None


def carry_over(previous: list[dict], cfg: dict) -> list[dict]:
    """抓取失敗時：場館依目前的設定檔重建，最後開館日沿用上次讀到的（沒有時用設定檔）。"""
    vcfg = cfg.get("venue")
    if not vcfg:
        return []
    prev = next((v for v in previous if v.get("id") == vcfg["id"]), {})
    try:
        last = date.fromisoformat(prev["lastOpenDay"]) if prev.get("lastOpenDay") else config_last_day(vcfg)
    except ValueError:
        last = config_last_day(vcfg)
    return [build_venue(vcfg, last)]


def scrape(fx: Fetcher, cfg: dict, today: date, horizon: date, now: datetime, log) -> tuple[list[dict], list[dict]]:
    """(場館, 活動)。場館只有願景館，最後開館日過了以後不列出（由 build 依 lastOpenDay 過濾）。"""
    vcfg = cfg.get("venue")
    venues: list[dict] = []
    if vcfg:
        last = None
        try:
            last = parse_last_day(fx.request(cfg["visitUrl"]))
        except Exception as exc:  # noqa: BLE001 - 參觀資訊只用來確認最後開館日
            log(f"  ! 國家兒童未來館：讀不到願景館參觀資訊（{exc}），最後開館日沿用設定檔")
        if last is None:
            last = config_last_day(vcfg)
        elif last != config_last_day(vcfg):
            log(f"  願景館參觀資訊的最後開館日為 {last.isoformat()}（設定檔為 {vcfg.get('lastOpenDay')}）")
        venues.append(build_venue(vcfg, last))
    venue_ids = {key: vcfg["id"] for key in (vcfg or {}).get("keywords") or []}

    rows = parse_list(fx.request(cfg["listUrl"]))
    since = today - timedelta(days=cfg.get("lookbackDays", 90))
    recent = [r for r in rows if r["published"] >= since and not any(k in r["title"] for k in SKIP_TITLES)]
    events: list[dict] = []
    for row in recent:
        events.extend(build_events(row, fx.request(row["url"]), venue_ids, today, horizon, now, log))
    log(f"  國家兒童未來館：活動公告 {len(rows)} 則，近 {cfg.get('lookbackDays', 90)} 天發布 {len(recent)} 則，"
        f"近期場次 {len(events)} 場")
    for v in venues:
        closed = v["lastOpenDay"] and v["lastOpenDay"] < today.isoformat()
        log(f"  {v['name']}：最後開館日 {v['lastOpenDay'] or '未公告'}" + ("（已過，不再列出）" if closed else ""))
    return venues, events
