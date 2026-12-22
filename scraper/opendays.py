"""開放日推算：網站「場館資訊」的「今天／明天開放」用到的資料。

每個場館寫出：
- openDays：每週固定開放的星期（0=週日 … 6=週六），由開放時間的文字判讀；判讀不出時不寫，網站顯示「請查官網」。
- onHolidays：國定假日的開放方式。open 照常開放（週一休館的館逢國定假日也開放）、closed 休館、
  weekly 依每週的開放日；文字沒有寫到時不寫，網站在國定假日顯示「請查官網」。
- closures：特別休館日。除了各來源讀到的休館日，另外依國定假日、每月固定休館日與設定檔加上。
- halfDays：只開上午或只開下午的星期，例如新北市親子館多數週日只開上午 → {"0": "am"}；
  由開放時間的文字判讀，整天開放或判讀不出時不寫（網站的「開放查詢」選上午、下午時用到）。

國定假日取自新北市資料開放平台的「政府行政機關辦公日曆表」（行政院人事行政總處公告的辦公日曆）。
設定檔可用 openDays、onHolidays、closedOn、afterHoliday、closedRules、closedDates 補充或修正判讀結果。
"""
from __future__ import annotations

import re
from datetime import date, timedelta

DAY_CHARS = "日一二三四五六"
_D = "[一二三四五六日天]"
_PFX = r"(?:週|周|星期|禮拜)"
_SEP = r"(?:至|到|~|～|－|—|–|-)"
_TIME = r"\d{1,2}\s*[:：]\s*\d{2}"
# 休館的星期：「週一休館」「週一及國定假日休館」「每週一、二公休」
_CLOSED_DAYS = re.compile(
    rf"{_PFX}({_D}(?:\s*[、及和與]\s*{_PFX}?{_D})*)\s*(?:[及、與和]\s*國定(?:例)?假日)?\s*(?:休館|公休|休息|休園|閉館|不開放)")
# 開放的星期：範圍「週二至週日」與列舉「每週三、六、日」「週六、週日」
_RANGE = re.compile(rf"{_PFX}({_D})\s*{_SEP}\s*{_PFX}?({_D})")
_LIST = re.compile(rf"{_PFX}({_D}(?:\s*[、及和與]\s*{_PFX}?{_D})*)")
# 延長開放的說明（「週六延長至 20:30」「週五、週六至 22:00」）不是開放日
_EXTEND = re.compile(rf"^\s*(?:延長|至\s*{_TIME}|開放至)")
_EVERY_DAY = re.compile(r"每日|每天|天天|全年無休|週一至週日|周一至周日|星期一至星期日")
_HOLIDAY_OPEN = re.compile(rf"國定(?:例)?假日[^；;。]{{0,14}}?照常(?:開放|開館|營業)|週末及國定(?:例)?假日\s*{_TIME}|國定(?:例)?假日\s*{_TIME}")
_HOLIDAY_CLOSED = re.compile(r"國定(?:例)?假日\s*(?:休館|休息|休園|公休|不開放)")
_AFTER_HOLIDAY = re.compile(r"(?:連續假(?:日|期)|假期)結束後一?日休館|次日休館")
_MONTHLY = re.compile(rf"每月第\s*([一二三四1-4])\s*個?\s*{_PFX}({_D})")
HOLIDAY_TOKENS = (("除夕", re.compile(r"除夕")), ("初一", re.compile(r"初一")),
                  ("和平紀念日", re.compile(r"228|二二八|和平紀念日")))


def _wd(ch: str) -> int:
    return 0 if ch in "日天" else DAY_CHARS.index(ch)


def _days(spec: str) -> set[int]:
    return {_wd(c) for c in re.findall(_D, spec)}


# ---------------------------------------------------------------- 上午、下午

_FULLWIDTH = str.maketrans("０１２３４５６７８９：", "0123456789:")
# 星期的範圍或列舉（「週二至週六」「星期六、日」「週三、六、日」）：之後到下一個星期之前的文字是這些星期的時間
_SPEC = re.compile(rf"{_PFX}{_D}(?:\s*{_SEP}\s*{_PFX}?{_D}|(?:\s*[、及和與]\s*{_PFX}?{_D})*)")
# 時段「09:00–12:00」「上午9:00到下午5:00」「9-12」「上午09：00至中午12：00」
_SPAN = re.compile(r"(上午|下午|中午|晚上)?\s*(\d{1,2})(?:\s*:\s*(\d{2}))?\s*(?:點|時)?\s*(?:-|－|—|–|~|～|至|到)\s*"
                   r"([^\d\s；;，,、。]{0,3}?)\s*(\d{1,2})(?:\s*:\s*(\d{2}))?")
_BARE_HALF = re.compile(r"^\s*[:：]?\s*(上午|下午)\s*(?:[；;，,。、]|$)")  # 「週日上午；」
_HALF_CLOSED = re.compile(r"(上午|下午)(?:時間)?\s*(?:(?:與|及|和|、)[^。；;，,]*?)?(?:休館|公休|休息|休園|不開放)")
NOON, AFTERNOON = 12 * 60, 13 * 60  # 上午：12:00 前開始的時段；下午：13:00 後才結束的時段


def _minutes(mark: str, hour: int, minute: int) -> int:
    if any(m in mark for m in ("下午", "晚上")) and hour < 12:
        hour += 12
    return hour * 60 + minute


def parse_halves(text: str | None) -> dict[str, str]:
    """開放時間文字 -> 只開上午（am）或只開下午（pm）的星期，例如 {"0": "am"}；整天開放與判讀不出的星期不列。

    星期後面的文字是那些星期的時段（第一個星期之前的文字適用每一天）；12:00 前開始的時段算上午、
    13:00 後才結束的時段算下午。「週日上午」「週日下午公休」「週日下午時間與週一休館」這類說明也算。
    括號裡的文字（場地清潔、寒暑假時段、最晚入館時間）不算。"""
    if not text:
        return {}
    t = re.sub(r"（[^）]*）|\([^)]*\)", " ", text.translate(_FULLWIDTH))
    t = re.sub(r"\s+", " ", t)
    specs = list(_SPEC.finditer(t))
    info = {d: {"am": False, "pm": False, "seen": False, "no_am": False, "no_pm": False} for d in range(7)}

    def apply(days: set[int], seg: str, region: str) -> None:
        spans = list(_SPAN.finditer(seg))
        for d in days:
            x = info[d]
            for m in spans:
                start = _minutes(m.group(1) or "", int(m.group(2)), int(m.group(3) or 0))
                end = _minutes(m.group(4) or "", int(m.group(5)), int(m.group(6) or 0))
                if end <= start and end < NOON:  # 「9:00–5:00」
                    end += 12 * 60
                x["am"] |= start < NOON
                x["pm"] |= end > AFTERNOON
                x["seen"] = True
            bare = _BARE_HALF.match(seg)
            if not spans and bare:
                x["am" if bare.group(1) == "上午" else "pm"] = True
                x["seen"] = True
            for m in _HALF_CLOSED.finditer(region):
                x["no_am" if m.group(1) == "上午" else "no_pm"] = True

    first = specs[0].start() if specs else len(t)
    apply(set(range(7)), t[:first], "")
    for i, m in enumerate(specs):
        spec = m.group(0)
        r = _RANGE.match(spec)
        if r:
            a, b = _wd(r.group(1)), _wd(r.group(2))
            days = {a}
            while a != b:
                a = (a + 1) % 7
                days.add(a)
        else:
            days = _days(spec)
        nxt = specs[i + 1].start() if i + 1 < len(specs) else len(t)
        seg = t[m.end():nxt]
        region = seg
        if i + 1 < len(specs) and re.search(r"(?:與|及|和|、)\s*$", seg):  # 「週日下午時間與週一休館」
            region = t[m.end():specs[i + 2].start() if i + 2 < len(specs) else len(t)]
        apply(days, seg, region)
    out = {}
    for d, x in info.items():
        if not x["seen"] and not (x["no_am"] or x["no_pm"]):
            continue
        am = (x["am"] or not x["seen"]) and not x["no_am"]
        pm = (x["pm"] or not x["seen"]) and not x["no_pm"]
        if am != pm:
            out[str(d)] = "am" if am else "pm"
    return out


def parse_hours(text: str | None) -> dict:
    """開放時間文字 -> {openDays, onHolidays, closedOn, afterHoliday, rules, halfDays}（判讀不出的項目為 None 或空）。"""
    out = {"openDays": None, "onHolidays": None, "closedOn": [], "afterHoliday": False, "rules": [], "halfDays": {}}
    if not text:
        return out
    t = re.sub(r"\s+", " ", text)
    for m in _MONTHLY.finditer(t):  # 每月第一個週一休館：不是每週固定休館，先拿掉再找每週的休館日
        nth = "一二三四".find(m.group(1)) + 1 if m.group(1) in "一二三四" else int(m.group(1))
        out["rules"].append({"nth": nth, "weekday": _wd(m.group(2))})
    rest = _MONTHLY.sub(" ", t)
    closed: set[int] = set()
    for m in _CLOSED_DAYS.finditer(rest):
        closed |= _days(m.group(1))
    rest = _CLOSED_DAYS.sub(" ", rest)
    rest = re.sub(r"（[^）]*）|\([^)]*\)", lambda m: m.group(0) if re.search(_PFX + _D + r"\s*" + _SEP, m.group(0)) else " ", rest)
    opened: set[int] = set()
    if _EVERY_DAY.search(rest):
        opened |= set(range(7))
    if "平日" in rest:
        opened |= {1, 2, 3, 4, 5}
    if "週末" in rest or "周末" in rest:
        opened |= {0, 6}
    for m in _RANGE.finditer(rest):
        a, b = _wd(m.group(1)), _wd(m.group(2))
        d = a
        opened.add(d)
        while d != b:
            d = (d + 1) % 7
            opened.add(d)
    rest = _RANGE.sub(" ", rest)
    for m in _LIST.finditer(rest):
        if _EXTEND.match(rest[m.end():m.end() + 12]):
            continue
        opened |= _days(m.group(1))
    if opened:
        out["openDays"] = sorted(opened - closed)
    elif closed and re.search(_TIME, t):  # 「09:00–18:00；週一公休」：其餘每天開放
        out["openDays"] = sorted(set(range(7)) - closed)
    if _HOLIDAY_OPEN.search(t):
        out["onHolidays"] = "open"
    elif _HOLIDAY_CLOSED.search(t):
        out["onHolidays"] = "closed"
    elif _EVERY_DAY.search(t) and not re.search(r"國定(?:例)?假日", t):
        out["onHolidays"] = "open"
    out["closedOn"] = [name for name, pat in HOLIDAY_TOKENS if pat.search(t)]
    out["afterHoliday"] = bool(_AFTER_HOLIDAY.search(t))
    if out["openDays"]:
        out["halfDays"] = {d: h for d, h in parse_halves(text).items() if int(d) in out["openDays"]}
    return out


# ---------------------------------------------------------------- 國定假日

HOLIDAY_CATEGORIES = {"放假之紀念日及節日", "補假", "調整放假日"}  # 不含週末、補行上班日與只有特定對象放假的節日
CN_NUM = "一二三四五六七八九十"


def holidays_from_rows(rows: list[dict], start: date, end: date) -> list[dict]:
    """辦公日曆表 -> [{date, name}]（start..end 之間全國放假的日子；春節標出初幾）。"""
    days: dict[date, dict] = {}
    for r in rows:
        raw = re.sub(r"\D", "", str(r.get("date") or ""))
        if len(raw) != 8 or str(r.get("isholiday") or "").strip() != "是":
            continue
        if (r.get("holidaycategory") or "").strip() not in HOLIDAY_CATEGORIES:
            continue
        d = date(int(raw[:4]), int(raw[4:6]), int(raw[6:]))
        name = (r.get("name") or "").strip() or (r.get("description") or "").strip() or "國定假日"
        days[d] = {"date": d, "name": name[:20]}
    eve = None
    for d in sorted(days):
        if "除夕" in days[d]["name"]:
            eve = d
        elif days[d]["name"] == "春節" and eve and 1 <= (d - eve).days <= len(CN_NUM):
            days[d]["name"] = f"春節（初{CN_NUM[(d - eve).days - 1]}）"
    return [{"date": d.isoformat(), "name": days[d]["name"]} for d in sorted(days) if start <= d <= end]


def fetch_holidays(fx, cfg: dict, start: date, end: date, log) -> list[dict]:
    """讀取辦公日曆表（依日期排列、分頁）；資料沒有涵蓋到 start 時視為失敗。"""
    rows: list[dict] = []
    size = int(cfg.get("pageSize", 1000))
    for page in range(int(cfg.get("maxPages", 6))):
        batch = fx.get_json(cfg["url"].format(page=page, size=size))
        if not isinstance(batch, list):
            raise ValueError("辦公日曆表格式不符")
        rows.extend(batch)
        if len(batch) < size:
            break
    latest = max((re.sub(r"\D", "", str(r.get("date") or "")) for r in rows), default="")
    if latest < start.strftime("%Y%m%d"):
        raise ValueError(f"辦公日曆表只到 {latest or '（空白）'}")
    found = holidays_from_rows(rows, start, end)
    log(f"  國定假日 {len(found)} 天（{start.isoformat()} 至 {end.isoformat()}）")
    return found


# ---------------------------------------------------------------- 套用到場館

def _nth_weekday(year: int, month: int, nth: int, weekday: int) -> date | None:
    d = date(year, month, 1)
    shift = (weekday - (d.isoweekday() % 7)) % 7
    d += timedelta(days=shift + 7 * (nth - 1))
    return d if d.month == month else None


def annotate(venue: dict, holidays: list[dict], start: date, end: date) -> dict:
    """依開放時間文字與設定檔補上 openDays、onHolidays 與推算出的休館日（start..end）。"""
    parsed = parse_hours(venue.get("hours"))
    open_days = venue.get("openDays", parsed["openDays"])
    rule = venue.get("onHolidays", parsed["onHolidays"])
    closed_on = venue.get("closedOn", parsed["closedOn"]) or []
    after = venue.get("afterHoliday", parsed["afterHoliday"])
    rules = venue.get("closedRules") or [dict(r, text=f"每月第{CN_NUM[r['nth'] - 1]}個週{DAY_CHARS[r['weekday']]}休館")
                                         for r in parsed["rules"]]
    closed_dates = venue.get("closedDates") or []
    venue["openDays"] = sorted(set(open_days)) if open_days is not None else None
    venue["onHolidays"] = rule
    # 只開上午或下午的星期：設定檔的 halfDays 優先；開放日由設定檔指定時，依開放時間的文字重新判讀
    halves = venue.get("halfDays")
    if halves is None:
        halves = parse_halves(venue.get("hours"))
    halves = {str(d): h for d, h in halves.items() if venue["openDays"] and int(d) in venue["openDays"]}
    if halves:
        venue["halfDays"] = halves
    else:
        venue.pop("halfDays", None)
    for key in ("closedOn", "afterHoliday", "closedRules", "closedDates"):
        venue.pop(key, None)

    closures = list(venue.get("closures") or [])
    have = {c["date"] for c in closures}
    extra: list[dict] = []
    hol = {h["date"]: h["name"] for h in holidays}
    for iso, name in hol.items():
        # closedOn 只比對節日當天（「和平紀念日補假」不算）；國定假日休館的館則補假日也休館
        if rule == "closed" or ("補假" not in name and any(tok in name for tok in closed_on)):
            extra.append({"date": iso, "text": f"{name}休館"})
    month = date(start.year, start.month, 1)
    while month <= end:
        for r in rules:
            d = _nth_weekday(month.year, month.month, int(r["nth"]), int(r["weekday"]))
            if d and start <= d <= end:
                extra.append({"date": d.isoformat(), "text": r.get("text") or "休館"})
        month = date(month.year + (month.month == 12), month.month % 12 + 1, 1)
    for c in closed_dates:  # 設定檔的臨時休館（例如換展），過了就不再列出
        d, last = date.fromisoformat(c["from"]), date.fromisoformat(c.get("to") or c["from"])
        while d <= last:
            if start <= d <= end:
                extra.append({"date": d.isoformat(), "text": c["text"]})
            d += timedelta(days=1)
    if after and rule == "open" and venue["openDays"]:
        # 週一休館、國定假日照常開放的館：連續假期中有開放原本的休館日時，假期結束後一天休館
        off = lambda d: d.isoformat() in hol or d.isoweekday() in (6, 7)  # noqa: E731
        d = start - timedelta(days=10)
        while d <= end:
            if off(d):
                run = [d]
                while off(run[-1] + timedelta(days=1)):
                    run.append(run[-1] + timedelta(days=1))
                nxt = run[-1] + timedelta(days=1)
                if any(x.isoformat() in hol and x.isoweekday() % 7 not in venue["openDays"] for x in run) \
                        and nxt.isoweekday() % 7 in venue["openDays"] and start <= nxt <= end:
                    extra.append({"date": nxt.isoformat(), "text": "連續假期後休館"})
                d = nxt
            else:
                d += timedelta(days=1)
    for c in extra:
        if c["date"] not in have:
            have.add(c["date"])
            closures.append(c)
    venue["closures"] = sorted(closures, key=lambda c: c["date"])
    return venue
