"""雙北展覽與藝術館展覽：文化部藝文活動開放資料，加上主要展館的官方網站。

* 每個來源（ex-culture、ex-tfam…）各自抓取；某一館失敗時只沿用該館上次的資料。
* 依展館分到「雙北展覽」（tab = "expo"）或「雙北藝術館」（tab = "art"）分頁。
* kid / kidWhy：是否與親子相關，以及判斷依據（兒童展區、展名或介紹中的關鍵字），
  讓使用者自行斟酌；判斷是自動推定，不代表主辦單位的建議年齡。
"""
from __future__ import annotations

import difflib
import hashlib
import json
import re
import urllib.parse
from datetime import date, datetime

from .common import TW, Fetcher, squash, strip_tags, truncate

CULTURE = "ex-culture"
CULTURE_LABEL = "文化部藝文活動開放資料（雙北展覽）"
DESC_LIMIT = 400

# ---------------------------------------------------------------- classification

# 展名出現這些字詞即視為親子相關（「大人的童話」等成人取向的展名另外排除）
KID_TITLE = re.compile(r"親子|兒童|孩童|小朋友|孩子|兒少|幼兒|寶寶|嬰幼|闔家|全家大小|繪本|童話|童趣|學童|"
                       r"大手牽小手|小小(?!的)|玩具")
# 介紹文字要出現較明確的字詞才算（「孩子」「家庭」在一般展覽介紹裡太常見）
KID_TEXT = re.compile(r"親子|兒童|小朋友|孩童|幼兒|寶寶|嬰幼|闔家|全家大小|大手牽小手|繪本|學齡|大小朋友")
# 以兒童為主要觀眾的作品與角色（只比對展名）
KID_THEME = re.compile(r"幾米|巧虎|TOMICA|多美小汽車|PLARAIL|樂高|LEGO|哆啦A夢|Doraemon|寶可夢|Pok[eé]mon|米飛|Miffy|"
                       r"佩佩豬|Peppa|湯瑪士|麵包超人|波力|汪汪隊|海底小縱隊|角落生物|史努比|Snoopy|小王子|恐龍|"
                       r"迪士尼|Disney|皮克斯|Pixar|嚕嚕米|Moomin|毛毛蟲|小熊維尼|芝麻街|吉卜力|宮崎駿", re.I)
ADULT_TITLE = re.compile(r"大人的|成人限定|限成人|18\s*禁|十八禁|限制級")
# 介紹中的票價說明常寫「兒童票」「6 歲以下免費」，這些句子不拿來判斷
TICKET_NOISE = re.compile(r"票|優待|優惠|入場費|身高|免費入場")

EXHIBIT = re.compile(r"(?<![發進拓伸施影])展(?![開現望演延翅])|博覽會|exhibition", re.I)
NOT_EXHIBIT = re.compile(r"攻略|快閃店|講座|課程|課】|工作坊|研習|徵件|徵選|招募|說明會|見面會|簽名會|感謝祭|"
                         r"音樂會|演唱會|記者會|論壇|研討會|藏書祭|書市|市集")
ONLINE = re.compile(r"線上|online|網路展", re.I)
# 文化部「展覽類」也收錄快閃店、主題咖啡廳；與親子無關的就不列入
SHOP = re.compile(r"快閃|限定店|caf[eé]|咖啡|餐廳|市集", re.I)
ART_VENUE = re.compile(r"美術|藝術|藝廊|畫廊|藝文中心|文藝中心|當代|工藝|gallery|\bart\b", re.I)


def kid_words(text: str | None) -> list[str]:
    """介紹文字中的親子字詞（略過票價說明的句子）。"""
    if not text:
        return []
    keep = [s for s in re.split(r"[。！？!?\n；;]", text) if not TICKET_NOISE.search(s)]
    found: list[str] = []
    for m in KID_TEXT.finditer(" ".join(keep)):
        if m.group(0) not in found:
            found.append(m.group(0))
    return found


def kid_reason(venue: dict, title: str, place: str | None, desc: str | None) -> tuple[bool, str | None]:
    """(是否親子相關, 判斷依據)。"""
    if ADULT_TITLE.search(title or ""):
        return False, None
    for area in venue.get("kidAreas") or []:
        if place and area in place:
            return True, f"兒童展區：{area}"
    if venue.get("allKid"):
        return True, venue.get("kidNote") or "全館展覽適合親子"
    m = KID_TITLE.search(title or "")
    if m:
        return True, f"展名提到「{m.group(0)}」"
    m = KID_THEME.search(title or "")
    if m:
        return True, f"兒童向主題「{m.group(0)}」"
    words = kid_words(desc)
    if words:
        return True, "介紹提到" + "".join(f"「{w}」" for w in words[:3])
    return False, None


# ---------------------------------------------------------------- places

TPE_DISTRICTS = "中正|大同|中山|松山|大安|萬華|信義|士林|北投|內湖|南港|文山"
NTPC_DISTRICTS = ("板橋|三重|中和|永和|新莊|新店|樹林|鶯歌|三峽|淡水|汐止|瑞芳|土城|蘆洲|五股|泰山|林口|深坑|石碇|"
                  "坪林|三芝|石門|八里|平溪|雙溪|貢寮|金山|萬里|烏來")
_CITY = re.compile(r"臺北市|台北市|新北市")
# 要帶「市／縣」：臺北市也有桃園街、金門街等以縣市命名的街道
_OTHER_CITY = re.compile(r"(?:基隆|新竹|嘉義)市|(?:桃園|臺中|台中|臺南|台南|高雄)[市縣]|"
                         r"(?:新竹|苗栗|彰化|南投|雲林|嘉義|屏東|宜蘭|花蓮|臺東|台東|澎湖|金門|連江)縣")
_DISTRICT = re.compile(rf"^(?:\d{{3,6}})?(?:(?P<tpe>{TPE_DISTRICTS})|(?P<ntpc>{NTPC_DISTRICTS}))區")


def city_of(location: str | None, name: str | None = None, lng=None) -> str | None:
    """'臺北市' / '新北市' / None。文化部資料常省略縣市，只寫「中正區八德路…」，改看行政區。"""
    loc = re.sub(r"\s+", "", squash(location))
    m = _CITY.search(loc)
    if m:
        return "新北市" if m.group(0) == "新北市" else "臺北市"
    if re.match(r"^(?:\d{3,6})?北市", loc):
        return "臺北市"
    if _OTHER_CITY.search(loc) or _OTHER_CITY.search(squash(name)):
        return None
    m = _DISTRICT.match(loc)
    if not m:
        return None
    if m.group("ntpc"):
        return "新北市"
    try:  # 基隆市也有中正、中山、信義區：有經度時排除基隆（經度約 121.7）
        if lng not in (None, "") and float(lng) > 121.66:
            return None
    except (TypeError, ValueError):
        pass
    return "臺北市"


# ---------------------------------------------------------------- dates

_FULL_DATE = re.compile(r"(?<!\d)(\d{4}|1\d{2})\s*[年/.\-]\s*(\d{1,2})\s*[月/.\-]\s*(\d{1,2})(?!\d)\s*日?")
_SEP = r"(?:至|~|～|－|–|—|-)"


def _ymd(y, m, d) -> date | None:
    year = int(y)
    year = year + 1911 if year < 1911 else year  # 民國年
    if not 2000 <= year <= 2100:
        return None
    try:
        return date(year, int(m), int(d))
    except ValueError:
        return None


def slash_date(text: str | None) -> str | None:
    """'2026/12/04' 或 '2026-12-04' -> '2026-12-04'。"""
    m = _FULL_DATE.search(squash(text))
    d = _ymd(*m.groups()) if m else None
    return d.isoformat() if d else None


def parse_period(text: str | None) -> tuple[str | None, str | None]:
    """展期文字 -> (開始, 結束)。

    支援「2026年11月7日至2027年11月14日」「115/10/29-115/12/27」「2026-12-01 - 2026-12-31」
    「2026年11月7日至12月14日」「即日起至116年4月30日」「2026年12月5日起」與單一日期。
    """
    text = squash(text)
    hits = [(m, _ymd(*m.groups())) for m in _FULL_DATE.finditer(text)]
    hits = [(m, d) for m, d in hits if d]
    if not hits:
        return None, None
    m0, d0 = hits[0]
    if len(hits) >= 2:
        return d0.isoformat(), max(d0, hits[1][1]).isoformat()
    rest = text[m0.end():]
    mm = re.match(rf"\s*(?:[（(][^）)]*[）)])?\s*{_SEP}\s*(\d{{1,2}})\s*[月/.]\s*(\d{{1,2}})", rest)
    if mm:
        end = _ymd(d0.year, mm.group(1), mm.group(2))
        if end:
            if end < d0:
                end = end.replace(year=end.year + 1)
            return d0.isoformat(), end.isoformat()
    if re.match(r"\s*(?:[（(][^）)]*[）)])?\s*起", rest):
        return d0.isoformat(), None
    if re.search(rf"(?:即日起|即日|{_SEP})\s*$", text[:m0.start()]):
        return None, d0.isoformat()
    return d0.isoformat(), d0.isoformat()


def utc_iso_date(text: str | None) -> str | None:
    """'2026-12-04T16:00:00Z'（臺灣午夜存成 UTC）-> 臺灣日期 '2026-12-05'。"""
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TW)
    return dt.astimezone(TW).date().isoformat()


def ms_date(value) -> str | None:
    """'/Date(1795795200000)/' -> 臺灣日期。"""
    m = re.search(r"\((-?\d+)", str(value or ""))
    if not m:
        return None
    return datetime.fromtimestamp(int(m.group(1)) / 1000, TW).date().isoformat()


def in_window(items: list[dict], today: date, horizon: date) -> list[dict]:
    """尚未結束、且在 horizon 之前開展的展覽（沒有日期的視為長期展出）。"""
    t, h = today.isoformat(), horizon.isoformat()
    return [e for e in items if (e.get("end") or "9999-12-31") >= t and (e.get("start") or "0000-01-01") <= h]


# ---------------------------------------------------------------- records

_DESC_LABEL = re.compile(r"^(日期|展期|展覽期間|展覽日期|時間|地點|地址)\s*[：:]")


def clean_desc(text: str | None) -> str | None:
    """去掉與展期、地點欄位重複的開頭行。"""
    if not text:
        return None
    lines = [ln for ln in text.splitlines() if not (_DESC_LABEL.match(ln) and len(ln) <= 60)]
    return truncate("\n".join(lines).strip(), DESC_LIMIT)


_SALE_SCHEDULE = re.compile(r"啟售|開賣|開售|售票")
_AMOUNT = re.compile(r"NT\s*\$|元|\+\s*\d")


def fee_text(price: str | None) -> str | None:
    p = squash(price)
    if not p:
        return None
    if re.search(r"免費|免票|不收費|免入場費", p):
        return "免費"
    if p.isdigit():
        return "免費" if int(p) == 0 else f"NT${p}"
    if re.fullmatch(r"\d+(?:\s*[、,／/]\s*\d+)+", p):  # 「1680、1080、880」
        return "NT$" + re.sub(r"\s*[,／/]\s*", "、", p)
    if _SALE_SCHEDULE.search(p) and not _AMOUNT.search(p):  # 只寫售票時程（「早鳥票啟售」），沒有金額
        return "需購票（票價詳見官網）"
    return truncate(p.replace(";", "、").replace("+", " ").strip("、 "), 60)


def safe_url(url: str | None) -> str | None:
    url = (url or "").strip()
    return url if re.match(r"https?://[^/\s]+\.[^/\s]+", url) else None


def make(venue: dict, source: str, native_id, title: str, *, start=None, end=None, place=None,
         desc=None, url=None, fee=None, hours=None) -> dict:
    title = squash(title)
    place = squash(place) or None
    if place:  # 「松山文創園區 藝思空間」->「藝思空間」
        for name in sorted({venue.get("name") or "", *(venue.get("aliases") or [])}, key=len, reverse=True):
            if name and place.startswith(name):
                place = place[len(name):].strip(" -–—_：:、") or None
                break
    desc = clean_desc(desc)
    kid, why = kid_reason(venue, title, place, desc)
    return {
        "id": f"{source}-{native_id}",
        "source": source,
        "venueId": venue.get("id"),
        "tab": venue.get("tab") or "expo",
        "kid": kid,
        "kidWhy": why,
        "title": title,
        "venue": venue.get("name"),
        "place": place,
        "city": venue.get("city"),
        "address": venue.get("address"),
        "start": start,
        "end": end,
        "hours": hours,
        "fee": fee,
        "desc": desc,
        "url": safe_url(url),
    }


def _norm_title(title: str) -> str:
    title = re.sub(r"[（(][^）)]*[）)]", "", title or "")
    return re.sub(r"[\W_]+", "", title.lower())


def same_title(a: str, b: str) -> bool:
    """兩個來源的展名是否指同一檔展覽（容許前後綴與標點不同）。"""
    a, b = _norm_title(a), _norm_title(b)
    if len(a) < 4 or len(b) < 4:
        return a == b and bool(a)
    if a in b or b in a:
        return True
    m = difflib.SequenceMatcher(None, a, b, autojunk=False).find_longest_match(0, len(a), 0, len(b))
    return m.size >= max(4, int(0.6 * min(len(a), len(b))))


def finalize(items: list[dict], today: date, horizon: date) -> list[dict]:
    """去除重複：文化部資料裡的展覽若在已收錄的展館官網出現過，以官網為準。"""
    unique: dict[str, dict] = {}
    for e in in_window(items, today, horizon):
        unique.setdefault(e["id"], e)
    own: dict[str, list[str]] = {}
    for e in unique.values():
        if e["source"] != CULTURE and e.get("venueId"):
            own.setdefault(e["venueId"], []).append(e["title"])
    kept: dict[tuple, dict] = {}
    for e in unique.values():
        if (e["source"] == CULTURE and e.get("venueId")
                and any(same_title(e["title"], t) for t in own.get(e["venueId"], []))):
            continue
        # 文化部常把同一檔展覽依檔期拆成多筆：同來源、同場館、同展名者合併展期
        key = (e["source"], e.get("venue"), _norm_title(e["title"]))
        first = kept.get(key)
        if first is None:
            kept[key] = dict(e)
            continue
        starts = [d for d in (first.get("start"), e.get("start")) if d]
        first["start"] = min(starts) if len(starts) == 2 else None
        ends = [d for d in (first.get("end"), e.get("end")) if d]
        first["end"] = max(ends) if len(ends) == 2 else None
    out = list(kept.values())
    out.sort(key=lambda e: (e.get("start") or "", e.get("end") or "9999-12-31", e["title"]))
    return out


# ---------------------------------------------------------------- helpers

_NUXT = re.compile(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', re.S)


def nuxt_data(page: str):
    """解開 Nuxt 3 的 __NUXT_DATA__（devalue 格式：扁平陣列，物件與陣列以索引互相參照）。"""
    m = _NUXT.search(page or "")
    if not m:
        raise ValueError("頁面沒有 __NUXT_DATA__，網站格式可能已改變")
    table = json.loads(m.group(1))
    memo: dict[int, object] = {}

    def get(i):
        if not isinstance(i, int) or isinstance(i, bool) or i < 0 or i >= len(table):
            return None  # 負數代表 undefined、NaN 等特殊值
        if i in memo:
            return memo[i]
        v = table[i]
        if isinstance(v, dict):
            out: dict = {}
            memo[i] = out
            for k, x in v.items():
                out[k] = get(x)
            return out
        if not isinstance(v, list):
            memo[i] = v
            return v
        if v and isinstance(v[0], str):
            kind = v[0]
            if kind in ("Date", "RegExp", "BigInt", "Object"):
                res = v[1] if len(v) > 1 else None
            elif kind == "Set":
                res = [get(x) for x in v[1:]]
            elif kind == "Map":
                res = {str(get(v[k])): get(v[k + 1]) for k in range(1, len(v) - 1, 2)}
            elif kind == "null":
                res = {v[k]: get(v[k + 1]) for k in range(1, len(v) - 1, 2)}
            else:  # Nuxt 的 Reactive、ShallowReactive、Ref 等包裝：內容在 v[1] 指向的位置
                res = get(v[1]) if len(v) > 1 else None
            memo[i] = res
            return res
        lst: list = []
        memo[i] = lst
        lst.extend(get(x) for x in v)
        return lst

    return get(0)


def _json(fx: Fetcher, url: str, **kw):
    return json.loads(fx.request(url, **kw).lstrip("﻿"))


def _text(fragment: str | None) -> str:
    return squash(strip_tags(fragment or ""))


def _hash_id(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


# ---------------------------------------------------------------- 文化部藝文活動開放資料

def _culture_venue_name(name: str | None) -> str:
    name = re.sub(r"=+$", "", squash(name)).strip()
    name = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", name)  # 「松山 機場 國際 線」
    if re.fullmatch(r"[\u4e00-\u9fff]{1,4}[區鄉鎮市]（[\u4e00-\u9fff]{2,4}[市縣]）", name):  # 「大安區（臺北市）」
        return ""
    return name


def parse_culture(items: list, cfg: dict, category: str) -> list[dict]:
    ccfg = cfg.get("culture") or {}
    venues = cfg.get("venues") or []
    exhibit_cats = [str(c) for c in ccfg.get("exhibitionCategories") or ["6"]]
    by_address = [(re.compile(a["pattern"]), a["name"]) for a in ccfg.get("addressVenues") or []]
    out = []
    for it in items or []:
        uid, title = squash(it.get("UID")), squash(it.get("title"))
        if not uid or not title:
            continue
        if str(category) not in exhibit_cats and not EXHIBIT.search(title):
            continue
        show, city = None, None
        for s in it.get("showInfo") or []:
            city = city_of(s.get("location"), s.get("locationName"), s.get("longitude"))
            if city:
                show = s
                break
        if not show:
            continue
        addr = squash(show.get("location"))
        name = _culture_venue_name(show.get("locationName"))
        price = squash(show.get("price"))
        if ONLINE.search(name) or re.search(r"線上[^，,、]{0,6}展", title) or "線上欣賞" in price:
            continue  # 只在網路上展出
        place = None
        for pattern, institution in by_address:  # 只寫「第3展覽廳」的場地，依地址補上機構名稱
            if pattern.search(addr) and institution not in name:
                name, place = institution, name or None
                break
        covered = next((v for v in venues if any(a in name for a in (v.get("aliases") or [v["name"]]))), None)
        if covered:
            venue, place = covered, (name if name != covered["name"] else None)
        else:
            if addr and not _CITY.search(addr):
                addr = city + re.sub(r"^(?:\d{3,6})?北市", "", addr)
            venue = {"id": None, "name": name or addr or city, "tab": "art" if ART_VENUE.search(name) else "expo",
                     "city": city, "address": addr or None}
        url = squash(it.get("sourceWebPromote")) or squash(it.get("webSales"))
        if not safe_url(url):
            url = ("https://cloud.culture.tw/frontsite/inquiry/eventInquiryAction.do?method=showEventDetail&uid="
                   + urllib.parse.quote(uid))
        rec = make(venue, CULTURE, uid, title,
                   start=slash_date(it.get("startDate")), end=slash_date(it.get("endDate")),
                   place=place, desc=strip_tags(it.get("descriptionFilterHtml")), url=url, fee=fee_text(price))
        if SHOP.search(title) and not rec["kid"]:
            continue
        out.append(rec)
    return out


def scrape_culture(fx: Fetcher, cfg: dict, log) -> list[dict]:
    ccfg = cfg["culture"]
    by_id: dict[str, dict] = {}
    for cat in ccfg["categories"]:
        for e in parse_culture(_json(fx, ccfg["url"].format(category=cat)), cfg, str(cat)):
            by_id.setdefault(e["id"], e)  # 同一檔展覽可能同時列在多個類別
    return list(by_id.values())


# ---------------------------------------------------------------- 臺北市立美術館

def parse_tfam(data, venue: dict) -> list[dict]:
    rows = data.get("Data") if isinstance(data, dict) else None
    if rows is None:
        raise ValueError("北美館回應格式改變（缺少 Data）")
    base = "https://www.tfam.museum/Exhibition/"
    out = []
    for r in rows:
        exid, title = squash(str(r.get("ExID") or "")), squash(r.get("ExName"))
        if not exid or not title:
            continue
        link = safe_url(r.get("ExternalLink"))
        if str(r.get("IsSpecial")) == "1":
            url = f"{base}Exhibition_Special.aspx?ddlLang=zh-tw&id={exid}"
        elif str(r.get("ShowStyle")) == "2" and link:
            url = link
        else:
            url = f"{base}Exhibition_page.aspx?ddlLang=zh-tw&id={exid}"
        out.append(make(venue, "ex-tfam", exid, title, start=slash_date(r.get("BeginDate")),
                        end=slash_date(r.get("EndDate")), place=r.get("Area"),
                        desc=strip_tags(r.get("Content")), url=url))
    return out


def scrape_tfam(fx: Fetcher, venue: dict, log) -> list[dict]:
    out = []
    for kind in venue.get("types") or ["1", "2"]:  # 1 = 當期展覽、2 = 展覽預告
        out += parse_tfam(_json(fx, venue["url"], json_body={"JJMethod": "GetEx", "Type": kind}), venue)
    return out


# ---------------------------------------------------------------- 華山1914文化創意產業園區

def _huashan_url(slug: str) -> str:
    # 官網連結把 slug 中的「.」寫成 %2E
    return "https://www.huashan1914.com/exhibition/" + urllib.parse.quote(slug, safe="").replace(".", "%2E")


def parse_huashan_list(page: str) -> tuple[list[dict], int]:
    data = (nuxt_data(page) or {}).get("data") or {}
    key = next((k for k in data if k.startswith("exhibition-list-")), None)
    if key is None:
        raise ValueError("華山展覽列表格式改變（找不到 exhibition-list）")
    block = data[key] or {}
    cats = {c.get("id"): c.get("name") for c in data.get("categories:event_category:events:zh-TW") or []}
    rooms = {c.get("id"): squash(c.get("name")) for c in data.get("categories:event_venue:events:zh-TW") or []}
    out = []
    for it in block.get("contentList") or []:
        if it.get("_source") != "events":  # umaytheater_events 是表演
            continue
        art = it.get("article") or {}
        head, when, aside = art.get("default") or {}, art.get("event_time") or {}, it.get("aside") or {}
        if "展覽" not in [cats.get(c) for c in aside.get("category_event_category") or []]:
            continue
        slug, title = squash(head.get("slug")), squash(head.get("title"))
        if not slug or not title:
            continue
        out.append({
            "id": squash(it.get("_id")) or _hash_id(slug),
            "title": title,
            "url": _huashan_url(slug),
            "start": utc_iso_date(when.get("start_date")),
            "end": utc_iso_date(when.get("end_date")),
            "place": "、".join(rooms[r] for r in aside.get("category_event_venue") or [] if rooms.get(r)) or None,
        })
    return out, int(block.get("totalPages") or 1)


def parse_huashan_detail(page: str) -> dict:
    data = (nuxt_data(page) or {}).get("data") or {}
    key = next((k for k in data if k.startswith("events-detail-")), None)
    art = (data.get(key) or {}).get("article") or {}
    return {
        "desc": strip_tags((art.get("event_content") or {}).get("description")),
        "hours": squash((art.get("event_time") or {}).get("description")) or None,
    }


def scrape_huashan(fx: Fetcher, venue: dict, today: date, horizon: date, log) -> list[dict]:
    items, pages = parse_huashan_list(fx.request(venue["url"]))
    for p in range(2, min(pages, venue.get("maxPages", 3)) + 1):
        items += parse_huashan_list(fx.request(f"{venue['url']}&page={p}"))[0]
    out = []
    for n, it in enumerate(in_window(items, today, horizon)):
        detail = {}
        if n < venue.get("maxDetails", 20):
            try:
                detail = parse_huashan_detail(fx.request(it["url"]))
            except Exception as exc:  # noqa: BLE001 - 介紹頁失敗不影響列表
                log(f"  ! 華山展覽介紹讀取失敗：{it['title']}（{exc}）")
        out.append(make(venue, "ex-huashan", it["id"], it["title"], start=it["start"], end=it["end"],
                        place=it["place"], desc=detail.get("desc"), hours=detail.get("hours"), url=it["url"]))
    return out


# ---------------------------------------------------------------- 松山文創園區

def parse_songshan_list(page: str, base: str) -> tuple[list[dict], int]:
    if 'id="news_list"' not in page:
        raise ValueError("松菸展演列表格式改變（找不到 news_list）")
    out = []
    for chunk in page.split('<div class="rows">')[1:]:
        chunk = chunk.split('<div class="cleardiv">')[0]
        href = re.search(r'href="([^"]*/exhibition/activity/([0-9A-Za-z-]+))"', chunk)
        title = re.search(r'<p class="lv_h2">(.*?)</p>', chunk, re.S)
        if not href or not title:
            continue
        when = re.search(r'<p class="date[^"]*">(.*?)</p>', chunk, re.S)
        summary = re.search(r'<p class="article">(.*?)</p>', chunk, re.S)
        start, end = parse_period(_text(when.group(1))) if when else (None, None)
        out.append({"id": href.group(2), "url": urllib.parse.urljoin(base, href.group(1)),
                    "title": _text(title.group(1)), "start": start, "end": end,
                    "summary": _text(summary.group(1)) if summary else None})
    last = max([int(x) for x in re.findall(r"[?&]page=(\d+)", page)] or [1])
    return out, last


def parse_songshan_detail(page: str) -> dict:
    place = re.search(r'<p class="place">(.*?)</p>', page, re.S)
    body = re.search(r"<section>(.*?)</section>", page, re.S)
    return {"place": _text(place.group(1)) if place else None,
            "desc": strip_tags(body.group(1)) if body else None}


def scrape_songshan(fx: Fetcher, venue: dict, today: date, horizon: date, log) -> list[dict]:
    items, pages = parse_songshan_list(fx.request(venue["url"]), venue["url"])
    for p in range(2, min(pages, venue.get("maxPages", 4)) + 1):
        items += parse_songshan_list(fx.request(f"{venue['url']}?page={p}"), venue["url"])[0]
    seen, picked = set(), []
    for it in in_window(items, today, horizon):
        if it["id"] in seen or NOT_EXHIBIT.search(it["title"]):
            continue
        if it["start"] and it["start"] == it["end"] and not EXHIBIT.search(it["title"]):
            continue  # 單日活動多為講座、分享會
        seen.add(it["id"])
        picked.append(it)
    out = []
    for n, it in enumerate(picked):
        detail = {}
        if n < venue.get("maxDetails", 20):
            try:
                detail = parse_songshan_detail(fx.request(it["url"]))
            except Exception as exc:  # noqa: BLE001
                log(f"  ! 松菸展覽介紹讀取失敗：{it['title']}（{exc}）")
        out.append(make(venue, "ex-songshan", it["id"], it["title"], start=it["start"], end=it["end"],
                        place=detail.get("place"), desc=detail.get("desc") or it["summary"], url=it["url"]))
    return out


# ---------------------------------------------------------------- 國立中正紀念堂

_FREE_MARK = re.compile(r"[（(]\s*免費參觀\s*[）)]")


def parse_cksmh(page: str, venue: dict, base: str) -> list[dict]:
    out = []
    for m in re.finditer(r'<a\s+href="([^"]+)"\s+class="div-activity"\s+title="([^"]*)"(.*?)</a>', page, re.S):
        href, raw_title, body = m.groups()
        title = squash(raw_title)
        free = bool(_FREE_MARK.search(title))
        title = squash(_FREE_MARK.sub("", title))
        if not title:
            continue
        act = re.search(r"actId=(\d+)", href)
        desc_m = re.search(r'<div class="p">(.*?)</div>', body, re.S)
        desc = strip_tags(desc_m.group(1)) if desc_m else ""
        link = re.search(r"(?:請點選以下連結|連結)[：:]?\s*(https?://[^\s<>\"]+)", desc)
        url = link.group(1) if link else urllib.parse.urljoin(base, href.replace("&amp;", "&"))
        if link:
            desc = re.sub(r"展覽內容介紹[，,]?\s*", "", desc.replace(link.group(0), "")).strip(" ，,。")
        when = re.search(r'class="activity-time">(.*?)</p>', body, re.S)
        where = re.search(r'class="activity-season">(.*?)</p>', body, re.S)
        start, end = parse_period(_text(when.group(1))) if when else (None, None)
        place = re.sub(r"^地點\s*[：:]\s*", "", _text(where.group(1))) if where else None
        out.append(make(venue, "ex-cksmh", act.group(1) if act else _hash_id(title), title, start=start, end=end,
                        place=place, desc=desc or None, url=url, fee="免費" if free else None))
    if not out and "div-activity" not in page and "最新展覽" not in page:
        raise ValueError("中正紀念堂展覽列表格式改變")
    return out


# ---------------------------------------------------------------- 國立臺灣科學教育館

def _date_only(note: str) -> bool:
    rest = _FULL_DATE.sub("", note)
    rest = re.sub(rf"展期|展覽期間|展覽日期|日期|即日起|起|{_SEP}|[（(][^）)]*[）)]|[\s：:，,。]", "", rest)
    return len(rest) < 4


def parse_ntsec(page: str, venue: dict, base: str) -> list[dict]:
    i = page.find("MainContent_divListItem")
    if i < 0:
        raise ValueError("科教館特展列表格式改變（找不到 divListItem）")
    out = []
    for m in re.finditer(r'<a\s+href="([^"]+)"[^>]*class="message-item[^"]*"[^>]*>(.*?)</a>', page[i:], re.S):
        href, body = m.groups()
        title_m = re.search(r'class="newsMessage-content">(.*?)</div>', body, re.S)
        title = _text(title_m.group(1)) if title_m else ""
        if not title:
            continue
        note_m = re.search(r'class="message-annotation">(.*?)</div>', body, re.S)
        note = _text(note_m.group(1)) if note_m else ""
        nid = re.search(r"[?&]a=(\d+)", href) or re.search(r"ArticleListPic/(\d+)_", body)
        start, end = parse_period(note)
        floor = re.fullmatch(r"B?\d{1,2}\s*(?:F|樓)", note, re.I)  # 常設展只標樓層（「3F」）
        # 註記多半只有展期（有時前面重複展名），這種情況不當成介紹
        plain = not note or floor or _date_only(note.replace(title, ""))
        out.append(make(venue, "ex-ntsec", nid.group(1) if nid else _hash_id(title), title,
                        start=start, end=end, place=note if floor else None, desc=None if plain else note,
                        url=urllib.parse.urljoin(base, href.replace("&amp;", "&"))))
    return out


# ---------------------------------------------------------------- 新北市美術館

def parse_ntcam(data, venue: dict) -> list[dict]:
    if not isinstance(data, dict) or "list" not in data:
        raise ValueError("新北市美術館回應格式改變（缺少 list）")
    rows = ((data.get("list") or {}).get("items") or []) + ((data.get("future_list") or {}).get("items") or [])
    out = []
    for r in rows:
        no, title = squash(r.get("ExNo")), squash(r.get("ExName"))
        if not no or not title:
            continue
        cost = squash(str(r.get("ExCost") if r.get("ExCost") is not None else ""))
        fee = ("免費" if int(cost) == 0 else f"NT${cost}") if cost.isdigit() else (cost or None)
        place = re.sub(r"^新北市美術館\s*[–—\-－]\s*", "", squash(r.get("ExLocationTextTW")))
        out.append(make(venue, "ex-ntcam", no, title, start=ms_date(r.get("ExDateSt")), end=ms_date(r.get("ExDateEn")),
                        place=place, desc=strip_tags(r.get("ContentDesc")), fee=fee,
                        url="https://ntcart.museum/exhibition_content.aspx?id=" + urllib.parse.quote(no)))
    return out


def scrape_ntcam(fx: Fetcher, venue: dict, log) -> list[dict]:
    form = {"q": "get", "r": "0.5", "data": json.dumps({"p": 1, "ps": 50, "Kind": ""})}
    return parse_ntcam(_json(fx, venue["url"], form=form), venue)


# ---------------------------------------------------------------- 朱銘美術館

def parse_juming(page: str, venue: dict) -> list[dict]:
    if "BlogList" not in page:
        raise ValueError("朱銘美術館展覽列表格式改變")
    out = []
    for chunk in re.split(r"(?=<div id='dataBlogList_\d+')", page)[1:]:
        xid = re.match(r"<div id='dataBlogList_(\d+)'", chunk).group(1)

        def field(name: str) -> str:
            m = re.search(rf"id='meMsg_{xid}_{name}'[^>]*>(.*?)</(?:span|a|div)>", chunk, re.S)
            return _text(m.group(1)) if m else ""

        title = field("MsgTitle") or field("MsgTitleA")
        if not title:
            continue
        start, end = parse_period(field("MsgSubTitle"))
        if not start and not end:
            start, end = slash_date(field("MsgCaleFrom")), slash_date(field("MsgCaleEnd"))
        desc = "\n".join(strip_tags(x) for x in re.findall(rf"id='meMsg_{xid}_c\d+Content'[^>]*>(.*?)</div>", chunk, re.S))
        out.append(make(venue, "ex-juming", xid, title, start=start, end=end, place=field("MsgContent"),
                        desc=desc, url=f"https://www.juming.org.tw/main/modules/MySpace/index.php?xmlid={xid}"))
    return out


# ---------------------------------------------------------------- entry points

def labels(cfg: dict) -> dict[str, str]:
    """來源 id -> 顯示名稱（文化部在前，其餘依設定檔順序）。"""
    out = {CULTURE: (cfg.get("culture") or {}).get("label") or CULTURE_LABEL}
    for v in cfg.get("venues") or []:
        out[f"ex-{v['id']}"] = v["name"]
    return out


def scrape(src: str, fx: Fetcher, cfg: dict, today: date, horizon: date, log) -> list[dict]:
    """抓取一個來源，只回傳尚未結束、且在 horizon 前開展的展覽。"""
    if src == CULTURE:
        items = scrape_culture(fx, cfg, log)
    else:
        venue = next((v for v in cfg.get("venues") or [] if f"ex-{v['id']}" == src), None)
        if venue is None:
            raise ValueError(f"設定檔沒有 {src}")
        vid = venue["id"]
        if vid == "tfam":
            items = scrape_tfam(fx, venue, log)
        elif vid == "huashan":
            items = scrape_huashan(fx, venue, today, horizon, log)
        elif vid == "songshan":
            items = scrape_songshan(fx, venue, today, horizon, log)
        elif vid == "cksmh":
            items = parse_cksmh(fx.request(venue["url"]), venue, venue["url"])
        elif vid == "ntsec":
            items = parse_ntsec(fx.request(venue["url"]), venue, venue["url"])
        elif vid == "ntcam":
            items = scrape_ntcam(fx, venue, log)
        elif vid == "juming":
            items = parse_juming(fx.request(venue["url"]), venue)
        else:
            raise ValueError(f"沒有 {vid} 的擷取程式")
    items = in_window(items, today, horizon)
    log(f"  {labels(cfg)[src]}：{len(items)} 檔展覽，親子相關 {sum(1 for e in items if e['kid'])} 檔")
    return items
