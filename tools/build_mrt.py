#!/usr/bin/env python3
"""產生 docs/assets/mrt.json：「場館資訊」地圖上的捷運車站與路線。

資料來源（臺北大眾捷運股份有限公司，政府資料開放授權條款第 1 版）：
- 臺北捷運車站資料服務（https://data.gov.tw/dataset/131734）：各站代碼、站名與位置
- 臺北捷運路線車站資料服務（https://data.gov.tw/dataset/131326）：各路線的車站順序
- 臺北捷運車站出入口座標（https://data.gov.tw/dataset/128428）：環狀線（新北捷運營運）的車站
  不在上面兩份資料裡，改用各站出入口座標的平均位置；環狀線的車站順序寫在下方 Y_LINE

捷運路網很少變動，有新路線或新車站通車時再執行一次（只用 Python 標準程式庫，需要能連到 data.taipei）：
    python3 -I tools/build_mrt.py
"""
import csv
import io
import json
import math
import re
import sys
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "docs" / "assets" / "mrt.json"
UA = "Mozilla/5.0 (compatible; daycare-activity-bot/1.0)"
STATIONS_URL = "https://data.taipei/api/dataset/1eefa68d-7c8d-491b-8e75-66a161947426/resource/c77e91bf-067c-475e-917b-545ff62b7d76/download"
LINES_URL = "https://data.taipei/api/dataset/8bf00fa8-86a5-437e-b5c7-9bc0fe0e2971/resource/e3c0e67f-5916-405f-ad9a-41f52a65c2d2/download"
EXITS_URL = "https://data.taipei/api/dataset/cfa4778c-62c1-497b-b704-756231de348b/resource/307a7f61-e302-4108-a817-877ccbfca7c1/download"
SOURCES = [
    {"name": "臺北捷運車站資料服務", "url": "https://data.gov.tw/dataset/131734"},
    {"name": "臺北捷運路線車站資料服務", "url": "https://data.gov.tw/dataset/131326"},
    {"name": "臺北捷運車站出入口座標", "url": "https://data.gov.tw/dataset/128428"},
]
# 路線名稱與代表色（臺北捷運的路線色）
LINES = {
    "BR": ("文湖線", "#C48C31"),
    "R": ("淡水信義線", "#E3002C"),
    "G": ("松山新店線", "#008659"),
    "O": ("中和新蘆線", "#F8B61C"),
    "BL": ("板南線", "#0070BD"),
    "Y": ("環狀線", "#FFDB00"),
}
# 環狀線第一階段（Y07 大坪林 – Y20 新北產業園區），全長約 15.4 公里
Y_LINE = ["大坪林", "十四張", "秀朗橋", "景平", "景安", "中和", "橋和", "中原", "板新", "板橋", "新埔民生", "頭前庄", "幸福", "新北產業園區"]
Y_LENGTH_KM = 15.4


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "big5", "cp950"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    raise ValueError("無法判斷檔案編碼")


def unquote(s: str) -> str:
    s = s.strip()
    return s[1:-1] if len(s) >= 2 and s[0] == s[-1] == "'" else s


def km(a, b) -> float:
    """兩點（經度, 緯度）間的大約距離（公里）"""
    lat = math.radians((a[1] + b[1]) / 2)
    dx = (a[0] - b[0]) * 111.32 * math.cos(lat)
    dy = (a[1] - b[1]) * 110.57
    return math.hypot(dx, dy)


def mean(points):
    return (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))


def build() -> dict:
    # 各站位置：同名的轉乘站（例如台北車站 R10、BL12）合併成一個點
    by_id, by_name, updated = {}, {}, ""
    for row in csv.DictReader(io.StringIO(decode(fetch(STATIONS_URL)))):
        sid = unquote(row["StationID"])
        name = unquote(row["StationName"]).strip("{}").split(",", 1)[0].strip()
        lng, lat = (float(x) for x in unquote(row["StationPosition"]).strip("{}").split(","))
        if not (121.0 < lng < 122.2 and 24.6 < lat < 25.4):
            raise ValueError(f"{sid} {name} 的位置不在臺北附近：{lng}, {lat}")
        by_id[sid] = name
        by_name.setdefault(name, []).append((lng, lat))
        updated = max(updated, unquote(row.get("UpdateTime", "")))
    if len(by_id) < 100:
        raise ValueError(f"車站資料只有 {len(by_id)} 站，可能不完整")

    # 各路線的車站順序（支線各自一段，例如新北投支線、小碧潭支線、蘆洲支線）
    # 車站資料的轉乘站只列一個代碼（例如大安只有 R05，沒有 BR09），其他代碼改用站名對應
    def resolve(sid: str, label: str) -> str:
        if sid in by_id:
            return by_id[sid]
        for name in (label, label[:-1] if label.endswith("站") else label):
            if name in by_name:
                return name
        raise ValueError(f"路線車站 {sid} {label} 不在車站資料裡")

    paths = {}
    for row in csv.DictReader(io.StringIO(decode(fetch(LINES_URL)))):
        line = unquote(row["LineID"]).split("-")[0]
        stops = re.findall(r"\{\d+,'([A-Z]+\d+[A-Z]?)','([^']*)',?\}", row["Stations"])
        if line not in LINES or len(stops) < 2:
            raise ValueError(f"看不懂的路線資料：{row['LineID']} {row['Stations'][:80]}")
        paths.setdefault(line, []).append([resolve(sid, label) for sid, label in stops])

    # 環狀線：轉乘站沿用上面的位置，其餘用出入口座標的平均位置
    exits = {}
    rows = list(csv.reader(io.StringIO(decode(fetch(EXITS_URL)))))
    for row in rows[1:]:
        m = re.match(r"^(.+?)站出口", row[1].strip())
        if m:
            exits.setdefault(m.group(1), []).append((float(row[3]), float(row[4])))
    for name in Y_LINE:
        if name not in by_name:
            if name not in exits:
                raise ValueError(f"環狀線 {name} 站沒有出入口座標")
            by_name[name] = [mean(exits[name])]
    stations = {name: mean(pts) for name, pts in by_name.items()}
    hops = [km(stations[a], stations[b]) for a, b in zip(Y_LINE, Y_LINE[1:])]
    if max(hops) > 2.5 or not (0.8 * Y_LENGTH_KM < sum(hops) <= Y_LENGTH_KM):
        raise ValueError(f"環狀線車站順序或位置有誤：站距 {['%.2f' % h for h in hops]}，合計 {sum(hops):.1f} 公里")
    paths["Y"] = [Y_LINE]

    # 檢查：車站位置與該站出入口的平均位置不應相差太遠
    for name, pts in exits.items():
        if name in stations and km(stations[name], mean(pts)) > 0.6:
            print(f"注意：{name} 站的位置與出入口平均位置相差 {km(stations[name], mean(pts)):.2f} 公里", file=sys.stderr)

    used = sorted({n for ps in paths.values() for p in ps for n in p})
    return {
        "note": "場館資訊地圖上的捷運車站與路線；由 tools/build_mrt.py 從臺北捷運公司開放資料產生，請勿手動修改",
        "updated": f"{updated[:4]}-{updated[4:6]}-{updated[6:8]}" if len(updated) == 8 else updated,
        "sources": SOURCES,
        "lines": [{"id": k, "name": LINES[k][0], "color": LINES[k][1], "paths": paths[k]} for k in LINES if k in paths],
        "stations": {n: [round(stations[n][0], 5), round(stations[n][1], 5)] for n in used},
    }


def main() -> int:
    data = build()
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"寫入 {OUT}：{len(data['stations'])} 站、{len(data['lines'])} 條路線（資料日期 {data['updated']}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
