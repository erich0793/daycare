"""文化部藝文活動開放資料：親子類（category=4），篩選鄰近使用者地點的場次。

一般地點以 radiusKm（所有地點共用）判斷；以行政區界定的地點（臺中市區）看場次地址的行政區。

文化部的資料偶爾不完整（2026-12 常在臺灣時間清晨至中午只回傳 19 檔，平常約 52–54 檔）。這個介面一次回傳
全部資料、沒有分頁，傳輸中斷時 JSON 解析會失敗而不會變成較少的資料，所以檔數變少是對方回應本身不完整。
檔數比上次成功時少一半以上時，隔 guard.retryDelaySeconds 秒重抓，最多 guard.retries 次；仍不完整就當作失敗：
這個來源的活動不列出、也不沿用舊資料，網站改顯示 FAIL_NOTICE。
"""
from __future__ import annotations

import re
import time
from datetime import date, datetime, timedelta

from .common import Fetcher, nearby, squash, strip_tags, to_int, truncate

FAIL_NOTICE = "文化部資料暫時無法更新：文化部親子展演暫不列出，下次自動更新時會再試。"


class IncompleteData(Exception):
    """文化部回傳的檔數比上次成功時少一半以上，重抓後仍然如此。"""


def parse(items: list, locations: list[dict], radius_km: float, today: date, horizon: date) -> list[dict]:
    locs = [loc if loc.get("districts") else dict(loc, radiusKm=radius_km) for loc in locations]
    events: list[dict] = []
    for it in items or []:
        title = squash(it.get("title"))
        url = (it.get("sourceWebPromote") or it.get("webSales") or "").strip() or None
        organizer = "、".join(squash(u) for u in (it.get("masterUnit") or []) if squash(u)) or None
        desc = truncate(strip_tags(it.get("descriptionFilterHtml") or ""), 400)
        for show in it.get("showInfo") or []:
            when = show.get("time") or ""
            m = re.match(r"(\d{4})/(\d{2})/(\d{2})\s+(\d{2}):(\d{2})", when)
            if not m:
                continue
            day = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
            if not (today.isoformat() <= day <= horizon.isoformat()):
                continue
            try:
                lat, lng = float(show.get("latitude")), float(show.get("longitude"))
            except (TypeError, ValueError):
                continue
            near = nearby(locs, lat, lng, address=show.get("location"))
            if not near:
                continue
            end = None
            em = re.match(r"(\d{4})/(\d{2})/(\d{2})\s+(\d{2}):(\d{2})", show.get("endTime") or "")
            if em and f"{em.group(1)}-{em.group(2)}-{em.group(3)}" == day:
                end = f"{em.group(4)}:{em.group(5)}"
            price = squash(show.get("price"))
            fee = to_int(price) if price else None
            on_sale = show.get("onSales") == "Y"
            events.append({
                "id": f"cu-{it.get('UID')}-{day.replace('-', '')}{m.group(4)}{m.group(5)}",
                "source": "culture",
                "venueId": None,
                "venueName": squash(show.get("locationName")) or None,
                "address": squash(show.get("location")) or None,
                "lat": lat,
                "lng": lng,
                "near": near,
                "kind": "show",
                "title": title,
                "category": "親子展演",
                "date": day,
                "start": f"{m.group(4)}:{m.group(5)}",
                "end": end,
                "ageText": None,
                "ageMin": None,
                "ageMax": None,
                "adultOnly": False,
                "fee": fee,
                "feeText": (f"NT${price}" if price.isdigit() else price) if price else "詳見售票頁",
                "capacity": None,
                "remaining": None,
                "status": "open" if on_sale else "info",
                "statusText": "售票中" if on_sale else "詳見活動頁",
                "regStart": None,
                "regEnd": None,
                "place": None,
                "condition": f"主辦：{organizer}" if organizer else None,
                "desc": desc,
                "url": url,
            })
    return events


def baseline(prev_status: dict, cfg: dict, now: datetime) -> int | None:
    """上次成功時的檔數，用來判斷這次的資料是否完整。

    超過 guard.baselineDays 天沒有成功時不再比較（資料可能真的變少了），以免一直無法更新。
    """
    items, stamp = prev_status.get("items"), prev_status.get("updatedAt")
    if not isinstance(items, int) or items <= 0 or not stamp:
        return None
    try:
        age = now - datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return None
    return items if age <= timedelta(days=(cfg.get("guard") or {}).get("baselineDays", 7)) else None


def fetch(fx: Fetcher, cfg: dict, base: int | None, log, sleep=time.sleep) -> list:
    """一次請求取得親子類的全部資料；檔數比 base 少一半以上時，隔一段時間重抓。"""
    guard = cfg.get("guard") or {}
    floor = base * guard.get("minRatio", 0.5) if base else 0
    retries, delay = guard.get("retries", 3), guard.get("retryDelaySeconds", 120)
    for attempt in range(retries + 1):
        items = fx.get_json(cfg["url"])
        if not isinstance(items, list):
            raise ValueError("文化部資料格式改變（不是清單）")
        if len(items) >= floor:
            return items
        if attempt < retries:
            log(f"  文化部只回傳 {len(items)} 檔（上次 {base} 檔），{delay} 秒後重抓（第 {attempt + 1}/{retries} 次）")
            sleep(delay)
    raise IncompleteData(f"文化部資料不完整：重抓 {retries} 次仍只有 {len(items)} 檔（上次成功時 {base} 檔）")


def scrape(fx: Fetcher, cfg: dict, locations: list[dict], today: date, horizon: date, log,
           base: int | None = None, sleep=time.sleep) -> tuple[list[dict], int]:
    """(鄰近的場次, 文化部回傳的檔數)。"""
    items = fetch(fx, cfg, base, log, sleep)
    events = parse(items, locations, cfg["radiusKm"], today, horizon)
    log(f"  文化部親子展演：{len(items)} 檔，鄰近場次 {len(events)} 場")
    return events, len(items)
