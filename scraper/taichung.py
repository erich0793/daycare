"""臺中市親子館：臺中市政府資料開放平台的「臺中市公私協力托育資源中心」名冊（政府資料開放平臺資料集 83671）。

臺中市育兒資源網（parent-child.taichung.gov.tw）從 GitHub 主機連線逾時，無法讀取各館活動，
因此這裡只建立場館卡片（地址、電話、開放時間、官方座標），卡片上的按鈕連到該館在育兒資源網的「最新活動」。
名冊的聯絡人、電子郵件與傳真不收錄。
"""
from __future__ import annotations

import hashlib
import json
import re

from .common import Fetcher, all_distances, nearby, safe_float, squash, twd97_to_wgs84


def clean_address(text: str | None) -> str:
    """'臺中市北區中達里5鄰民權路400號' -> '臺中市北區民權路400號'（去掉里、鄰，方便地圖搜尋）。"""
    addr = re.sub(r"\s+", "", squash(text))
    return re.sub(r"(?<=區)[\u4e00-\u9fff]{1,4}里(?:\d{1,3}鄰)?", "", addr)


def clean_hours(text: str | None) -> str | None:
    """'週二至週日9：00-17：00' -> '週二至週日 9:00–17:00'。"""
    hours = squash(text).replace("：", ":")
    hours = re.sub(r"\s*[-－~～]\s*", "–", hours)
    hours = re.sub(r"(?<=[一二三四五六日])(?=\d)", " ", hours)
    return hours or None


def operator(kind: str | None, note: str | None) -> str | None:
    """('公設民營', '委託朝陽科技大學辦理') -> '公設民營，委託朝陽科技大學辦理'。"""
    parts = [x for x in (squash(kind), squash(note)) if x]
    return "，".join(parts) or None


def clean_phone(text: str | None) -> str | None:
    """'(04)22058580' -> '(04)2205-8580'。"""
    phone = re.sub(r"\s+", "", squash(text))
    m = re.fullmatch(r"(\(0\d\))(\d{3,4})(\d{4})", phone)
    return f"{m.group(1)}{m.group(2)}-{m.group(3)}" if m else (phone or None)


def build_venue(row: dict, cfg: dict, locations: list[dict]) -> dict | None:
    name = re.sub(r"^(?:臺|台)中市", "", squash(row.get("辦理單位")))
    x, y = safe_float(row.get("X坐標")), safe_float(row.get("Y坐標"))
    if not name or x is None or y is None:
        return None
    lat, lng = twd97_to_wgs84(x, y)
    lat, lng = round(lat, 6), round(lng, 6)
    address = clean_address(row.get("地址"))
    url = squash(row.get("相關網址"))
    return {
        "id": "tc-" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:8],
        "source": "tc",
        "type": "public",
        "name": name,
        "city": "臺中市",
        "district": squash(row.get("行政區")) or None,
        "address": address,
        "phone": clean_phone(row.get("連絡電話")),
        "lat": lat,
        "lng": lng,
        "approx": False,
        "hours": clean_hours(row.get("服務時間")),
        "fee": cfg.get("fee"),
        "regRule": cfg.get("regRule"),
        "regSchedule": [],
        "booking": url if re.match(r"https?://", url) else cfg.get("site"),
        "links": [],
        "calendars": [],
        "closures": [],
        "operator": operator(row.get("性質"), row.get("備註")),
        "noEvents": True,  # 本站沒有該館的活動資料
        "distances": all_distances(locations, lat, lng),
        "near": nearby(locations, lat, lng, address=address),
    }


def parse(data, cfg: dict, locations: list[dict]) -> tuple[list[dict], int]:
    """(鄰近任一地點的場館, 名冊總館數)。"""
    if not isinstance(data, list):
        raise ValueError("臺中市親子館名冊格式改變（不是清單）")
    venues = [v for v in (build_venue(r, cfg, locations) for r in data if isinstance(r, dict)) if v]
    if data and not venues:
        raise ValueError("臺中市親子館名冊格式改變（缺少名稱或座標欄位）")
    near = [v for v in venues if v["near"]]
    near.sort(key=lambda v: v["near"][0]["km"])
    return near, len(venues)


def scrape(fx: Fetcher, cfg: dict, locations: list[dict], log) -> list[dict]:
    raw = fx.request(cfg["url"])
    venues, total = parse(json.loads(raw.lstrip("\ufeff")), cfg, locations)
    log(f"  臺中市親子館名冊：{total} 館，鄰近地點 {len(venues)} 館（{'、'.join(v['name'] for v in venues)}）")
    return venues
