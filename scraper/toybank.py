"""新北市玩具銀行「玩聚窩」（toybank.ntpc.gov.tw）：入館須知、主題特展與官網的活動報報。

  POST https://toybank.ntpc.gov.tw/toybank/model/model_playground.php  {"action": "content"}
       玩聚窩專區的內容（官網 playground.php 載入後也是向這裡取得）：入館須知、主題特展與共玩課程
  POST https://toybank.ntpc.gov.tw/toybank/model/model_event.php       {"action": "list", "type": 0, "p": 1}
       活動報報第 1 頁（最新 10 則）

玩聚窩（新北市板橋區縣民大道二段88號3樓）每週三、六、日開館，分上午場與下午場，免費入館、採事前預約：
每週二晚上在玩具銀行臉書粉專公布當週的入館預約表單，預約額滿時可現場排隊。預約表單只公布在臉書貼文，
本站讀不到，所以不顯示各場次是否額滿。場館卡片的開放時間、入館方式與人數每次更新時依官網入館須知產生；
官網讀不到或寫法改變時，改用設定檔（toybank.venue）的內容並在更新紀錄提示。所屬的地點分頁由設定檔指定。

活動報報只收錄在玩聚窩舉辦的「親子活動」類；期間超過 MAX_RANGE_DAYS 天的系列課程沒有逐日的場次，不列出
（在更新紀錄提示）。公告裡的電子郵件不收錄。
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta

from .common import Fetcher, squash, strip_tags, truncate

BASE = "https://toybank.ntpc.gov.tw/toybank/"
SOURCE = "toybank"
MAX_RANGE_DAYS = 14
KID_TYPE = 3  # 活動報報的類別：1 宣傳活動、2 募資活動、3 親子活動、4 培訓活動
WEEKDAYS = "一二三四五六日"

_CLOCK = r"(\d{1,2})\s*[:：]\s*(\d{2})"
_SESSION = re.compile(r"(上午場|下午場|晚上場|早場|午場|晚場)\s*" + _CLOCK + r"\s*[-–~～至]\s*" + _CLOCK +
                      r"(?:[^\d\n]{0,12}?最晚入(?:場|館)(?:時間)?(?:為|是)?\s*" + _CLOCK + r")?")
_DAYS = re.compile(r"每週([一二三四五六日、]+)開館")
_ONLINE = re.compile(r"網路預約(?:開放)?\s*(\d+)\s*人")
_ONSITE = re.compile(r"現場排隊(?:開放)?\s*(\d+)\s*人")
_POST = re.compile(r"每週([一二三四五六日])\s*(早上|上午|中午|下午|晚上)?\s*(\d{1,2})\s*(?:點|時)")
_YMD = re.compile(r"(\d{4})\s*[/.\-年]\s*(\d{1,2})\s*[/.\-月]\s*(\d{1,2})")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_URL = re.compile(r"https?://\S+")


def _post(fx: Fetcher, path: str, body: dict) -> list[dict]:
    """官網的資料介面：POST JSON，回傳 {"status": 1, "result": [...]}。"""
    text = fx.request(BASE + path, json_body=body, headers={"Referer": BASE + "playground.php"})
    data = json.loads(text.lstrip("\ufeff"))
    if not isinstance(data, dict) or str(data.get("status")) != "1" or not isinstance(data.get("result"), list):
        raise ValueError(f"玩具銀行 {path} 回應格式改變")
    return data["result"]


def html_lines(fragment: str | None) -> list[str]:
    """HTML 片段 -> 去掉空白行的文字行。"""
    text = re.sub(r"(?i)<br\s*/?>|</(?:p|div|li|h\d|tr)>", "\n", fragment or "")
    return [line for line in (squash(strip_tags(x)) for x in text.split("\n")) if line]


def _hm(h: str, m: str) -> str:
    return f"{int(h):02d}:{m}"


def parse_rules(lines: list[str]) -> dict:
    """入館須知 -> 開館日、場次、人數、預約表單公布時間等（讀不到的項目不放）。"""
    text = "\n".join(lines)
    out: dict = {}
    m = _DAYS.search(text)
    if m:
        days = [d for d in m.group(1) if d in WEEKDAYS]
        if days:
            out["days"] = days
    sessions = []
    for s in _SESSION.finditer(text):
        label, h1, m1, h2, m2, h3, m3 = s.groups()
        sessions.append({"label": label, "start": _hm(h1, m1), "end": _hm(h2, m2),
                         "last": _hm(h3, m3) if h3 else None})
    if sessions:
        out["sessions"] = sessions
    for key, pattern in (("online", _ONLINE), ("onsite", _ONSITE)):
        m = pattern.search(text)
        if m:
            out[key] = int(m.group(1))
    m = _POST.search(text)
    if m and "表單" in text:
        out["post"] = f"每週{m.group(1)}{m.group(2) or ''} {int(m.group(3))} 點"
    out["noRefill"] = bool(re.search(r"只出不進|不另行?遞補", text))
    out["socks"] = "襪" in text
    for i, line in enumerate(lines[:-1]):
        if line == "本館地點":
            out["address"] = re.sub(r"\s+", "", re.sub(r"[（(].*$", "", lines[i + 1]))
            break
    return out


def hours_text(rules: dict) -> str | None:
    if not rules.get("days") or not rules.get("sessions"):
        return None
    parts = [f"{s['label']} {s['start']}–{s['end']}" + (f"（最晚 {s['last']} 入館）" if s["last"] else "")
             for s in rules["sessions"]]
    return f"每週{'、'.join(rules['days'])}：" + "、".join(parts)


def reg_text(rules: dict) -> str | None:
    if not rules.get("post") or not rules.get("online"):
        return None
    text = f"事前預約：{rules['post']}在玩具銀行臉書粉專公布當週的入館預約表單；每場網路預約 {rules['online']} 人"
    if rules.get("onsite"):
        text += f"、現場排隊 {rules['onsite']} 人（預約額滿時可現場排隊）"
    if rules.get("noRefill"):
        text += "，額滿後只出不進、不另遞補"
    return text


def _ymd(m: re.Match) -> date | None:
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _after(lines: list[str], heading: str) -> str | None:
    for i, line in enumerate(lines[:-1]):
        if line == heading:
            return lines[i + 1]
    return None


def parse_theme(lines: list[str]) -> dict | None:
    """主題特展：展名、展期、主題導覽與共玩課程的時間（讀不到展名或展期時回傳 None）。"""
    title = next((m.group(0) for line in lines[:3] for m in [re.search(r"《[^》]+》", line)] if m), None)
    period = _after(lines, "展覽時間") or ""
    days = [d for d in (_ymd(m) for m in _YMD.finditer(period)) if d]
    if not title or len(days) < 2:
        return None
    return {"title": title, "start": days[0], "end": days[1],
            "guide": _after(lines, "主題導覽"), "classes": _after(lines, "共玩課程")}


def _md(d: date) -> str:
    return f"{d.month}/{d.day}"


def theme_text(theme: dict | None, today: date) -> str | None:
    """場館卡片的「特色」：展出中（或即將開展）的主題特展，以及展期內的導覽與共玩課程。"""
    if not theme or theme["end"] < today:
        return None
    start, end = theme["start"], theme["end"]
    span = f"{start.year}/{_md(start)}–{_md(end) if end.year == start.year else f'{end.year}/{_md(end)}'}"
    parts = [f"主題特展{theme['title']}（{span}）"]
    if theme.get("guide"):
        parts.append(f"主題導覽 {theme['guide']}")
    if theme.get("classes"):
        parts.append(f"共玩課程 {theme['classes']}（名額有限，入館時向服務台報名）")
    return "；".join(parts)


def build_venue(vcfg: dict, rules: dict | None, theme: dict | None, today: date) -> dict:
    """玩聚窩的場館卡片。rules 為 None（讀不到入館須知）或缺項目時，開放時間與入館方式改用設定檔。"""
    rules = rules or {}
    hours, reg = hours_text(rules), reg_text(rules)
    live = bool(hours and reg)
    return {
        "id": vcfg["id"],
        "source": SOURCE,
        "type": "public",
        "kindLabel": vcfg.get("kindLabel"),
        "city": vcfg.get("city"),
        "name": vcfg["name"],
        "district": vcfg.get("district"),
        "address": vcfg.get("address"),
        "phone": vcfg.get("phone"),
        "lat": vcfg.get("lat"),
        "lng": vcfg.get("lng"),
        "hours": hours or vcfg.get("hours"),
        "fee": vcfg.get("fee"),
        "regRule": reg or vcfg.get("regRule"),
        "regSchedule": [],
        "booking": vcfg.get("booking"),
        "links": [dict(link) for link in vcfg.get("links") or []],
        "calendars": [],
        "closures": [],
        "operator": vcfg.get("operator"),
        "notes": theme_text(theme, today),
        "hint": vcfg.get("hint"),
        # 開放時間與入館方式取自官網時不顯示查核日期；改用設定檔的內容時才註明人工查核的日期
        "checked": None if live else vcfg.get("checked"),
        "near": list(vcfg.get("locations") or []),  # 地點分頁由設定檔指定
    }


def compare_rules(rules: dict, vcfg: dict, log) -> None:
    """官網入館須知與設定檔不同的地方寫進更新紀錄（網站以官網為準）。"""
    hours, reg = hours_text(rules), reg_text(rules)
    if not hours:
        log("  ! 玩聚窩：入館須知看不出開館日與場次，開放時間改用設定檔")
    elif hours != vcfg.get("hours"):
        log(f"  玩聚窩：官網開放時間為「{hours}」（設定檔為「{vcfg.get('hours')}」）")
    if not reg:
        log("  ! 玩聚窩：入館須知看不出預約方式與人數，入館方式改用設定檔")
    elif reg != vcfg.get("regRule"):
        log(f"  玩聚窩：官網入館方式為「{reg}」（設定檔為「{vcfg.get('regRule')}」）")
    if rules.get("address") and rules["address"] != re.sub(r"\s+", "", vcfg.get("address") or ""):
        log(f"  ! 玩聚窩：官網地點為「{rules['address']}」，與設定檔「{vcfg.get('address')}」不同")
    if rules and not rules.get("socks"):
        log("  玩聚窩：入館須知沒有再提到穿襪子，請檢查設定檔的提醒是否仍正確")


# ---------------------------------------------------------------- 活動報報

def _dt(text: str | None) -> datetime | None:
    try:
        return datetime.strptime((text or "").strip(), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def _clock(dt: datetime, *, end: bool = False) -> str | None:
    """00:00 開始或 23:xx 結束代表沒寫時間。"""
    if (not end and (dt.hour, dt.minute) == (0, 0)) or (end and dt.hour == 23):
        return None
    return dt.strftime("%H:%M")


def status_of(row: dict, now: datetime) -> tuple[str, str, int | None]:
    """(status, statusText, remaining)。官網報名（ev_sign_up = 1）才有報名期間與剩餘名額。"""
    way = str(row.get("ev_sign_up_way"))
    now = now.replace(tzinfo=None)  # 官網的時間是臺灣時間、不帶時區
    if str(row.get("ev_sign_up")) == "1":
        start, end = _dt(row.get("ev_signStart")), _dt(row.get("ev_signEnd"))
        if start and now < start:
            return "upcoming", "尚未開放報名", None
        if end and now > end:
            return "closed", "報名截止", None
        if way == "0":
            try:
                left = int(row.get("count"))
            except (TypeError, ValueError):
                left = None
            if left is not None and left <= 0:
                return "full", "額滿", 0
            return "open", "報名中", left
        return "onsite", "現場報名", None
    if way == "1":
        return "onsite", "現場報名", None
    if way == "0":
        return "info", "不用報名", None
    return "info", "詳見公告", None


def event_days(start: datetime, end: datetime, open_days: list[str] | None) -> list[date] | None:
    """活動的日期；期間超過 MAX_RANGE_DAYS 天回傳 None。多日的活動只列玩聚窩有開館的日子。"""
    first, last = start.date(), max(end.date(), start.date())
    if (last - first).days >= MAX_RANGE_DAYS:
        return None
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    if len(days) > 1 and open_days:
        days = [d for d in days if WEEKDAYS[d.weekday()] in open_days]
    return days


def event_desc(row: dict) -> str | None:
    lines = html_lines(row.get("ev_content"))
    text = " ".join(lines) or squash(strip_tags(row.get("ev_con")))
    text = _URL.sub("", _EMAIL.sub("", text))
    return truncate(squash(text), 200) or None


def build_events(rows: list[dict], vcfg: dict, open_days: list[str] | None, today: date, horizon: date,
                 now: datetime, log) -> list[dict]:
    """活動報報 -> 玩聚窩的近期親子活動（today 到 horizon）。"""
    keywords = vcfg.get("keywords") or ["玩聚窩"]
    events: list[dict] = []
    for row in rows:
        if str(row.get("ev_type")) != str(KID_TYPE) or str(row.get("ev_post_del") or "0") != "0":
            continue
        title = squash(row.get("ev_title"))
        if not any(k in (row.get("ev_address") or "") for k in keywords):
            continue
        start, end = _dt(row.get("ev_dateStart")), _dt(row.get("ev_dateEnd"))
        if not start or not title:
            continue
        days = event_days(start, end or start, open_days)
        if days is None:
            if (end or start).date() >= today:
                log(f"  ! 玩聚窩：活動期間超過 {MAX_RANGE_DAYS} 天，沒有逐日的場次，未列出：{title}")
            continue
        status, status_text, remaining = status_of(row, now)
        body = " ".join(html_lines(row.get("ev_content")))
        single = len(days) == 1
        for day in days:
            if not today <= day <= horizon:
                continue
            t1 = _clock(start) if single else None
            t2 = _clock(end, end=True) if single and end else None
            events.append({
                "id": f"tb-{row['ev_id']}-{day.isoformat()}-{(t1 or '').replace(':', '')}",
                "source": SOURCE,
                "venueId": vcfg["id"],
                "kind": "activity",
                "title": title,
                "category": "親子活動",
                "date": day.isoformat(),
                "start": t1,
                "end": t2,
                "ageText": None,
                "ageMin": None,
                "ageMax": None,
                "fee": 0 if "免費" in body else None,
                "feeText": "免費" if "免費" in body else "詳見公告",
                "status": status,
                "statusText": status_text,
                "remaining": remaining,
                "condition": "活動在館內舉行，須先取得入館資格（網路預約或現場排隊）",
                "desc": event_desc(row),
                "url": f"{BASE}event.php?id={row['ev_id']}&page=content",
            })
    return events


# ---------------------------------------------------------------- 抓取

def carry_over(previous: list[dict], cfg: dict) -> list[dict]:
    """抓取失敗時：場館依目前的設定檔重建，開放時間與入館方式沿用上次從官網讀到的（主題特展不沿用，以免展期已過）。"""
    vcfg = cfg.get("venue")
    if not vcfg:
        return []
    venue = build_venue(vcfg, None, None, date.min)
    prev = next((v for v in previous if v.get("id") == vcfg["id"]), {})
    for key in ("hours", "regRule", "checked"):
        if key in prev:
            venue[key] = prev[key]
    return [venue]


def scrape(fx: Fetcher, cfg: dict, today: date, horizon: date, now: datetime, log) -> tuple[list[dict], list[dict]]:
    """(場館, 活動)。入館須知讀不到時場館改用設定檔的內容，活動報報讀不到則整個來源失敗。"""
    vcfg = cfg["venue"]
    rules: dict | None = None
    theme: dict | None = None
    try:
        page = _post(fx, "model/model_playground.php", {"action": "content"})
        if not page:
            raise ValueError("沒有玩聚窩專區的內容")
        rules = parse_rules(html_lines(page[0].get("pg_rule_content")))
        theme = parse_theme(html_lines(page[0].get("pg_class_content")))
        compare_rules(rules, vcfg, log)
    except Exception as exc:  # noqa: BLE001 - 入館須知讀不到時改用設定檔
        log(f"  ! 玩聚窩：讀不到官網入館須知（{exc}），開放時間與入館方式改用設定檔")
    venue = build_venue(vcfg, rules, theme, today)
    if theme:
        log(f"  玩聚窩主題特展：{theme['title']} {theme['start'].isoformat()}～{theme['end'].isoformat()}"
            + ("（已結束，不顯示）" if theme["end"] < today else ""))

    rows = _post(fx, "model/model_event.php", {"action": "list", "type": 0, "p": 1})
    events = build_events(rows, vcfg, (rules or {}).get("days"), today, horizon, now, log)
    log(f"  玩聚窩：活動報報 {len(rows)} 則，近期場次 {len(events)} 場")
    return [venue], events
