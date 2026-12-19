"""臺北市育兒友善園：台北育兒網（welfare.gov.taipei）「育兒友善園 > 各園介紹」。

育兒友善園是臺北市政府社會局補助、民間團體辦理的社區親子空間，服務 0–6 歲幼兒與照顧者，免費入園。
台北育兒網只列出各園的地址、電話、開放時間與臉書連結，沒有活動列表（活動與入館預約多在各園臉書公告），
所以這個來源只產生場館卡片，不產生活動。電子郵件不收錄。

Endpoint (public, no login required):
  GET /Kids/FriendlyChild/FriendlyChildcareAboutUs -> HTML（各園介紹，以及帶館別代碼 pfid 的園別選單）

網頁上沒有座標：設定檔 friendly.parks 依館別代碼（新園還沒有代碼時依園名）提供座標與辦理單位。
網頁上新出現、設定檔還沒有座標的園會略過，並在更新紀錄提示補上。
"""
from __future__ import annotations

import hashlib
import re
import urllib.parse

from .common import Fetcher, all_distances, nearby, safe_float, squash, strip_tags

KIND_LABEL = "育兒友善園"
BOOKING_LABEL = "各園介紹（台北育兒網）"
_SECTION_START = 'id="profile"'  # 「各園介紹」分頁
_SECTION_END = "<!-- tab2"       # 下一個分頁（場地介紹）
_DAY = "[一二三四五六日]"


def _field(label: str, block: str) -> str:
    m = re.search(r">\s*" + label + r"\s*</div>\s*<div[^>]*>(.*?)</div>", block, re.S)
    return squash(strip_tags(m.group(1))) if m else ""


def clean_name(text: str | None) -> str:
    return re.sub(r"\s+", " ", squash(text))


def clean_address(text: str | None) -> str:
    """'112台北市北投區明德路136巷18號1樓' -> '臺北市北投區明德路136巷18號1樓'；去掉郵遞區號、重複的市名、里名與句號。"""
    addr = re.sub(r"\s+", "", squash(text)).rstrip("。")
    addr = re.sub(r"^\d{3,6}", "", addr).replace("台北市", "臺北市")
    addr = re.sub(r"^(?:臺北市)+", "臺北市", addr)
    addr = re.sub(r"(?<=區)[一-鿿]{1,4}里(?![路街巷弄段道])(?=[一-鿿])", "", addr)  # 里名不影響地圖搜尋
    return addr.replace("(", "（").replace(")", "）")


def clean_phone(text: str | None) -> str | None:
    """'(02)28232802' -> '(02)2823-2802'；分機等其他寫法保留原樣。"""
    phone = re.sub(r"\s+", "", squash(text))
    m = re.fullmatch(r"(\(0\d\))(\d{3,4})(\d{4})", phone)
    return f"{m.group(1)}{m.group(2)}-{m.group(3)}" if m else (phone or None)


def clean_hours(text: str | None) -> str | None:
    """各園寫法不一，統一時間與星期的寫法：
    '週二~六：上午0900-1200' -> '週二至週六：上午09:00–12:00'；'二、五：14:00~17:00 & 18:00~21:00' -> '週二、五：14:00–17:00、18:00–21:00'。"""
    t = squash(text).replace("：", ":").replace("周", "週").rstrip("。")
    t = re.sub(r"(?<!\d)(\d{2})(\d{2})\s*-\s*(\d{2})(\d{2})(?!\d)", r"\1:\2–\3:\4", t)
    t = re.sub(rf"(週{_DAY})\s*[~～\-－]\s*週?({_DAY})", r"\1至週\2", t)
    t = re.sub(r"(?<=\d)\s*[~～\-－]\s*(?=\d)", "–", t)
    t = re.sub(r"(?<=點)\s*[~～]\s*", "至", t)
    t = re.sub(r"\s*&\s*", "、", t)
    t = re.sub(rf"(^|[，；,;]\s*)({_DAY}(?:、{_DAY})*):", r"\1週\2：", t)
    t = re.sub(r"(?<=\d:\d\d)(?=[上下早中晚])", " ", t)
    t = re.sub(rf"(?<=週{_DAY})(?=\d)", " ", t)
    t = re.sub(r"(?<=[一-鿿]):", "：", t)
    return t or None


def facebook_url(href: str | None) -> str | None:
    """台北育兒網連到的臉書頁面，整理成標準網址（去掉追蹤參數）；分享連結（/share/）不採用。"""
    if not href:
        return None
    parts = urllib.parse.urlsplit(squash(href))
    host = parts.netloc.lower()
    if parts.scheme not in ("http", "https") or not (host == "facebook.com" or host.endswith(".facebook.com")):
        return None
    path = parts.path or "/"
    if path.startswith("/share"):
        return None
    if path == "/profile.php":
        pid = (urllib.parse.parse_qs(parts.query).get("id") or [""])[0]
        return f"https://www.facebook.com/profile.php?id={pid}" if pid.isdigit() else None
    return "https://www.facebook.com" + path if len(path) > 1 else None


def parse(page: str) -> list[dict]:
    """各園介紹的每一園：[{name, pfid, address, phone, hours, facebook}]。"""
    start = page.find(_SECTION_START)
    if start < 0:
        raise ValueError("育兒友善園頁面格式改變（找不到「各園介紹」）")
    end = page.find(_SECTION_END, start)
    section = re.sub(r"<!--.*?-->", "", page[start:end if end > 0 else None], flags=re.S)  # 註解掉的舊連結
    codes = {clean_name(n): c for c, n in re.findall(r'<option value="(\d+)">([^<]+)</option>', page)}
    parks = []
    for block in section.split('<h3 class="title-pink">')[1:]:
        name = clean_name(strip_tags(block.split("</h3>", 1)[0]))
        address = clean_address(_field("地址", block))
        if not name or not address:
            continue
        hours = re.search(r'<div class="col-md-12">(.*?)</div>', block, re.S)
        fb = next(filter(None, (facebook_url(h) for h in re.findall(r'href="([^"]+)"', block))), None)
        parks.append({"name": name, "pfid": codes.get(name), "address": address,
                      "phone": clean_phone(_field("電話", block)),
                      "hours": clean_hours(strip_tags(hours.group(1))) if hours else None,
                      "facebook": fb})
    if not parks:
        raise ValueError("育兒友善園頁面格式改變（各園介紹沒有任何一園）")
    return parks


def build_venue(park: dict, entry: dict, cfg: dict, locations: list[dict]) -> dict:
    lat, lng = round(float(entry["lat"]), 6), round(float(entry["lng"]), 6)
    key = park["pfid"] or hashlib.sha1(park["name"].encode("utf-8")).hexdigest()[:8]
    district = re.match(r"臺北市(.{1,3}區)", park["address"])
    return {
        "id": f"fp-{key}",
        "source": "friendly",
        "type": "public",
        "kindLabel": KIND_LABEL,
        "name": park["name"],
        "city": "臺北市",
        "district": district.group(1) if district else None,
        "address": park["address"],
        "phone": park["phone"],
        "lat": lat,
        "lng": lng,
        "hours": park["hours"],
        "fee": cfg.get("fee"),
        "regRule": cfg.get("regRule"),
        "regSchedule": [],
        "booking": cfg.get("url"),
        "bookingLabel": BOOKING_LABEL,
        "links": [{"label": "最新活動（臉書）", "url": park["facebook"]}] if park["facebook"] else [],
        "calendars": [],
        "closures": [],
        "operator": squash(entry.get("operator")) or None,
        "noEvents": True,  # 台北育兒網沒有各園的活動列表
        "hint": cfg.get("hint"),
        "distances": all_distances(locations, lat, lng),
        "near": nearby(locations, lat, lng),
    }


def match(parks: list[dict], cfg: dict) -> tuple[list[tuple[dict, dict]], list[str], list[str]]:
    """把網頁上的園對到設定檔 parks（館別代碼優先，其次園名）：(配對, 沒有座標的園, 設定檔有而網頁沒有的園)。"""
    entries = [e for e in cfg.get("parks") or [] if isinstance(e, dict)
               and safe_float(e.get("lat")) is not None and safe_float(e.get("lng")) is not None]
    by_code = {str(e["pfid"]): e for e in entries if e.get("pfid")}
    by_name = {clean_name(e.get("name")): e for e in entries if e.get("name")}
    pairs, missing, used = [], [], set()
    for p in parks:
        e = by_code.get(p["pfid"] or "") or by_name.get(p["name"])
        if e is None:
            missing.append(p["name"])
            continue
        pairs.append((p, e))
        used.add(id(e))
    unlisted = [clean_name(e.get("name")) or str(e.get("pfid")) for e in entries if id(e) not in used]
    return pairs, missing, unlisted


def scrape(fx: Fetcher, cfg: dict, locations: list[dict], log) -> list[dict]:
    """鄰近任一地點的育兒友善園（依最近地點的距離排序）。"""
    parks = parse(fx.request(cfg["url"]))
    pairs, missing, unlisted = match(parks, cfg)
    venues = [v for v in (build_venue(p, e, cfg, locations) for p, e in pairs) if v["near"]]
    venues.sort(key=lambda v: v["near"][0]["km"])
    log(f"  育兒友善園：台北育兒網列出 {len(parks)} 園，鄰近地點 {len(venues)} 園（{'、'.join(v['name'] for v in venues)}）")
    if missing:
        log(f"  ! 設定檔 friendly.parks 沒有這些園的座標，暫不列出：{'、'.join(missing)}")
    if unlisted:
        log(f"  設定檔有、台北育兒網目前沒有列出：{'、'.join(unlisted)}")
    return venues
