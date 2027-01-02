#!/usr/bin/env python3
"""產生 docs/assets/rail.json：「場館資訊」地圖上的火車站（離捷運站較遠的場館標在最近的火車站旁）。

資料來源：
- 臺鐵車站基本資料集（國營臺灣鐵路股份有限公司，https://data.gov.tw/dataset/33425，政府資料開放授權條款第 1 版）：
  各站站名與位置；車站的先後順序寫在下方 LINE（西部幹線基隆到高雄，竹南到彰化走山線）
- 高鐵桃園站不在臺鐵資料裡，位置取自文化部公共藝術資料中設在該站的作品（見 HSR）

車站很少變動，沿線有新車站啟用時再執行一次（只用 Python 標準程式庫，需要能連到 ods.trc.com.tw）：
    python3 -I tools/build_rail.py
"""
import json
import math
import re
import sys
import urllib.request
from datetime import date
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "docs" / "assets" / "rail.json"
UA = "Mozilla/5.0 (compatible; daycare-activity-bot/1.0)"
# 政府資料開放平臺登記的網址在 ods.railway.gov.tw，會轉到臺鐵公司的新網域 ods.trc.com.tw
STATIONS_URL = "https://ods.trc.com.tw/tra-ods-web/ods/download/dataResource/0518b833e8964d53bfea3f7691aea0ee"
SOURCES = [
    {"name": "臺鐵車站基本資料集", "url": "https://data.gov.tw/dataset/33425"},
    {"name": "文化部公共藝術資料（高鐵桃園站）", "url": "https://cloud.culture.tw/"},
]
# 由北到南；展館最南到臺南，再往南列到高雄，地圖上的鐵路才不會在臺南站斷掉
LINE = """基隆 三坑 八堵 七堵 百福 五堵 汐止 汐科 南港 松山 臺北 萬華 板橋 浮洲 樹林 南樹林 山佳 鶯歌 鳳鳴
桃園 內壢 中壢 平鎮 埔心 楊梅 富岡 新富 北湖 湖口 新豐 竹北 北新竹 新竹 三姓橋 香山 崎頂 竹南
造橋 豐富 苗栗 南勢 銅鑼 三義 泰安 后里 豐原 栗林 潭子 頭家厝 松竹 太原 精武 臺中 五權 大慶 烏日 新烏日 成功 彰化
花壇 大村 員林 永靖 社頭 田中 二水 林內 石榴 斗六 斗南 石龜 大林 民雄 嘉北 嘉義
水上 南靖 後壁 新營 柳營 林鳳營 隆田 拔林 善化 南科 新市 永康 大橋 臺南
保安 仁德 中洲 大湖 路竹 岡山 橋頭 楠梓 新左營 左營 內惟 美術館 鼓山 三塊厝 高雄""".split()
# 沿線附近、但不是一般旅客搭車的車站（環島列車月臺、調車場）
NOT_STOPS = {"臺北-環島", "樹林調車場"}
# 基隆到高雄（經山線）約 400 公里；車站之間取直線，合計會略短
LENGTH_KM = 400
# 高鐵桃園站（經度, 緯度）：文化部公共藝術資料「氣門9號律動」，設在桃園捷運桃園高鐵站
HSR = {"高鐵桃園": (121.214799, 25.012929)}


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def km(a, b) -> float:
    """兩點（經度, 緯度）間的大約距離（公里）"""
    lat = math.radians((a[1] + b[1]) / 2)
    dx = (a[0] - b[0]) * 111.32 * math.cos(lat)
    dy = (a[1] - b[1]) * 110.57
    return math.hypot(dx, dy)


def parse_gps(text: str) -> tuple[float, float]:
    """「緯度 經度」（順序相反也看得懂）-> (經度, 緯度)"""
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", text or "")]
    if len(nums) != 2:
        raise ValueError(f"看不懂的位置：{text!r}")
    lat, lng = sorted(nums)
    if not (119.9 < lng < 122.1 and 21.8 < lat < 25.4):
        raise ValueError(f"位置不在臺灣：{text!r}")
    return lng, lat


def build() -> dict:
    rows = json.loads(fetch(STATIONS_URL).decode("utf-8-sig"))
    if len(rows) < 200:
        raise ValueError(f"車站資料只有 {len(rows)} 站，可能不完整")
    gps = {r["stationName"].strip().replace("台", "臺"): r.get("gps") for r in rows}
    missing = [n for n in LINE if not gps.get(n)]
    if missing:
        raise ValueError(f"臺鐵資料沒有這些車站的位置（改名或廢止時請更新 LINE）：{'、'.join(missing)}")
    stations = {n: parse_gps(gps[n]) for n in LINE}

    # 檢查：相鄰兩站的距離與全長合理，代表順序與位置沒有錯置
    hops = [(km(stations[a], stations[b]), a, b) for a, b in zip(LINE, LINE[1:])]
    far = [f"{a}→{b} {d:.1f} 公里" for d, a, b in hops if not 0.5 < d < 12]
    total = sum(d for d, _, _ in hops)
    if far or not 0.9 * LENGTH_KM < total <= LENGTH_KM:
        raise ValueError(f"車站順序或位置有誤：{'、'.join(far) or '站距正常'}，合計 {total:.0f} 公里")
    # 提醒：沿線有新啟用的車站時，要加進 LINE
    for name, pos in gps.items():
        if name in stations or name in NOT_STOPS or not pos:
            continue
        p = parse_gps(pos)
        d, a, b = min((km(p, stations[a]) + km(p, stations[b]) - h, a, b) for h, a, b in hops)
        if d < 0.15:
            print(f"注意：{name} 站在 {a} 與 {b} 之間，沒有列進 LINE", file=sys.stderr)

    stations.update(HSR)
    return {
        "note": "場館資訊地圖上的火車站；由 tools/build_rail.py 從臺鐵公司開放資料產生，請勿手動修改",
        "fetched": date.today().isoformat(),
        "sources": SOURCES,
        "line": LINE,
        "stations": {n: [round(x, 5), round(y, 5)] for n, (x, y) in stations.items()},
    }


def main() -> int:
    data = build()
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"寫入 {OUT}：{len(data['stations'])} 站（{data['fetched']} 下載）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
