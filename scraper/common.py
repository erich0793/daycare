"""Shared helpers: polite HTTP fetching, geography, text cleaning and age parsing."""
from __future__ import annotations

import gzip
import html
import json
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

TW = timezone(timedelta(hours=8))
USER_AGENT = "Mozilla/5.0 (compatible; daycare-activity-bot/1.0)"


class FetchError(RuntimeError):
    """Raised when a remote resource cannot be fetched after retries."""


class Fetcher:
    """Small urllib wrapper with per-host throttling and retries."""

    def __init__(self, min_interval: float = 0.6, timeout: float = 30, retries: int = 3):
        self.min_interval = min_interval
        self.timeout = timeout
        self.retries = retries
        self._last: dict[str, float] = {}
        self.count = 0

    def _throttle(self, host: str) -> None:
        wait = self._last.get(host, 0.0) + self.min_interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)

    def request(self, url: str, *, form: dict | None = None, json_body=None,
                headers: dict | None = None) -> str:
        host = urllib.parse.urlsplit(url).netloc
        hdrs = {
            "User-Agent": USER_AGENT,
            "Accept-Language": "zh-TW,zh;q=0.9",
            "Accept-Encoding": "gzip",
        }
        body = None
        if json_body is not None:
            body = json.dumps(json_body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
            hdrs["Accept"] = "application/json"
        elif form is not None:
            body = urllib.parse.urlencode(form).encode("utf-8")
            hdrs["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
        if headers:
            hdrs.update(headers)

        last_err: Exception | None = None
        for attempt in range(self.retries):
            self._throttle(host)
            try:
                req = urllib.request.Request(url, data=body, headers=hdrs)
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    raw = resp.read()
                    if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                        raw = gzip.decompress(raw)
                    charset = resp.headers.get_content_charset() or "utf-8"
                self._last[host] = time.monotonic()
                self.count += 1
                return raw.decode(charset, errors="replace")
            except urllib.error.HTTPError as exc:
                self._last[host] = time.monotonic()
                last_err = exc
                # 4xx（429 除外）與轉址迴圈（3xx，多半是網站的防護驗證）重試也不會成功，不再重複請求
                if 300 <= exc.code < 500 and exc.code != 429:
                    break
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
                self._last[host] = time.monotonic()
                last_err = exc
            time.sleep(2.0 * (attempt + 1))
        raise FetchError(f"{url}: {last_err}")

    def get_json(self, url: str, **kw):
        return json.loads(self.request(url, **kw))


# ---------------------------------------------------------------- geography

def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in kilometres (haversine)."""
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


_ADDR = re.compile(r"^(?P<city>[\u4e00-\u9fff]{2}[市縣])?(?P<district>[\u4e00-\u9fff]{1,3}?區)")
# 只有一個縣市有的行政區名（地址沒寫縣市時也能確定）；東、西、南、北區等同名的要再看座標
_SHARED_DISTRICTS = {"東區", "西區", "南區", "北區", "中正區", "中山區", "信義區", "大安區"}
AREA_MAX_KM = 40.0  # 以行政區界定的地點：地址符合但座標離中心點超過這個距離時，視為座標有誤


def area_match(loc: dict, address: str | None) -> bool | None:
    """地點以行政區界定（設定 districts）時，地址是否在範圍內。

    True：地址寫明在範圍內的行政區；False：寫明在其他縣市或其他行政區；
    None：看不出來（沒有地址、沒寫行政區，或只寫各縣市都有的「北區」等），改用半徑判斷。
    """
    addr = re.sub(r"\s+", "", address or "").replace("台", "臺")
    m = _ADDR.match(re.sub(r"^\d{3,6}", "", addr))
    if not m:
        return None
    city, district = m.group("city"), m.group("district")
    if city and city != loc.get("city"):
        return False
    if district not in loc["districts"]:
        return False
    if city or district not in _SHARED_DISTRICTS:
        return True
    return None


def nearby(locations: list[dict], lat, lng, factor: float = 1.0, address: str | None = None) -> list[dict]:
    """Return [{loc, km}] for locations whose radius (x factor) covers the point.

    設定 districts 的地點（例如舊臺中市區）以地址的行政區判斷；地址看不出行政區時才用半徑。
    """
    out = []
    if lat is None or lng is None:
        return out
    for loc in locations:
        km = distance_km(loc["lat"], loc["lng"], lat, lng)
        hit = area_match(loc, address) if loc.get("districts") else None
        if hit is False or (hit is None and km > loc["radiusKm"] * factor) or (hit and km > AREA_MAX_KM):
            continue
        out.append({"loc": loc["id"], "km": round(km, 2)})
    out.sort(key=lambda x: x["km"])
    return out


def twd97_to_wgs84(x: float, y: float) -> tuple[float, float]:
    """TWD97 二度分帶（TM2，中央經線 121 度）座標 -> WGS84 (緯度, 經度)。"""
    a, b = 6378137.0, 6356752.314245
    k0, lng0, dx = 0.9999, math.radians(121), 250000.0
    e = math.sqrt(1 - (b / a) ** 2)
    x -= dx
    mu = (y / k0) / (a * (1 - e ** 2 / 4 - 3 * e ** 4 / 64 - 5 * e ** 6 / 256))
    e1 = (1 - math.sqrt(1 - e ** 2)) / (1 + math.sqrt(1 - e ** 2))
    fp = (mu + (3 * e1 / 2 - 27 * e1 ** 3 / 32) * math.sin(2 * mu)
          + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * math.sin(4 * mu)
          + (151 * e1 ** 3 / 96) * math.sin(6 * mu) + (1097 * e1 ** 4 / 512) * math.sin(8 * mu))
    e2 = (e * a / b) ** 2
    c1, t1 = e2 * math.cos(fp) ** 2, math.tan(fp) ** 2
    r1 = a * (1 - e ** 2) / (1 - e ** 2 * math.sin(fp) ** 2) ** 1.5
    n1 = a / math.sqrt(1 - e ** 2 * math.sin(fp) ** 2)
    d = x / (n1 * k0)
    lat = fp - (n1 * math.tan(fp) / r1) * (
        d ** 2 / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1 ** 2 - 9 * e2) * d ** 4 / 24
        + (61 + 90 * t1 + 298 * c1 + 45 * t1 ** 2 - 3 * c1 ** 2 - 252 * e2) * d ** 6 / 720)
    lng = lng0 + (d - (1 + 2 * t1 + c1) * d ** 3 / 6
                  + (5 - 2 * c1 + 28 * t1 - 3 * c1 ** 2 + 8 * e2 + 24 * t1 ** 2) * d ** 5 / 120) / math.cos(fp)
    return math.degrees(lat), math.degrees(lng)


def all_distances(locations: list[dict], lat, lng) -> list[dict]:
    if lat is None or lng is None:
        return []
    rows = [{"loc": loc["id"], "km": round(distance_km(loc["lat"], loc["lng"], lat, lng), 2)}
            for loc in locations]
    rows.sort(key=lambda x: x["km"])
    return rows


# ---------------------------------------------------------------- text

_TAG = re.compile(r"<[^>]+>")
_BR = re.compile(r"<\s*(br|/p|/div|/li|/tr|/h\d)\s*/?>", re.I)


def strip_tags(text: str | None) -> str:
    if not text:
        return ""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"<(script|style)\b.*?</\1>", "", text, flags=re.S | re.I)
    text = _BR.sub("\n", text)
    text = _TAG.sub("", text)
    text = html.unescape(text).replace("\xa0", " ")
    lines = [re.sub(r"[ \t　]+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def squash(text: str | None) -> str:
    return re.sub(r"\s+", " ", html.unescape(text or "").replace("\xa0", " ")).strip()


def truncate(text: str | None, limit: int = 600) -> str | None:
    if not text:
        return None
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def to_int(text) -> int | None:
    if text is None:
        return None
    m = re.search(r"-?\d+", str(text).replace(",", ""))
    return int(m.group()) if m else None


def safe_float(value) -> float | None:
    """'212160.84' -> 212160.84；空值或格式不符時為 None。"""
    try:
        f = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


# ---------------------------------------------------------------- ages (months)

PRESCHOOL_MAX = 83  # 6 歲 11 個月：學齡前上限（以月計）
_CN_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9}


def cn_to_int(text: str) -> int | None:
    """Convert '十一', '兩', '12', '二十' etc. to int."""
    text = text.strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    if "十" in text:
        left, _, right = text.partition("十")
        tens = _CN_DIGITS.get(left, 1) if left else 1
        ones = _CN_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    total = 0
    for ch in text:
        if ch not in _CN_DIGITS:
            return None
        total = total * 10 + _CN_DIGITS[ch]
    return total


_AGE_PART = re.compile(r"(?:(?P<y>[0-9零〇一二兩三四五六七八九十]+)\s*歲)?\s*"
                       r"(?:(?P<m>[0-9零〇一二兩三四五六七八九十]+)\s*個?月)?")


def age_to_months(text: str) -> int | None:
    text = text.strip()
    if not text:
        return None
    if "學齡前" in text:
        return PRESCHOOL_MAX
    m = _AGE_PART.fullmatch(text)
    if not m or (m.group("y") is None and m.group("m") is None):
        return None
    years = cn_to_int(m.group("y")) if m.group("y") else 0
    months = cn_to_int(m.group("m")) if m.group("m") else 0
    if years is None or months is None:
        return None
    return years * 12 + months


def parse_taipei_age(text: str) -> dict:
    """'滿 一歲 ~ 未滿 兩歲六個月' -> {'min': 12, 'max': 29, 'adult': False}."""
    text = squash(text)
    if "純大人" in text or text.startswith("成人"):
        return {"min": None, "max": None, "adult": True}
    left, sep, right = text.partition("~")
    if not sep:
        return {"min": None, "max": None, "adult": False}

    def bound(part: str, is_upper: bool) -> int | None:
        part = part.strip()
        exclusive = part.startswith("未滿")
        part = re.sub(r"^(未滿|滿)\s*", "", part)
        val = age_to_months(part)
        if val is None:
            return None
        if is_upper and exclusive:
            val -= 1
        return val

    return {"min": bound(left, False), "max": bound(right, True), "adult": False}


def months_label(months: int | None) -> str:
    if months is None:
        return ""
    if months >= PRESCHOOL_MAX:
        return "學齡前"
    y, m = divmod(months, 12)
    if y and m:
        return f"{y}歲{m}個月"
    if y:
        return f"{y}歲"
    return f"{m}個月"


def age_text(min_m: int | None, max_m: int | None, adult: bool = False) -> str | None:
    if adult:
        return "限成人（親職）"
    if min_m is None and max_m is None:
        return None
    lo = months_label(min_m if min_m is not None else 0) or "0個月"
    if max_m is None or max_m >= PRESCHOOL_MAX:
        return f"{lo}～學齡前" if (min_m or 0) < PRESCHOOL_MAX else "學齡前"
    hi = months_label(max_m + 1)
    return f"{lo}～未滿{hi}"


# ---------------------------------------------------------------- dates

def today_tw() -> date:
    return datetime.now(TW).date()


def now_tw() -> datetime:
    return datetime.now(TW).replace(microsecond=0)


def infer_year(month: int, day: int, ref: date) -> date | None:
    """Pick the year so that month/day lies closest to the reference date."""
    best = None
    for year in (ref.year - 1, ref.year, ref.year + 1):
        try:
            cand = date(year, month, day)
        except ValueError:
            continue
        if best is None or abs((cand - ref).days) < abs((best - ref).days):
            best = cand
    return best


def norm_time(text: str | None) -> str | None:
    if not text:
        return None
    m = re.search(r"(\d{1,2})\s*[:：]\s*(\d{2})", text)
    if not m:
        return None
    hh, mm = int(m.group(1)), int(m.group(2))
    if hh == 24 and mm == 0:
        return "23:59"
    return f"{hh:02d}:{mm:02d}"
