"""Orchestrates all sources and writes docs/data/{venues,events,spaces,exhibitions}.json.

Each source runs independently. If one fails, its previous (still upcoming)
records are kept and flagged as stale, so a temporary outage never empties
the site. The exception is 文化部親子展演: when its data stays incomplete after
retries, nothing from it is listed and the page shows its notice instead
(Sources.withheld), as the site owner asked.

新北親子館的入館時段（kind=space，數量多、網頁預設不顯示）另存 spaces.json，
網頁勾選「新北親子館免費自由玩時段」時才下載；各館 7 天內可預約的時段數則先算好放在 venues.json（openSlots）。

「場館資訊」的「今天／明天開放」：各館的每週開放日、國定假日的開放方式與推算出的休館日
（opendays.annotate），以及辦公日曆表的國定假日（venues.json 的 holidays）；
展覽分頁的場館卡片寫在 exhibitions.json 的 venues。

各館的嬰幼兒設施（哺乳室、尿布台、寶寶區等）與自費場館的「1 大 1 嬰」票價由人工查核官方資料，
寫在 config/facilities.json，每次更新時併入場館的 fac 欄位（facilities.attach）。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import timedelta
from pathlib import Path

from . import culture, exhibitions, facilities, friendly, hsinyi, library, ncfm, newtaipei, opendays, taichung, taipei, toybank
from .common import Fetcher, nearby, now_tw, today_tw

ROOT = Path(__file__).resolve().parent.parent
SPACE_KIND = "space"
SOURCE_LABELS = {
    "taipei": "台北育兒網（臺北市親子館）",
    "friendly": "台北育兒網（臺北市育兒友善園，不含活動）",
    "ntpc": "新北育兒資訊網（新北市親子館）",
    "hsinyi": "信誼好好生活廣場（信誼小太陽親子館、台中信誼親子書房）",
    "tc": "臺中市政府資料開放平台（臺中市親子館名冊，不含活動）",
    "ncfm": "國家兒童未來館籌備處（願景館、活動公告）",
    "toybank": "新北市玩具銀行（玩聚窩入館須知、活動報報）",
    "culture": "文化部藝文活動開放資料（親子展演）",
    "lib-ntpc": "新北市立圖書館（活動報名網、說故事公告）",
    "lib-tpml": "臺北市立圖書館（每月藝文活動表）",
    "holidays": "新北市資料開放平台（政府行政機關辦公日曆表，判斷國定假日）",
}
LIBRARY_SCRAPERS = {"lib-ntpc": ("ntpc", library.scrape_ntpc), "lib-tpml": ("tpml", library.scrape_tpml)}


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _compact(r: dict) -> dict:
    return {k: v for k, v in r.items() if v is not None and v is not False and v != []}


def _record_lines(key: str, rows: list[dict]) -> str:
    body = ",\n".join("    " + json.dumps(_compact(r), ensure_ascii=False, sort_keys=True) for r in rows)
    return f'  "{key}": [\n{body}\n  ]'


def dump_lines(obj: dict, list_key: str) -> str:
    """Pretty header, one record per line for the big list and other lists of records (diff friendly)."""
    parts = []
    for k, v in obj.items():
        if k == list_key:
            continue
        if isinstance(v, list) and v and all(isinstance(r, dict) for r in v):
            parts.append(_record_lines(k, v))
        else:
            parts.append(f"  {json.dumps(k, ensure_ascii=False)}: "
                         + json.dumps(v, ensure_ascii=False, indent=2).replace("\n", "\n  "))
    parts.append(_record_lines(list_key, obj.get(list_key) or []))
    return "{\n" + ",\n".join(parts) + "\n}\n"


def previous_events(out_dir: Path) -> dict:
    """上次的 events.json，加上另存在 spaces.json 的入館時段（舊版 events.json 本身就含入館時段）。"""
    doc = load_json(out_dir / "events.json")
    spaces = load_json(out_dir / "spaces.json").get("events") or []
    return {**doc, "events": (doc.get("events") or []) + spaces}


def open_slots(spaces: list[dict]) -> dict[str, dict[str, int]]:
    """{場館 id: {日期: 可預約的入館時段數}}，網頁用來顯示「7 天內可預約時段」。"""
    out: dict[str, dict[str, int]] = {}
    for e in spaces:
        if e.get("status") == "open" and e.get("venueId"):
            days = out.setdefault(e["venueId"], {})
            days[e["date"]] = days.get(e["date"], 0) + 1
    return {vid: dict(sorted(days.items())) for vid, days in out.items()}


class Sources:
    """One output file's records, collected source by source, plus each source's status."""

    def __init__(self, prev_doc: dict, list_key: str, labels: dict, alive, stamp: str):
        self.prev = prev_doc.get(list_key) or []
        self.prev_status = prev_doc.get("sources") or {}
        self.labels = labels
        self.alive = alive  # 上次的資料是否仍值得沿用（活動未過期、展覽未結束）
        self.stamp = stamp
        self.records: list[dict] = []
        self.status: dict[str, dict] = {}

    def _previous(self, src: str) -> list[dict]:
        return [r for r in self.prev if r.get("source") == src and self.alive(r)]

    def succeeded(self, src: str, items: list[dict]) -> None:
        self.records.extend(items)
        self.status[src] = {"label": self.labels[src], "ok": True, "error": None,
                            "count": len(items), "updatedAt": self.stamp}

    def failed(self, src: str, error: str) -> None:
        """抓取失敗：沿用上次仍有效的資料，並標示 stale。"""
        kept = [dict(r, stale=True) for r in self._previous(src)]
        self.records.extend(kept)
        prev = self.prev_status.get(src) or {}
        self.status[src] = {"label": self.labels[src], "ok": False, "error": error,
                            "count": len(kept), "updatedAt": prev.get("updatedAt")}

    def withheld(self, src: str, error: str, notice: str) -> None:
        """抓取失敗且不沿用舊資料：這個來源的資料暫不列出，網站顯示 notice。"""
        prev = self.prev_status.get(src) or {}
        self.status[src] = {"label": self.labels[src], "ok": False, "error": error, "count": 0,
                            "updatedAt": prev.get("updatedAt"), "withheld": True, "notice": notice}

    def skipped(self, src: str) -> None:
        """--sources 沒選到的來源：原樣沿用上次的資料與狀態，不當成失敗。"""
        kept = self._previous(src)
        self.records.extend(kept)
        prev = self.prev_status.get(src)
        self.status[src] = (dict(prev, label=self.labels[src], count=len(kept)) if prev else
                            {"label": self.labels[src], "ok": False, "error": "skipped",
                             "count": 0, "updatedAt": None})


def pick_sources(arg: str, event_ids, expo_ids) -> set[str]:
    """--sources：逗號分隔的來源 id；events、exhibitions 代表整組。"""
    if not arg:
        return set(event_ids) | set(expo_ids)
    picked: set[str] = set()
    for s in (x.strip() for x in arg.split(",")):
        if s == "events":
            picked |= set(event_ids)
        elif s == "exhibitions":
            picked |= set(expo_ids)
        elif s:
            picked.add(s)
    return picked


# 公開的資料檔只寫出地點的名稱與各館屬於哪些地點分頁：不寫地點座標、半徑與距離，
# 也不依遠近排序，避免有人由距離或遠近順序推算出各地點的位置。
PUBLIC_LOCATION_KEYS = ("id", "name", "fullName", "districts")
VENUE_ORDER = {"public": 0, "library": 1, "paid": 2}


def public_locations(locations: list[dict]) -> list[dict]:
    return [{k: loc[k] for k in PUBLIC_LOCATION_KEYS if k in loc} for loc in locations]


def public_near(near, order: list[str]) -> list[str]:
    """[{"loc": "east", "km": 1.2}, …] 或舊資料的地點代號 → 依設定檔地點順序排列的地點代號。"""
    ids = {n["loc"] if isinstance(n, dict) else n for n in near or []}
    return [loc for loc in order if loc in ids]


def paid_venue(cfg_v: dict, locations: list[dict]) -> dict:
    venue = {k: v for k, v in cfg_v.items() if k != "locations"}
    venue.update({
        "source": "static",
        "type": "paid",
        "calendars": [],
        "closures": [],
        "near": cfg_v.get("locations") or [],  # 自費場館顯示在哪些地點由設定檔指定
    })
    return venue


def run(args) -> int:
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    out_dir = Path(args.out)
    locations = cfg["locations"]
    today = today_tw()
    horizon = today + timedelta(days=cfg["horizonDays"])
    space_horizon = today + timedelta(days=cfg["spaceHorizonDays"])
    now = now_tw()
    stamp = now.isoformat()
    xcfg = cfg.get("exhibitions") or {}
    expo_labels = exhibitions.labels(xcfg) if xcfg else {}
    known = list(SOURCE_LABELS) + list(expo_labels)
    selected = pick_sources(args.sources, SOURCE_LABELS, expo_labels)
    unknown = sorted(selected - set(known))
    if unknown:
        log(f"未知的來源（略過）：{', '.join(unknown)}；可用：{', '.join(known)}")

    prev_venues = load_json(out_dir / "venues.json")
    fx = Fetcher(min_interval=args.delay)
    ev = Sources(previous_events(out_dir), "events", SOURCE_LABELS,
                 lambda e: e.get("date", "") >= today.isoformat(), stamp)
    failed: list[str] = []

    # --- 臺北市親子館 -------------------------------------------------------
    tp_all = [taipei.build_venue(v, cfg["taipei"], locations) for v in cfg["taipei"]["venues"]]
    tp_venues = [v for v in tp_all if nearby(locations, v["lat"], v["lng"])]
    prev_by_id = {v["id"]: v for v in prev_venues.get("venues") or []}
    if "taipei" in selected:
        log("臺北市親子館…")
        try:
            items, calendars = taipei.scrape(fx, tp_venues, today, horizon, log)
            for v in tp_venues:
                v["calendars"] = calendars.get(v["id"]) or (prev_by_id.get(v["id"]) or {}).get("calendars", [])
            ev.succeeded("taipei", items)
        except Exception as exc:  # noqa: BLE001 - keep site alive
            log(f"  ! 臺北來源失敗：{exc}")
            failed.append("taipei")
            ev.failed("taipei", str(exc))
            for v in tp_venues:
                v["calendars"] = (prev_by_id.get(v["id"]) or {}).get("calendars", [])
    else:
        ev.skipped("taipei")
        for v in tp_venues:
            v["calendars"] = (prev_by_id.get(v["id"]) or {}).get("calendars", [])

    # --- 新北市親子館 -------------------------------------------------------
    nt_venues: list[dict] = []
    if "ntpc" in selected:
        log("新北市親子館…")
        try:
            directory = newtaipei.fetch_directory(fx)
            nt_venues = newtaipei.select_venues(directory, cfg["newTaipei"], locations)
            items = newtaipei.scrape(fx, nt_venues, cfg["newTaipei"], today, horizon, space_horizon, log)
            ev.succeeded("ntpc", items)
        except Exception as exc:  # noqa: BLE001
            log(f"  ! 新北來源失敗：{exc}")
            failed.append("ntpc")
            ev.failed("ntpc", str(exc))
            nt_venues = [v for v in prev_venues.get("venues") or [] if v.get("source") == "ntpc"]
    else:
        ev.skipped("ntpc")
        nt_venues = [v for v in prev_venues.get("venues") or [] if v.get("source") == "ntpc"]

    # --- 信誼 ---------------------------------------------------------------
    if "hsinyi" in selected:
        log("信誼小太陽親子館、台中信誼親子書房…")
        try:
            ev.succeeded("hsinyi", hsinyi.scrape(fx, cfg["hsinyi"], today, horizon, log))
        except Exception as exc:  # noqa: BLE001
            log(f"  ! 信誼來源失敗：{exc}")
            failed.append("hsinyi")
            ev.failed("hsinyi", str(exc))
    else:
        ev.skipped("hsinyi")

    # --- 臺中市親子館（只有場館名冊，沒有活動）------------------------------------
    tc_venues = [v for v in prev_venues.get("venues") or [] if v.get("source") == "tc"]
    if "tc" in selected and "taichung" in cfg:
        log("臺中市親子館（名冊）…")
        try:
            tc_venues = taichung.scrape(fx, cfg["taichung"], locations, log)
            ev.succeeded("tc", [])
        except Exception as exc:  # noqa: BLE001
            log(f"  ! 臺中來源失敗：{exc}")
            failed.append("tc")
            ev.failed("tc", str(exc))
            # 名冊上的館沿用上次的資料；設定檔補上的館（例如新增的臉書連結）照樣依目前的設定產生
            tc_venues = taichung.carry_over(tc_venues, cfg["taichung"], locations, log)
    else:
        ev.skipped("tc")
    ev.status["tc"]["count"] = len(tc_venues)  # 這個來源以場館數計

    # --- 臺北市育兒友善園（只有場館，沒有活動）------------------------------------
    fp_venues = [v for v in prev_venues.get("venues") or [] if v.get("source") == "friendly"]
    if "friendly" in selected and "friendly" in cfg:
        log("臺北市育兒友善園…")
        try:
            fp_venues = friendly.scrape(fx, cfg["friendly"], locations, log)
            ev.succeeded("friendly", [])
        except Exception as exc:  # noqa: BLE001
            log(f"  ! 育兒友善園來源失敗：{exc}")
            failed.append("friendly")
            ev.failed("friendly", str(exc))  # 沿用上次的場館資料
    else:
        ev.skipped("friendly")

    # --- 國家兒童未來館籌備處（願景館與活動公告）-----------------------------------
    nc_venues = [v for v in prev_venues.get("venues") or [] if v.get("source") == "ncfm"]
    if "ncfm" in selected and "ncfm" in cfg:
        log("國家兒童未來館籌備處…")
        try:
            nc_venues, items = ncfm.scrape(fx, cfg["ncfm"], today, horizon, now, log)
            ev.succeeded("ncfm", items)
        except Exception as exc:  # noqa: BLE001
            log(f"  ! 國家兒童未來館來源失敗：{exc}")
            failed.append("ncfm")
            ev.failed("ncfm", str(exc))  # 沿用上次的活動
            nc_venues = ncfm.carry_over(nc_venues, cfg["ncfm"])  # 場館依目前的設定檔重建
    else:
        ev.skipped("ncfm")

    # --- 新北市玩具銀行「玩聚窩」（入館須知與活動報報）---------------------------------
    tb_venues = [v for v in prev_venues.get("venues") or [] if v.get("source") == "toybank"]
    if "toybank" in selected and "toybank" in cfg:
        log("新北市玩具銀行玩聚窩…")
        try:
            tb_venues, items = toybank.scrape(fx, cfg["toybank"], today, horizon, now, log)
            ev.succeeded("toybank", items)
        except Exception as exc:  # noqa: BLE001
            log(f"  ! 玩具銀行來源失敗：{exc}")
            failed.append("toybank")
            ev.failed("toybank", str(exc))  # 沿用上次的活動
            tb_venues = toybank.carry_over(tb_venues, cfg["toybank"])  # 場館依目前的設定檔重建
    else:
        ev.skipped("toybank")

    # --- 文化部親子展演 -----------------------------------------------------
    # 資料不完整時重抓；仍失敗就不列出文化部的活動（不沿用舊資料），網站顯示「文化部資料暫時無法更新」
    if "culture" in selected:
        log("文化部親子展演…")
        prev_cu = ev.prev_status.get("culture") or {}
        try:
            cu_events, items = culture.scrape(fx, cfg["culture"], locations, today, horizon, log,
                                              base=culture.baseline(prev_cu, cfg["culture"], now))
            ev.succeeded("culture", cu_events)
            ev.status["culture"]["items"] = items  # 下次判斷資料是否完整的基準
        except Exception as exc:  # noqa: BLE001
            log(f"  ! 文化部來源失敗：{exc}")
            failed.append("culture")
            ev.withheld("culture", str(exc), culture.FAIL_NOTICE)
            if prev_cu.get("items"):
                ev.status["culture"]["items"] = prev_cu["items"]  # 基準維持上次成功時的檔數
    else:
        ev.skipped("culture")

    # --- 公共圖書館（新北市立、臺北市立）-------------------------------------------
    lcfg = cfg.get("libraries") or {}
    lib_venues: list[dict] = []
    for src, (key, scrape) in LIBRARY_SCRAPERS.items():
        previous = [v for v in prev_venues.get("venues") or [] if v.get("source") == src]
        if src not in selected or key not in lcfg:
            ev.skipped(src)
            lib_venues.extend(previous)
            continue
        log(f"{SOURCE_LABELS[src]}…")
        try:
            found, items = scrape(fx, lcfg[key], locations, today, horizon, now, log)
            ev.succeeded(src, items)
            lib_venues.extend(found)
        except Exception as exc:  # noqa: BLE001 - 單一圖書館來源失敗不影響其他來源
            log(f"  ! {SOURCE_LABELS[src]}失敗：{exc}")
            failed.append(src)
            ev.failed(src, str(exc))
            lib_venues.extend(previous)

    # --- 國定假日（政府行政機關辦公日曆表）：場館資訊的「今天／明天開放」與國定假日休館 ------------
    hcfg = cfg.get("holidays") or {}
    hol_end = today + timedelta(days=int(hcfg.get("days", 120)))
    holidays = [h for h in prev_venues.get("holidays") or []  # 讀取失敗時沿用上次的資料
                if today.isoformat() <= h.get("date", "") <= hol_end.isoformat()]
    if "holidays" in selected and hcfg:
        log("國定假日（辦公日曆表）…")
        try:
            holidays = opendays.fetch_holidays(fx, hcfg, today, hol_end, log)
            ev.succeeded("holidays", [])
        except Exception as exc:  # noqa: BLE001
            log(f"  ! 辦公日曆表失敗：{exc}")
            failed.append("holidays")
            ev.failed("holidays", str(exc))
    else:
        ev.skipped("holidays")
    ev.status["holidays"]["count"] = len(holidays)  # 這個來源以天數計

    # --- 展覽、美術館 -------------------------------------------------------------
    expo_horizon = today + timedelta(days=xcfg.get("horizonDays", 180))
    ex = Sources(load_json(out_dir / "exhibitions.json"), "exhibitions", expo_labels,
                 lambda e: (e.get("end") or "9999-12-31") >= today.isoformat(), stamp)
    for src, label in expo_labels.items():
        if src not in selected:
            ex.skipped(src)
            continue
        log(f"{label}（展覽）…")
        try:
            ex.succeeded(src, exhibitions.scrape(src, fx, xcfg, today, expo_horizon, log))
        except Exception as exc:  # noqa: BLE001 - 單一展館失敗不影響其他來源
            log(f"  ! {label}失敗：{exc}")
            failed.append(src)
            ex.failed(src, str(exc))
    expo_list = exhibitions.finalize(ex.records, today, expo_horizon)
    for src, st in ex.status.items():  # 去除重複、合併後實際收錄的檔數
        st["count"] = sum(1 for e in expo_list if e["source"] == src)

    # --- assemble -------------------------------------------------------------
    venues = []
    for v in tp_venues + nt_venues:
        v["near"] = nearby(locations, v["lat"], v["lng"])
        venues.append(v)
    for v in tc_venues:  # 臺中市區以地址的行政區判斷
        v["near"] = nearby(locations, v["lat"], v["lng"], address=v.get("address"))
        if v["near"]:
            venues.append(v)
    for v in fp_venues:  # 沿用上次的資料時，地點設定可能已經改了
        v["near"] = nearby(locations, v["lat"], v["lng"])
        if v["near"]:
            venues.append(v)
    ev.status["friendly"]["count"] = sum(1 for v in venues if v["source"] == "friendly")  # 以實際列出的園數計
    for v in nc_venues:  # 國家兒童未來館願景館：地點分頁由設定檔指定，最後開館日過了就不列出
        if (v.get("lastOpenDay") or "9999-12-31") >= today.isoformat():
            venues.append(v)
    venues.extend(tb_venues)  # 玩聚窩：地點分頁由設定檔指定
    used = {e.get("venueId") for e in ev.records}
    for v in lib_venues:  # 圖書館只列出有收錄活動的分館
        if v["id"] in used and v["id"] not in {x["id"] for x in venues}:
            v["near"] = nearby(locations, v["lat"], v["lng"])
            venues.append(v)
    venues.extend(paid_venue(p, locations) for p in cfg["paidVenues"])
    order = [loc["id"] for loc in locations]
    for v in venues:  # 只留下各館屬於哪些地點分頁（見 public_near）
        v.pop("distances", None)
        v["near"] = public_near(v.get("near"), order)
    venues.sort(key=lambda v: (VENUE_ORDER.get(v.get("type"), 0), v["id"]))
    for v in venues:  # 每週開放日、國定假日的開放方式與推算出的休館日
        opendays.annotate(v, holidays, today, hol_end)
    expo_venues = [opendays.annotate(v, holidays, today, hol_end) for v in exhibitions.venue_cards(xcfg)]
    # 嬰幼兒設施與 1 大 1 嬰票價（config/facilities.json，人工查核官方資料）；活動場館與展館的代號不重複，一起比對
    fac_cfg = facilities.load(Path(args.config).parent / "facilities.json")
    for msg in facilities.problems(fac_cfg):
        log(f"嬰幼兒設施設定檔：{msg}")
    absent = facilities.attach(venues + expo_venues, fac_cfg)
    if absent:  # 例如近期沒有親子活動、因此沒有列出的圖書館分館
        log(f"嬰幼兒設施：{len(absent)} 館目前不在場館清單中（{'、'.join(absent[:5])}{' 等' if len(absent) > 5 else ''}）")

    unique: dict[str, dict] = {}
    for e in ev.records:
        if "near" in e:  # 文化部展演沒有場館，自己帶著所屬的地點分頁
            e["near"] = public_near(e["near"], order)
        unique.setdefault(e["id"], e)
    names = {v["id"]: v["name"] for v in venues}
    ordered = sorted(unique.values(), key=lambda e: (
        e["date"], e.get("start") or "99:99", names.get(e.get("venueId"), e.get("venueName") or ""), e["title"]))
    spaces = [e for e in ordered if e.get("kind") == SPACE_KIND]
    slots = open_slots(spaces)
    for v in venues:
        v.pop("openSlots", None)  # 新北來源失敗時沿用的舊場館資料也重新計算
        if v["id"] in slots:
            v["openSlots"] = slots[v["id"]]

    events_doc = {
        "generatedAt": stamp,
        "today": today.isoformat(),
        "horizon": horizon.isoformat(),
        "sources": ev.status,  # 各來源的筆數包含入館時段
        "events": [e for e in ordered if e.get("kind") != SPACE_KIND],
    }
    spaces_doc = {
        "generatedAt": stamp,
        "today": today.isoformat(),
        "horizon": space_horizon.isoformat(),
        "events": spaces,
    }
    soon = (today + timedelta(days=60)).isoformat()
    venues_doc = {"generatedAt": stamp, "locations": public_locations(locations),
                  "holidays": [h for h in holidays if h["date"] <= soon], "venues": venues}
    expo_doc = {
        "generatedAt": stamp,
        "today": today.isoformat(),
        "horizon": expo_horizon.isoformat(),
        "sources": ex.status,
        "venues": expo_venues,
        "exhibitions": expo_list,
    }

    status = {**ev.status, **ex.status}
    summary = ", ".join(f"{k}={'ok' if s['ok'] else 'FAIL'}({s['count']})" for k, s in status.items())
    kids = sum(1 for e in expo_list if e.get("kid"))
    log(f"完成：{len(ordered)} 筆活動、{len(venues)} 個場館、{len(expo_list)} 檔展覽（親子相關 {kids} 檔）；"
        f"{summary}；HTTP 請求 {fx.count} 次")

    if not args.dry_run:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "events.json").write_text(dump_lines(events_doc, "events"), encoding="utf-8")
        (out_dir / "spaces.json").write_text(dump_lines(spaces_doc, "events"), encoding="utf-8")
        (out_dir / "venues.json").write_text(dump_lines(venues_doc, "venues"), encoding="utf-8")
        (out_dir / "exhibitions.json").write_text(dump_lines(expo_doc, "exhibitions"), encoding="utf-8")
        log(f"已寫入 {out_dir}/events.json、spaces.json、venues.json、exhibitions.json")

    attempted = [s for s in known if s in selected]
    if attempted and len(failed) == len(attempted):
        return 2
    if args.strict and failed:
        return 1
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="更新親子館活動資料")
    p.add_argument("--config", default=str(ROOT / "config" / "sites.json"))
    p.add_argument("--out", default=str(ROOT / "docs" / "data"))
    p.add_argument("--sources", default="",
                   help="逗號分隔的來源：taipei,friendly,ntpc,hsinyi,tc,ncfm,toybank,culture,lib-ntpc,lib-tpml,holidays 與展覽 "
                        "ex-culture,ex-tfam,ex-ntcam,ex-juming,ex-xinban,ex-huashan,ex-songshan,ex-cksmh,ex-ntsec,"
                        "ex-tmofa,ex-ntmofa,ex-tcam,ex-nmns,ex-tnam,ex-nmth；events、exhibitions 代表整組（預設全部）")
    p.add_argument("--delay", type=float, default=0.6, help="同一主機兩次請求的最小間隔秒數")
    p.add_argument("--dry-run", action="store_true", help="只抓取與統計，不寫檔")
    p.add_argument("--strict", action="store_true", help="任一來源失敗即以非零狀態結束")
    return run(p.parse_args(argv))
