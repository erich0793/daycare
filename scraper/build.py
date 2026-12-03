"""Orchestrates all sources and writes docs/data/{venues,events}.json.

Each source runs independently. If one fails, its previous (still upcoming)
records are kept and flagged as stale, so a temporary outage never empties
the site.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import timedelta
from pathlib import Path

from . import culture, hsinyi, newtaipei, taipei
from .common import Fetcher, all_distances, nearby, now_tw, today_tw

ROOT = Path(__file__).resolve().parent.parent
SOURCE_LABELS = {
    "taipei": "台北育兒網（臺北市親子館）",
    "ntpc": "新北育兒資訊網（新北市親子館）",
    "hsinyi": "信誼好好生活廣場（信誼小太陽親子館）",
    "culture": "文化部藝文活動開放資料（親子展演）",
}


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def dump_lines(obj: dict, list_key: str) -> str:
    """Pretty header, one record per line for the big list (diff friendly)."""
    head = {k: v for k, v in obj.items() if k != list_key}
    text = json.dumps(head, ensure_ascii=False, indent=2)
    rows = [{k: v for k, v in r.items() if v is not None and v is not False and v != []}
            for r in obj.get(list_key) or []]
    body = ",\n".join("    " + json.dumps(r, ensure_ascii=False, sort_keys=True) for r in rows)
    return text[:-2] + f',\n  "{list_key}": [\n{body}\n  ]\n}}\n'


def paid_venue(cfg_v: dict, locations: list[dict]) -> dict:
    dist = all_distances(locations, cfg_v["lat"], cfg_v["lng"])
    wanted = set(cfg_v.get("locations") or [])
    venue = {k: v for k, v in cfg_v.items() if k != "locations"}
    venue.update({
        "source": "static",
        "type": "paid",
        "calendars": [],
        "closures": [],
        "distances": dist,
        "near": [d for d in dist if d["loc"] in wanted],
    })
    return venue


def run(args) -> int:
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    out_dir = Path(args.out)
    locations = cfg["locations"]
    today = today_tw()
    horizon = today + timedelta(days=cfg["horizonDays"])
    space_horizon = today + timedelta(days=cfg["spaceHorizonDays"])
    stamp = now_tw().isoformat()
    selected = set(args.sources.split(",")) if args.sources else set(SOURCE_LABELS)

    prev_events = load_json(out_dir / "events.json")
    prev_venues = load_json(out_dir / "venues.json")
    prev_sources = prev_events.get("sources") or {}
    fx = Fetcher(min_interval=args.delay)

    events: list[dict] = []
    sources: dict[str, dict] = {}
    failed: list[str] = []

    def keep_previous(src: str, error: str | None):
        kept = [dict(e, stale=True) for e in prev_events.get("events") or []
                if e.get("source") == src and e.get("date", "") >= today.isoformat()]
        events.extend(kept)
        prev = prev_sources.get(src) or {}
        sources[src] = {"label": SOURCE_LABELS[src], "ok": False, "error": error,
                        "count": len(kept), "updatedAt": prev.get("updatedAt")}
        return kept

    def carry_over(src: str):
        """--sources 沒選到的來源：原樣沿用上次的資料與狀態，不當成失敗。"""
        kept = [e for e in prev_events.get("events") or []
                if e.get("source") == src and e.get("date", "") >= today.isoformat()]
        events.extend(kept)
        prev = prev_sources.get(src)
        sources[src] = (dict(prev, label=SOURCE_LABELS[src], count=len(kept)) if prev else
                        {"label": SOURCE_LABELS[src], "ok": False, "error": "skipped",
                         "count": 0, "updatedAt": None})

    def succeeded(src: str, items: list[dict]):
        events.extend(items)
        sources[src] = {"label": SOURCE_LABELS[src], "ok": True, "error": None,
                        "count": len(items), "updatedAt": stamp}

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
            succeeded("taipei", items)
        except Exception as exc:  # noqa: BLE001 - keep site alive
            log(f"  ! 臺北來源失敗：{exc}")
            failed.append("taipei")
            keep_previous("taipei", str(exc))
            for v in tp_venues:
                v["calendars"] = (prev_by_id.get(v["id"]) or {}).get("calendars", [])
    else:
        carry_over("taipei")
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
            succeeded("ntpc", items)
        except Exception as exc:  # noqa: BLE001
            log(f"  ! 新北來源失敗：{exc}")
            failed.append("ntpc")
            keep_previous("ntpc", str(exc))
            nt_venues = [v for v in prev_venues.get("venues") or [] if v.get("source") == "ntpc"]
    else:
        carry_over("ntpc")
        nt_venues = [v for v in prev_venues.get("venues") or [] if v.get("source") == "ntpc"]

    # --- 信誼 ---------------------------------------------------------------
    if "hsinyi" in selected:
        log("信誼小太陽親子館…")
        try:
            succeeded("hsinyi", hsinyi.scrape(fx, cfg["hsinyi"], today, horizon, log))
        except Exception as exc:  # noqa: BLE001
            log(f"  ! 信誼來源失敗：{exc}")
            failed.append("hsinyi")
            keep_previous("hsinyi", str(exc))
    else:
        carry_over("hsinyi")

    # --- 文化部親子展演 -----------------------------------------------------
    if "culture" in selected:
        log("文化部親子展演…")
        try:
            succeeded("culture", culture.scrape(fx, cfg["culture"], locations, today, horizon, log))
        except Exception as exc:  # noqa: BLE001
            log(f"  ! 文化部來源失敗：{exc}")
            failed.append("culture")
            keep_previous("culture", str(exc))
    else:
        carry_over("culture")

    # --- assemble -------------------------------------------------------------
    venues = []
    for v in tp_venues + nt_venues:
        v["distances"] = all_distances(locations, v["lat"], v["lng"])
        v["near"] = nearby(locations, v["lat"], v["lng"])
        venues.append(v)
    venues.extend(paid_venue(p, locations) for p in cfg["paidVenues"])

    unique: dict[str, dict] = {}
    for e in events:
        unique.setdefault(e["id"], e)
    names = {v["id"]: v["name"] for v in venues}
    ordered = sorted(unique.values(), key=lambda e: (
        e["date"], e.get("start") or "99:99", names.get(e.get("venueId"), e.get("venueName") or ""), e["title"]))

    events_doc = {
        "generatedAt": stamp,
        "today": today.isoformat(),
        "horizon": horizon.isoformat(),
        "sources": sources,
        "events": ordered,
    }
    venues_doc = {"generatedAt": stamp, "locations": locations, "venues": venues}

    summary = ", ".join(f"{k}={'ok' if s['ok'] else 'FAIL'}({s['count']})" for k, s in sources.items())
    log(f"完成：{len(ordered)} 筆活動、{len(venues)} 個場館；{summary}；HTTP 請求 {fx.count} 次")

    if not args.dry_run:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "events.json").write_text(dump_lines(events_doc, "events"), encoding="utf-8")
        (out_dir / "venues.json").write_text(dump_lines(venues_doc, "venues"), encoding="utf-8")
        log(f"已寫入 {out_dir}/events.json、venues.json")

    attempted = [s for s in SOURCE_LABELS if s in selected]
    if attempted and len(failed) == len(attempted):
        return 2
    if args.strict and failed:
        return 1
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="更新親子館活動資料")
    p.add_argument("--config", default=str(ROOT / "config" / "sites.json"))
    p.add_argument("--out", default=str(ROOT / "docs" / "data"))
    p.add_argument("--sources", default="", help="逗號分隔：taipei,ntpc,hsinyi,culture（預設全部）")
    p.add_argument("--delay", type=float, default=0.6, help="同一主機兩次請求的最小間隔秒數")
    p.add_argument("--dry-run", action="store_true", help="只抓取與統計，不寫檔")
    p.add_argument("--strict", action="store_true", help="任一來源失敗即以非零狀態結束")
    return run(p.parse_args(argv))
