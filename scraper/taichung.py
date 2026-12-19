"""臺中市親子館：臺中市政府資料開放平台的「臺中市公私協力托育資源中心」名冊（政府資料開放平臺資料集 83671）。

臺中市育兒資源網（parent-child.taichung.gov.tw）從 GitHub 主機連線逾時，無法讀取各館活動，
因此這裡只建立場館卡片（地址、電話、開放時間、官方座標），卡片上的按鈕連到該館在育兒資源網的「最新活動」。
名冊的聯絡人、電子郵件與傳真不收錄。

名冊每年才更新一次，新開的館要等下次更新才會出現。設定檔的 taichung.extraVenues 可以先補上名冊還沒收錄的館
（座標不是官方座標，網頁標示「約」；也可以加上其他按鈕，例如臉書粉專）；名冊收錄同名或同一地址的館之後，
自動改用名冊的資料。名冊抓不到時，名冊上的館沿用上次的資料，補上的館仍依目前的設定產生。
"""
from __future__ import annotations

import hashlib
import json
import re

from .common import Fetcher, all_distances, nearby, safe_float, squash, twd97_to_wgs84

EXTRA_HINT = "市府的親子館名冊還沒收錄這館，本站先行補上；座標為估計值，開放時間與活動請以官網為準。"


def _text(value) -> str:
    return squash(value) if isinstance(value, str) else ""


def norm_name(text: str | None) -> str:
    """'臺中市北區親子館' -> '北區親子館'（也用來產生場館 id）。"""
    return re.sub(r"^(?:臺|台)中市", "", _text(text))


def clean_address(text: str | None) -> str:
    """'臺中市北區中達里5鄰民權路400號' -> '臺中市北區民權路400號'（去掉里、鄰，方便地圖搜尋）。"""
    addr = re.sub(r"\s+", "", squash(text))
    return re.sub(r"(?<=區)[一-鿿]{1,4}里(?:\d{1,3}鄰)?", "", addr)


def building(address: str) -> str:
    """'臺中市中區臺灣大道一段456號2樓' -> '臺中市中區臺灣大道一段456號'（同一棟建築）。"""
    m = re.match(r".*?號", address)
    return m.group(0) if m else address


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


def clean_links(raw) -> list[dict]:
    """設定檔的其他連結（例如臉書粉專）：只保留有名稱、以 https:// 開頭的 {label, url}。"""
    links = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict):
            label, url = _text(item.get("label")), _text(item.get("url"))
            if label and url.startswith("https://"):
                links.append({"label": label, "url": url})
    return links


def clean_phone(text: str | None) -> str | None:
    """'(04)22058580' -> '(04)2205-8580'。"""
    phone = re.sub(r"\s+", "", squash(text))
    m = re.fullmatch(r"(\(0\d\))(\d{3,4})(\d{4})", phone)
    return f"{m.group(1)}{m.group(2)}-{m.group(3)}" if m else (phone or None)


def booking_label(url: str | None) -> str | None:
    """卡片按鈕的名稱：連到場館介紹頁（centerInfo、sub/content）時為「場館介紹（官網）」，其他沿用網頁預設的「最新活動（官網）」。"""
    return "場館介紹（官網）" if url and re.search(r"/(?:centerInfo|sub/content)/", url) else None


def _venue(name: str, address: str, lat: float, lng: float, cfg: dict, locations: list[dict], *,
           district: str | None = None, phone: str | None = None, hours: str | None = None,
           op: str | None = None, url: str = "", approx: bool = False, hint: str | None = None,
           links: list[dict] | None = None) -> dict:
    lat, lng = round(lat, 6), round(lng, 6)
    booking = url if re.match(r"https?://", url) else cfg.get("site")
    venue = {
        "id": "tc-" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:8],
        "source": "tc",
        "type": "public",
        "name": name,
        "city": "臺中市",
        "district": district,
        "address": address,
        "phone": phone,
        "lat": lat,
        "lng": lng,
        "approx": approx,
        "hours": hours,
        "fee": cfg.get("fee"),
        "regRule": cfg.get("regRule"),
        "regSchedule": [],
        "booking": booking,
        "links": links or [],
        "calendars": [],
        "closures": [],
        "operator": op,
        "noEvents": True,  # 本站沒有該館的活動資料
        "distances": all_distances(locations, lat, lng),
        "near": nearby(locations, lat, lng, address=address),
    }
    label = booking_label(booking)
    if label:
        venue["bookingLabel"] = label
    if hint:
        venue["hint"] = hint
    return venue


def build_venue(row: dict, cfg: dict, locations: list[dict]) -> dict | None:
    name = norm_name(row.get("辦理單位"))
    x, y = safe_float(row.get("X坐標")), safe_float(row.get("Y坐標"))
    if not name or x is None or y is None:
        return None
    lat, lng = twd97_to_wgs84(x, y)
    return _venue(name, clean_address(row.get("地址")), lat, lng, cfg, locations,
                  district=squash(row.get("行政區")) or None, phone=clean_phone(row.get("連絡電話")),
                  hours=clean_hours(row.get("服務時間")), op=operator(row.get("性質"), row.get("備註")),
                  url=squash(row.get("相關網址")))


def build_extra(entry: dict, cfg: dict, locations: list[dict]) -> dict | None:
    """設定檔 extraVenues 的一館（名冊還沒收錄）；缺名稱、地址或座標時為 None。"""
    name, address = norm_name(entry.get("name")), clean_address(_text(entry.get("address")))
    lat, lng = safe_float(entry.get("lat")), safe_float(entry.get("lng"))
    if not name or not address or lat is None or lng is None:
        return None
    return _venue(name, address, lat, lng, cfg, locations,
                  district=_text(entry.get("district")) or None, phone=clean_phone(_text(entry.get("phone"))),
                  hours=clean_hours(_text(entry.get("hours"))), op=_text(entry.get("operator")) or None,
                  url=_text(entry.get("url")), approx=True,  # 不是名冊的官方座標
                  hint=_text(entry.get("hint")) or EXTRA_HINT, links=clean_links(entry.get("links")))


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


def extras(data, cfg: dict, locations: list[dict]) -> tuple[list[dict], list[str], list[str]]:
    """設定檔 extraVenues：(名冊還沒收錄而鄰近地點的場館, 名冊已收錄的名稱, 缺名稱、地址或座標而略過的項目)。"""
    listed: set[str] = set()
    for row in data if isinstance(data, list) else []:
        if isinstance(row, dict):
            listed.add(norm_name(row.get("辦理單位")))
            listed.add(building(clean_address(row.get("地址"))))
    listed.discard("")
    added, known, skipped = [], [], []
    for entry in cfg.get("extraVenues") or []:
        if not isinstance(entry, dict):
            continue
        v = build_extra(entry, cfg, locations)
        if v is None:
            skipped.append(norm_name(entry.get("name")) or "（未命名）")
        elif v["name"] in listed or building(v["address"]) in listed:
            known.append(v["name"])
        elif v["near"]:
            added.append(v)
    return added, known, skipped


def scrape(fx: Fetcher, cfg: dict, locations: list[dict], log) -> list[dict]:
    raw = fx.request(cfg["url"])
    data = json.loads(raw.lstrip("﻿"))
    venues, total = parse(data, cfg, locations)
    log(f"  臺中市親子館名冊：{total} 館，鄰近地點 {len(venues)} 館（{'、'.join(v['name'] for v in venues)}）")
    return with_extras(venues, data, cfg, locations, log)


def carry_over(prev: list[dict], cfg: dict, locations: list[dict], log) -> list[dict]:
    """名冊抓不到時：名冊上的館沿用上次的資料；設定檔補上的館不依賴名冊，依目前的設定重新產生（設定改了也會生效）。"""
    roster = [v for v in prev if not v.get("approx")]  # 補上的館一律標示「約」；名冊的館使用官方座標
    log(f"  沿用上次的名冊資料：鄰近地點 {len(roster)} 館")
    # 公開的資料只記得各館屬於哪些地點分頁（沒有距離），依目前的地點設定重新計算
    roster = [dict(v, near=nearby(locations, v["lat"], v["lng"], address=v.get("address"))) for v in roster]
    rows = [{"辦理單位": v.get("name"), "地址": v.get("address") or ""} for v in roster]
    return with_extras(roster, rows, cfg, locations, log)


def with_extras(venues: list[dict], rows, cfg: dict, locations: list[dict], log) -> list[dict]:
    """加上設定檔 extraVenues 補上的館（rows 為名冊資料，用來判斷是否已收錄），依最近地點的距離排序。"""
    added, known, skipped = extras(rows, cfg, locations)
    if added:
        log(f"  補上名冊還沒收錄的 {len(added)} 館：{'、'.join(v['name'] for v in added)}（座標為估計值）")
    if known:
        log(f"  名冊已收錄 {'、'.join(known)}，可以從設定檔的 taichung.extraVenues 移除")
    if skipped:
        log(f"  ! 設定檔 taichung.extraVenues 缺少名稱、地址或座標，略過：{'、'.join(skipped)}")
    venues = venues + added
    venues.sort(key=lambda v: v["near"][0]["km"] if v.get("near") else float("inf"))
    return venues
