"""展覽與美術館展覽（臺北市、新北市、桃園市、臺中市、臺南市）：文化部藝文活動開放資料，加上主要展館的官方網站。

* 每個來源（ex-culture、ex-tfam…）各自抓取；某一館失敗時只沿用該館上次的資料。
* 依展館分到「展覽」（tab = "expo"）或「美術館」（tab = "art"）分頁。
* kid / kidWhy：是否與親子相關，以及判斷依據（兒童展區、展名或介紹中的關鍵字），
  讓使用者自行斟酌；判斷是自動推定，不代表主辦單位的建議年齡。
* ageText：介紹裡寫到的適合年齡（例如「介紹寫 3–10 歲」），VR 體驗另外提醒多有年齡限制；沒有時不寫。
"""
from __future__ import annotations

import difflib
import hashlib
import json
import re
import urllib.parse
from datetime import date, datetime

from .common import TW, Fetcher, distance_km, squash, strip_tags, truncate

CULTURE = "ex-culture"
CULTURE_LABEL = "文化部藝文活動開放資料（展覽）"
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
# 不是展覽的活動（講座、課程、市集，以及匹克球巡迴賽、路跑等運動賽事）
NOT_EXHIBIT = re.compile(r"攻略|快閃店|講座|課程|課】|工作坊|研習|徵件|徵選|招募|說明會|見面會|簽名會|感謝祭|"
                         r"音樂會|演唱會|記者會|論壇|研討會|藏書祭|書市|市集|匹克球|pickleball|路跑|馬拉松|錦標賽", re.I)
ONLINE = re.compile(r"線上|online|網路展", re.I)
# 文化部「展覽類」也收錄快閃店、主題咖啡廳；與親子無關的就不列入
SHOP = re.compile(r"快閃|限定店|caf[eé]|咖啡|餐廳|市集", re.I)
# 只是票券商品（「…無限卡及無限卡組」「…套票」），不是另一檔展覽
TICKET = re.compile(r"無限卡|卡組|套票|票券")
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


# 介紹裡的適合年齡：同一句要提到兒童、幼兒等字詞（「逾 400 歲的雲杉」「35 歲左右的雕塑家」不算），票價說明的句子不算
_AGE_CONTEXT = re.compile(r"兒童|幼兒|孩童|小朋友|孩子|小孩|親子|學童|寶寶|嬰幼|學齡")
_AGE_RANGE = re.compile(r"(?<![\d.])(\d{1,2})\s*歲?\s*(?:-|－|–|—|~|～|至|到)\s*(\d{1,2})\s*歲")
_AGE_BOUND = re.compile(r"(?<![\d.])(\d{1,2})\s*歲\s*(以上|以下)")
_VR = re.compile(r"(?<![A-Za-z])VR(?![A-Za-z])|虛擬實境", re.I)


def age_text(title: str | None, desc: str | None) -> str | None:
    """介紹寫到的適合年齡（「介紹寫 3–10 歲」「介紹寫 6 歲以上」）；VR 體驗沒有寫年齡時提醒多有年齡限制。"""
    for s in re.split(r"[。！？!?\n；;]", desc or ""):
        if TICKET_NOISE.search(s) or not _AGE_CONTEXT.search(s):
            continue
        m = _AGE_RANGE.search(s)
        if m and 0 <= int(m.group(1)) < int(m.group(2)) <= 18:
            return f"介紹寫 {int(m.group(1))}–{int(m.group(2))} 歲"
        m = _AGE_BOUND.search(s)
        if m and int(m.group(1)) <= 18:
            return f"介紹寫 {int(m.group(1))} 歲{m.group(2)}"
    if _VR.search(title or ""):
        return "VR 體驗多有年齡限制，請查官網"
    return None


def kid_reason(venue: dict, title: str, place: str | None, desc: str | None,
               hint: str | None = None) -> tuple[bool, str | None]:
    """(是否親子相關, 判斷依據)。hint 為館方分類等額外依據（例如中美館的「藝術教育」展）。"""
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
    if hint:
        return True, hint
    return False, None


# ---------------------------------------------------------------- places

# 收錄的縣市與其行政區（不含「區」字）
CITIES = ("臺北市", "新北市", "桃園市", "臺中市", "臺南市")
CITY_DISTRICTS = {
    "臺北市": "中正|大同|中山|松山|大安|萬華|信義|士林|北投|內湖|南港|文山",
    "新北市": "板橋|三重|中和|永和|新莊|新店|樹林|鶯歌|三峽|淡水|汐止|瑞芳|土城|蘆洲|五股|泰山|林口|深坑|石碇|"
             "坪林|三芝|石門|八里|平溪|雙溪|貢寮|金山|萬里|烏來",
    "桃園市": "桃園|中壢|平鎮|八德|楊梅|蘆竹|大溪|龜山|大園|觀音|新屋|龍潭|復興",
    "臺中市": "中|東|南|西|北|北屯|西屯|南屯|太平|大里|霧峰|烏日|豐原|后里|石岡|東勢|和平|新社|潭子|大雅|神岡|"
             "大肚|沙鹿|龍井|梧棲|清水|大甲|外埔|大安",
    "臺南市": "中西|東|南|北|安平|安南|永康|歸仁|新化|左鎮|玉井|楠西|南化|仁德|關廟|龍崎|官田|麻豆|佳里|西港|七股|"
             "將軍|學甲|北門|新營|後壁|白河|東山|六甲|下營|柳營|鹽水|善化|大內|山上|新市|安定",
}
_DISTRICT_CITIES: dict[str, list[str]] = {}
for _city, _names in CITY_DISTRICTS.items():
    for _d in _names.split("|"):
        _DISTRICT_CITIES.setdefault(_d, []).append(_city)
# 同名行政區（或與其他縣市同名，如新竹市東區、嘉義市西區、基隆市中正區）：地址沒寫縣市時，用座標判斷。
# 值為各縣市該區的概略中心點（緯度, 經度），距離 _NEAR_KM 公里內才算。
_AMBIGUOUS = {
    "大安": {"臺北市": (25.026, 121.543), "臺中市": (24.347, 120.586)},
    "東": {"臺中市": (24.137, 120.700), "臺南市": (22.982, 120.224)},
    "南": {"臺中市": (24.115, 120.662), "臺南市": (22.958, 120.186)},
    "北": {"臺中市": (24.160, 120.682), "臺南市": (23.007, 120.208)},
    "西": {"臺中市": (24.141, 120.664)},
}
_NEAR_KM = 8.0
_CITY = re.compile(r"(?:臺|台)北[市縣]|新北市|桃園[市縣]|(?:臺|台)中[市縣]|(?:臺|台)南[市縣]")
_ABBR = re.compile(r"^(?:\d{3,6})?(北|中|南|桃)市")  # 「北市中正區…」「中市西屯區…」
_ABBR_CITY = {"北": "臺北市", "中": "臺中市", "南": "臺南市", "桃": "桃園市"}
# 要帶「市／縣」：臺北市也有金門街、高雄街等以縣市命名的街道
_OTHER_CITY = re.compile(r"(?:基隆|新竹|嘉義)市|高雄[市縣]|"
                         r"(?:新竹|苗栗|彰化|南投|雲林|嘉義|屏東|宜蘭|花蓮|臺東|台東|澎湖|金門|連江)縣")
_DISTRICT = re.compile(r"^(?:\d{3,6})?(?P<d>" + "|".join(sorted(_DISTRICT_CITIES, key=len, reverse=True)) + r")區")


def _norm_city(name: str) -> str:
    """'台中市' / '臺中縣' -> '臺中市'；'臺北縣' -> '新北市'。"""
    name = name.replace("台", "臺")
    return {"臺北縣": "新北市", "桃園縣": "桃園市", "臺中縣": "臺中市", "臺南縣": "臺南市"}.get(name, name)


def _float(v) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def city_of(location: str | None, name: str | None = None, lng=None, lat=None) -> str | None:
    """收錄的縣市（臺北市、新北市、桃園市、臺中市、臺南市）或 None。

    文化部資料常省略縣市，只寫「中正區八德路…」，這時改看行政區；各縣市都有的「東區」「南區」等，
    以及與基隆、新竹、嘉義同名的行政區，再用座標判斷，沒有座標時不收（臺北市的中正、中山、信義、大安區除外）。
    """
    loc = re.sub(r"\s+", "", squash(location))
    m = _CITY.search(loc)
    if m:
        return _norm_city(m.group(0))
    m = _ABBR.match(loc)
    if m:
        return _ABBR_CITY[m.group(1)]
    if _OTHER_CITY.search(loc) or _OTHER_CITY.search(squash(name)):
        return None
    m = _DISTRICT.match(loc)
    if not m:
        return None
    district = m.group("d")
    x, y = _float(lng), _float(lat)
    if district in ("中正", "中山", "信義"):  # 基隆市也有：經度約 121.7 以東的是基隆
        return None if x is not None and x > 121.66 else "臺北市"
    if district in _AMBIGUOUS:
        if x is None or y is None:
            return "臺北市" if district == "大安" else None
        best = min(_AMBIGUOUS[district].items(), key=lambda kv: distance_km(y, x, *kv[1]))
        return best[0] if distance_km(y, x, *best[1]) <= _NEAR_KM else None
    return _DISTRICT_CITIES[district][0]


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

# 與展期、地點欄位重複，或只是工作人員名單的短行；以及只有段落標題的行
_DESC_LABEL = re.compile(r"^(?:日期|展期|展覽期間|展覽日期|展出時間|時間|地點|展覽地點|地址|策展人|策展團隊|展覽顧問|展覽監督|"
                         r"主辦單位|協辦單位|指導單位|承辦單位|贊助單位)\s*[：:｜]")
_DESC_HEADING = re.compile(r"^(?:展覽概述|展覽簡介|展覽介紹|展覽總說|展覽總論)\s*[：:｜]?\s*")


def clean_desc(text: str | None) -> str | None:
    """去掉與展期、地點欄位重複的開頭行、工作人員名單與段落標題。"""
    if not text:
        return None
    lines = [ln for ln in text.splitlines() if not (_DESC_LABEL.match(ln) and len(ln) <= 60)]
    lines = [_DESC_HEADING.sub("", ln) for ln in lines]
    return truncate("\n".join(ln for ln in lines if ln).strip(), DESC_LIMIT)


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
         desc=None, url=None, fee=None, hours=None, kid_hint=None) -> dict:
    title = squash(title)
    place = squash(place) or None
    if place:  # 「松山文創園區 藝思空間」->「藝思空間」；「綠美圖的各個角落」是一句話，保留原文
        for name in sorted({venue.get("name") or "", *(venue.get("aliases") or [])}, key=len, reverse=True):
            if name and place.startswith(name) and not place[len(name):].startswith("的"):
                place = place[len(name):].strip(" -–—_：:、｜|／/") or None
                break
    desc = clean_desc(desc)
    kid, why = kid_reason(venue, title, place, desc, kid_hint)
    rec = {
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
    ages = age_text(title, desc)
    if ages:
        rec["ageText"] = ages
    return rec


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
    return json.loads(fx.request(url, **kw).lstrip("\ufeff"))


def _text(fragment: str | None) -> str:
    return squash(strip_tags(fragment or ""))


def _hash_id(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


# ---------------------------------------------------------------- 文化部藝文活動開放資料

def culture_tab(name: str) -> str:
    """文化部資料的場館分到哪個分頁：美術館與藝文空間為「美術館」；博物館（「…工藝博物館」等）為「展覽」。"""
    if "博物館" in name and "美術" not in name:
        return "expo"
    return "art" if ART_VENUE.search(name) else "expo"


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
            city = city_of(s.get("location"), s.get("locationName"), s.get("longitude"), s.get("latitude"))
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
        if covered:  # 依地址補上機構名稱時，原本的場地名稱（「第一特展室」）就是展區
            venue, place = covered, place or (name if name != covered["name"] else None)
        else:
            if addr and not _CITY.search(addr):  # 「中正區八德路…」「中市西屯區…」補上完整縣市名稱
                addr = city + _ABBR.sub("", re.sub(r"^\d{3,6}(?=\D)", "", addr))
            venue = {"id": None, "name": name or addr or city, "tab": culture_tab(name),
                     "city": city, "address": addr or None}
        url = squash(it.get("sourceWebPromote")) or squash(it.get("webSales"))
        if not safe_url(url):
            url = ("https://cloud.culture.tw/frontsite/inquiry/eventInquiryAction.do?method=showEventDetail&uid="
                   + urllib.parse.quote(uid))
        rec = make(venue, CULTURE, uid, title,
                   start=slash_date(it.get("startDate")), end=slash_date(it.get("endDate")),
                   place=place, desc=strip_tags(it.get("descriptionFilterHtml")), url=url, fee=fee_text(price))
        if (SHOP.search(title) and not rec["kid"]) or TICKET.search(title):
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


# ---------------------------------------------------------------- 文化部所屬機關網站（中正紀念堂、國美館）

_FREE_MARK = re.compile(r"[（(]\s*免費參觀\s*[）)]")


def parse_moc(page: str, venue: dict, base: str) -> list[dict]:
    """文化部所屬機關網站共用的「活動訊息」圖文列表（國立中正紀念堂、國立臺灣美術館）。

    線上展覽，以及設定檔 skipPlaces 列出的館外展出地點（例如國美館在機場、臺北的展覽）不收錄。
    """
    skip = re.compile(venue["skipPlaces"]) if venue.get("skipPlaces") else None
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
        if ONLINE.search(title) or ONLINE.search(place or "") or (skip and skip.search(place or "")):
            continue
        out.append(make(venue, f"ex-{venue['id']}", act.group(1) if act else _hash_id(title), title,
                        start=start, end=end, place=place, desc=desc or None, url=url,
                        fee="免費" if free else None))
    headings = venue.get("headings") or ["最新展覽"]
    if not out and "div-activity" not in page and not any(h in page for h in headings):
        raise ValueError(f"{venue['name']}展覽列表格式改變")
    return out


def scrape_moc(fx: Fetcher, venue: dict, log) -> list[dict]:
    out = []
    for url in venue.get("urls") or [venue["url"]]:  # 國美館：當期展覽、展覽預告
        out += parse_moc(fx.request(url), venue, url)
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


# ---------------------------------------------------------------- 新板藝廊（新北市文化局）

_XB_ITEM = re.compile(r'<div class="cat"><span>分類：</span>\s*([^<]*?)\s*</div>\s*<div class="title">\s*'
                      r'<a href="([^"]*xceventsnews/cont\?[^"]*)"[^>]*?\stitle="([^"]*)"', re.S)
_XB_PERIOD = re.compile(r'活動期間：</span>\s*<span class="cont">\s*([^<]+?)\s*</span>')
_XB_BODY = re.compile(r'<div class="editable_content[^"]*"[^>]*>(.*?)<div class="(?:content_info|post_info)', re.S)
_XB_PREVIEW = re.compile(r"^【[^】]{0,6}預告】\s*")  # 「【展覽預告】Prism14+…」


def parse_xinban_list(page: str, base: str) -> list[dict]:
    """新北市文化局附屬館園的列表頁（當期展覽、展演訊息）-> [{sid, category, title, url}]。"""
    if "ListPicText" not in page:
        raise ValueError("新板藝廊列表格式改變")
    out = []
    for m in _XB_ITEM.finditer(page):
        cat, href, title = m.groups()
        href = href.replace("&amp;", "&")
        sid = re.search(r"[?&]sid=([^&]+)", href)
        if sid:
            out.append({"sid": sid.group(1), "category": squash(cat), "url": urllib.parse.urljoin(base, href),
                        "title": zh_title(_XB_PREVIEW.sub("", _text(title)))})
    return out


def parse_xinban_detail(page: str) -> dict:
    """內文頁：「活動期間：2026-11-27 ~ 2027-01-24」與介紹文字。"""
    m = _XB_PERIOD.search(page)
    start, end = parse_period(m.group(1)) if m else (None, None)
    body = _XB_BODY.search(page)
    return {"start": start, "end": end, "desc": strip_tags(body.group(1)) if body else None}


def scrape_xinban(fx: Fetcher, venue: dict, log) -> list[dict]:
    """當期展覽列表的每一檔，加上展演訊息裡分類為「展覽資訊」的展覽預告（與當期展覽同名的不重複讀取）。"""
    rows = parse_xinban_list(fx.request(venue["url"]), venue["url"])
    if venue.get("noticesUrl"):
        cats = venue.get("noticeCategories") or ["展覽資訊"]
        for r in parse_xinban_list(fx.request(venue["noticesUrl"]), venue["noticesUrl"]):
            if r["category"] in cats and not any(same_title(r["title"], x["title"]) for x in rows):
                rows.append(r)
    out = []
    for r in rows:
        detail = parse_xinban_detail(fx.request(r["url"]))
        if not detail["start"] and not detail["end"]:
            log(f"  ! 新板藝廊：看不出展期，未列出：{r['title']}")
            continue
        out.append(make(venue, "ex-xinban", r["sid"], r["title"], start=detail["start"], end=detail["end"],
                        desc=detail["desc"], url=r["url"], fee=venue.get("fee"), hours=venue.get("hours")))
    return out


# ---------------------------------------------------------------- 國立自然科學博物館

def parse_nmns(page: str, venue: dict, base: str) -> list[dict]:
    out = []
    for m in re.finditer(r'<div class="h4">\s*<a href="([^"]*/(Exhibition-\d+)/?)"[^>]*>(.*?)</a>\s*</div>\s*'
                         r'<ul class="exhibits_text">(.*?)</ul>', page, re.S):
        href, xid, raw_title, info = m.groups()
        title = _text(raw_title)
        if not title:
            continue

        def li(cls: str) -> str | None:
            x = re.search(rf'<li class="{cls}">(.*?)</li>', info, re.S)
            return _text(x.group(1)) or None if x else None

        start, end = parse_period(li("calendar-icon"))
        out.append(make(venue, "ex-nmns", xid, title, start=start, end=end, place=li("map-icon"),
                        hours=li("clock-icon"), url=urllib.parse.urljoin(base, href)))
    if not out and "exhibits_text" not in page and "page-display" not in page:
        raise ValueError("科博館展覽列表格式改變")
    return out


# ---------------------------------------------------------------- 臺南市美術館

_HANGUL = re.compile(r"[\uac00-\ud7af]")
_KANA = re.compile(r"[\u3040-\u30ff]")


_CJK = re.compile(r"[\u4e00-\u9fff]")


def zh_title(text: str | None) -> str:
    """去掉中英並列文字的英文部分：「搜查記：警察異能館 Investigation Chronicles」->「搜查記：警察異能館」，
    「16 核心展館 + 16 衛星展館╱16 Main Venues…」->「16 核心展館 + 16 衛星展館」。"""
    text = squash(text)
    parts = [x for x in re.split(r"\s*[╱／|｜]\s*", text) if _CJK.search(x)]
    head = "／".join(parts) if parts else text
    head = re.sub(r"(?<=[\u4e00-\u9fff」』）)])\s+[A-Za-z][\x20-\x7e’‘“”–—]*$", "", head).strip()
    return head or text


def parse_tnam_list(page: str, base: str) -> tuple[list[dict], int]:
    if "display-item" not in page and "unit_title" not in page:
        raise ValueError("南美館展覽列表格式改變")
    out, seen = [], set()
    for m in re.finditer(r'<a class="display-item" href="([^"]*exhibition/detail/(\d+))"[^>]*>(.*?)</a>', page, re.S):
        href, xid, body = m.groups()
        if xid in seen:  # 同一檔展覽在大圖區與列表區各出現一次
            continue
        seen.add(xid)
        subject = re.search(r'<div class="subject">(.*?)</div>', body, re.S)
        title = _text(subject.group(1)) if subject else ""
        if not title or _HANGUL.search(title) or len(_KANA.findall(title)) >= 3:
            continue  # 日文、韓文版的同一檔展覽
        dates = re.findall(r'<span class="date[^"]*">([^<]*)</span>', body)
        place = re.search(r'<div class="location">(.*?)</div>', body, re.S)
        out.append({"id": xid, "title": zh_title(title), "url": urllib.parse.urljoin(base, href),
                    "start": slash_date(dates[0]) if dates else None,
                    "end": slash_date(dates[1]) if len(dates) > 1 else None,
                    "place": (zh_title(_text(place.group(1))) or None) if place else None})
    last = max([int(x) for x in re.findall(r"[?&]page=(\d+)", page)] or [1])
    return out, last


def parse_tnam_detail(page: str) -> str | None:
    intro = re.search(r'<div class="intro">(.*?)</div>', page, re.S)  # 第一段是展覽介紹（其後是藝術家、工作人員名單）
    if intro and strip_tags(intro.group(1)):
        return strip_tags(intro.group(1))
    meta = re.search(r'<meta name="description" content="([^"]*)"', page)
    return squash(meta.group(1)) if meta else None


def scrape_tnam(fx: Fetcher, venue: dict, today: date, horizon: date, log) -> list[dict]:
    items: list[dict] = []
    for url in venue["urls"]:  # 當期展覽、展覽預告
        found, pages = parse_tnam_list(fx.request(url), venue["base"])
        for n in range(2, min(pages, venue.get("maxPages", 3)) + 1):
            found += parse_tnam_list(fx.request(f"{url}?page={n}"), venue["base"])[0]
        items += found
    out, seen = [], set()
    for it in in_window(items, today, horizon):
        if it["id"] in seen:
            continue
        seen.add(it["id"])
        desc = None
        if len(seen) <= venue.get("maxDetails", 12):
            try:
                desc = parse_tnam_detail(fx.request(it["url"]))
            except Exception as exc:  # noqa: BLE001 - 介紹頁失敗不影響列表
                log(f"  ! 南美館展覽介紹讀取失敗：{it['title']}（{exc}）")
        out.append(make(venue, "ex-tnam", it["id"], it["title"], start=it["start"], end=it["end"],
                        place=it["place"], desc=desc, url=it["url"]))
    return out


# ---------------------------------------------------------------- 國立臺灣歷史博物館

def parse_nmth(page: str, venue: dict, base: str) -> list[dict]:
    out = []
    for m in re.finditer(r'<a\s+href="([^"]*News_Content2\.aspx\?[^"]*?s=(\d+)[^"]*)"[^>]*?\stitle="([^"]*)"[^>]*>(.*?)</a>',
                         page, re.S):
        href, sid, raw_title, body = m.groups()
        title = squash(raw_title)
        if not title:
            continue

        def column(label: str) -> str:
            x = re.search(rf"<span>\s*{label}\s*</span>(.*?)</div>", body, re.S)
            return _text(x.group(1)) if x else ""

        desc = re.search(r'<div class="p">(.*?)</div>', body, re.S)
        start, end = parse_period(column("日期"))
        out.append(make(venue, "ex-nmth", sid, title, start=start, end=end, place=column("地點") or None,
                        desc=re.sub(r"(?:\.{3}|…)$", "…", strip_tags(desc.group(1))) if desc else None,
                        url=urllib.parse.urljoin(base, href.replace("&amp;", "&"))))
    if not out and not any(h in page for h in venue.get("headings") or ["當期特展"]):
        raise ValueError("臺史博展覽列表格式改變")
    return out


# ---------------------------------------------------------------- 臺中市立美術館

def tcam_date(value) -> str | None:
    v = squash(str(value or ""))
    return v if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v) else None


def parse_tcam_list(data) -> list[dict]:
    posts = ((data or {}).get("data") or {}).get("posts") if isinstance(data, dict) else None
    if posts is None:
        raise ValueError("中美館回應格式改變（缺少 posts）")
    out = []
    for r in posts:
        if not isinstance(r, dict):
            continue
        slug, title = squash(r.get("url")), squash(r.get("title"))
        if not slug or not title:
            continue
        cats = [squash(c.get("name")) for c in r.get("category") or [] if isinstance(c, dict)]
        out.append({"id": slug, "title": title, "start": tcam_date(r.get("open_date")),
                    "end": tcam_date(r.get("end_date")), "place": squash(r.get("location")) or None,
                    "categories": [c for c in cats if c]})
    return out


def parse_tcam_detail(data) -> dict:
    page = (((data or {}).get("data") or {}).get("pageData") or {}) if isinstance(data, dict) else {}
    info = page.get("info_data") or {}
    blocks = (page.get("exhibition_content") or {}).get("article_builder") or []
    text = next((b.get("cotent") or b.get("content") for b in blocks
                 if isinstance(b, dict) and b.get("acf_fc_layout") == "editor"), None)
    cats = [squash(c.get("name")) for c in info.get("categories") or [] if isinstance(c, dict)]
    return {"desc": strip_tags(text) if text else None, "categories": cats}


def scrape_tcam(fx: Fetcher, venue: dict, today: date, horizon: date, log) -> list[dict]:
    items: list[dict] = []
    for kind in ("current", "upcoming"):
        query = urllib.parse.urlencode({"lang": "zh", "sort": kind, "categories": "exhibition-type",
                                        "page": 1, "posts_per_page": 30})
        items += parse_tcam_list(_json(fx, f"{venue['api']}/exhibition-post?{query}"))
    kid_cats = venue.get("kidCategories") or {}
    out, seen = [], set()
    for it in in_window(items, today, horizon):
        if it["id"] in seen:
            continue
        seen.add(it["id"])
        slug = urllib.parse.quote(urllib.parse.unquote(it["id"]), safe="-_.~")
        detail = {}
        if len(seen) <= venue.get("maxDetails", 12):
            try:
                detail = parse_tcam_detail(_json(fx, f"{venue['api']}/exhibition/{slug}"))
            except Exception as exc:  # noqa: BLE001
                log(f"  ! 中美館展覽介紹讀取失敗：{it['title']}（{exc}）")
        cats = it["categories"] + (detail.get("categories") or [])  # 列表與介紹頁的展覽分類
        hint = next((kid_cats[c] for c in cats if c in kid_cats), None)
        out.append(make(venue, "ex-tcam", it["id"], it["title"], start=it["start"], end=it["end"],
                        place=it["place"], desc=detail.get("desc"), kid_hint=hint,
                        url=f"https://www.tcam.museum/zh/exhibition/{slug}"))
    return out


# ---------------------------------------------------------------- 桃園市立美術館

_NEXT = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


def parse_tmofa(page: str, venue: dict, today: date) -> list[dict]:
    """官網首頁內嵌的最新展覽（展覽列表頁有防護驗證，只讀首頁）。各分館依 branches 設定地址與親子判斷。"""
    m = _NEXT.search(page or "")
    data = json.loads(m.group(1)) if m else {}
    home = ((((data.get("props") or {}).get("pageProps") or {}).get("initialReduxState") or {}).get("home") or {})
    rows = home.get("exhibition")
    if not isinstance(rows, list):
        raise ValueError("桃園市立美術館首頁格式改變（找不到展覽）")
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        title = squash(r.get("title"))
        if r.get("lang") != "ch" or not title:
            continue
        branch = squash((r.get("museum") or {}).get("title")) or squash(r.get("location"))
        cfg = (venue.get("branches") or {}).get(branch)
        here = dict(venue, name=branch, **cfg) if cfg else venue
        start, end = utc_iso_date(r.get("show_start")), utc_iso_date(r.get("show_end"))
        url = venue["upcomingUrl"] if start and start > today.isoformat() else venue["listUrl"]
        place = squash(r.get("location"))
        out.append(make(here, "ex-tmofa", r.get("id"), title, start=start, end=end,
                        place=None if place == here["name"] else place or None,
                        desc=strip_tags(r.get("content")), url=url))
    return out


# ---------------------------------------------------------------- entry points

def labels(cfg: dict) -> dict[str, str]:
    """來源 id -> 顯示名稱（文化部在前，其餘依設定檔順序）。"""
    out = {CULTURE: (cfg.get("culture") or {}).get("label") or CULTURE_LABEL}
    for v in cfg.get("venues") or []:
        out[f"ex-{v['id']}"] = v["name"]
    return out


# 場館卡片（網站「場館資訊」）用到的設定欄位；開放日與休館日另由 opendays.annotate 推算
VENUE_CARD_KEYS = ("name", "short", "tab", "city", "kind", "address", "hours", "fee", "lat", "lng", "approx", "kidAreas",
                   "allKid", "checked", "openDays", "onHolidays", "closedOn", "afterHoliday", "closedRules",
                   "closedDates")


def venue_cards(cfg: dict) -> list[dict]:
    """設定檔的展館與分館 -> 場館卡片資料（依設定檔順序；分館接在本館後面，parent 為本館 id）。"""
    out = []
    for v in cfg.get("venues") or []:
        card = {k: v[k] for k in VENUE_CARD_KEYS if k in v}
        card.update({"id": v["id"], "url": v.get("site"), "source": f"ex-{v['id']}"})
        out.append(card)
        for name, b in (v.get("branches") or {}).items():
            if not b.get("id"):
                continue
            branch = {k: b[k] for k in VENUE_CARD_KEYS if k in b}
            branch.update({"id": b["id"], "name": name, "tab": v["tab"], "city": b.get("city") or v["city"],
                           "url": b.get("site") or v.get("site"), "source": f"ex-{v['id']}", "parent": v["id"]})
            out.append(branch)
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
        elif vid in ("cksmh", "ntmofa"):
            items = scrape_moc(fx, venue, log)
        elif vid == "ntsec":
            items = parse_ntsec(fx.request(venue["url"]), venue, venue["url"])
        elif vid == "ntcam":
            items = scrape_ntcam(fx, venue, log)
        elif vid == "juming":
            items = parse_juming(fx.request(venue["url"]), venue)
        elif vid == "xinban":
            items = scrape_xinban(fx, venue, log)
        elif vid == "nmns":
            items = parse_nmns(fx.request(venue["url"]), venue, venue["url"])
        elif vid == "tnam":
            items = scrape_tnam(fx, venue, today, horizon, log)
        elif vid == "nmth":
            items = parse_nmth(fx.request(venue["url"]), venue, venue["url"])
        elif vid == "tcam":
            items = scrape_tcam(fx, venue, today, horizon, log)
        elif vid == "tmofa":
            items = parse_tmofa(fx.request(venue["url"]), venue, today)
        else:
            raise ValueError(f"沒有 {vid} 的擷取程式")
    items = in_window(items, today, horizon)
    log(f"  {labels(cfg)[src]}：{len(items)} 檔展覽，親子相關 {sum(1 for e in items if e['kid'])} 檔")
    return items
