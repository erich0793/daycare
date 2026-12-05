"""文化部藝文活動開放資料：親子類（category=4），篩選鄰近使用者地點的場次。

一般地點以 radiusKm（所有地點共用）判斷；以行政區界定的地點（舊臺中市區）看場次地址的行政區。
"""
from __future__ import annotations

import re
from datetime import date

from .common import Fetcher, nearby, squash, strip_tags, to_int, truncate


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


def scrape(fx: Fetcher, cfg: dict, locations: list[dict], today: date, horizon: date, log) -> list[dict]:
    items = fx.get_json(cfg["url"])
    events = parse(items, locations, cfg["radiusKm"], today, horizon)
    log(f"  文化部親子展演：{len(items or [])} 檔，鄰近場次 {len(events)} 場")
    return events
