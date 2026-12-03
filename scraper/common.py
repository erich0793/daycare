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
                if 400 <= exc.code < 500 and exc.code != 429:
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


def nearby(locations: list[dict], lat, lng, factor: float = 1.0) -> list[dict]:
    """Return [{loc, km}] for locations whose radius (x factor) covers the point."""
    out = []
    if lat is None or lng is None:
        return out
    for loc in locations:
        km = distance_km(loc["lat"], loc["lng"], lat, lng)
        if km <= loc["radiusKm"] * factor:
            out.append({"loc": loc["id"], "km": round(km, 2)})
    out.sort(key=lambda x: x["km"])
    return out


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
