"""嬰幼兒設施（config/facilities.json）：哺乳室、尿布台、寶寶區、推車、電梯、停車等。

資料由人工逐館查核官方來源（各館官網、台北育兒網、衛生局的哺集乳室名單）後寫在設定檔，
每次更新時依場館代號（對不上時改用館名）併入 venues.json 與 exhibitions.json 的場館：

  "fac": {"checked": "2026-12-22",
          "items": [{"k": "nursing", "c": "哺乳室（商場）", "t": "所在的商場 5 樓設有哺集乳室", "src": [0]}],
          "price": {"rules": [{"maxMonths": 12, "price": 225, "t": "未滿 1 歲：…"}], "more": "…", "src": [0]},
          "sources": [{"label": "…", "url": "https://…"}]}

items 與 price 的 src 是 sources 的索引。官方沒寫的項目不推測，網頁上標示「官方資料沒寫」。
price 是自費場館「1 位大人帶 1 位嬰幼兒」的官方票價，依孩子月齡分列（minMonths 含、maxMonths 不含）。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

# 種類與卡片上的預設標籤（順序即網頁上的顯示順序）
KINDS = {
    "nursing": "哺乳室",
    "diaper": "尿布台",
    "baby": "寶寶區",
    "stroller": "推車",
    "elevator": "電梯",
    "parking": "停車",
    "other": "其他",
}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def load(path: Path) -> dict:
    """讀取設定檔；檔案不存在時回傳空的設定（不影響其他資料）。"""
    if not path.exists():
        return {"sources": {}, "venues": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def problems(cfg: dict) -> list[str]:
    """檢查設定檔的格式，回傳問題清單（測試與更新時使用）。"""
    out = []
    sources = cfg.get("sources") or {}
    for key, s in sources.items():
        if not str(s.get("label") or "").strip():
            out.append(f"來源 {key} 沒有名稱")
        if not str(s.get("url") or "").startswith("https://"):
            out.append(f"來源 {key} 的網址不是 https")
    for vid, entry in (cfg.get("venues") or {}).items():
        if not str(entry.get("name") or "").strip():
            out.append(f"{vid} 沒有館名")
        if not DATE_RE.match(str(entry.get("checked") or "")):
            out.append(f"{vid} 的查核日期格式不對")
        items = entry.get("items") or []
        if not items:
            out.append(f"{vid} 沒有任何設施")
        for it in items:
            if it.get("k") not in KINDS:
                out.append(f"{vid} 有不明的種類：{it.get('k')}")
            if not str(it.get("t") or "").strip():
                out.append(f"{vid} 的 {it.get('k')} 沒有說明")
            src = it.get("src")
            keys = src if isinstance(src, list) else [src]
            if not keys or any(k not in sources for k in keys):
                out.append(f"{vid} 的 {it.get('k')} 來源不明：{src}")
        price = entry.get("price")
        if price is not None:
            if price.get("src") not in sources:
                out.append(f"{vid} 的票價來源不明：{price.get('src')}")
            rules = price.get("rules") or []
            if not rules:
                out.append(f"{vid} 的票價沒有任何規則")
            for r in rules:
                lo, hi = r.get("minMonths", 0), r.get("maxMonths")
                if not isinstance(r.get("price"), int) or r["price"] <= 0:
                    out.append(f"{vid} 的票價不是正整數：{r.get('price')}")
                if not str(r.get("t") or "").strip():
                    out.append(f"{vid} 的票價規則沒有說明")
                if not isinstance(lo, int) or (hi is not None and (not isinstance(hi, int) or hi <= lo)):
                    out.append(f"{vid} 的票價月齡範圍不對：{lo}–{hi}")
    return out


def _card(entry: dict, sources: dict) -> dict:
    """設定檔的一館 → 網頁用的 fac 欄位（來源改成索引，依種類排序）。"""
    used: list[str] = []

    def index(src) -> list[int]:
        idx = []
        for k in src if isinstance(src, list) else [src]:
            if k not in sources:
                continue
            if k not in used:
                used.append(k)
            idx.append(used.index(k))
        return idx

    items = []
    order = list(KINDS)
    for it in sorted(entry.get("items") or [], key=lambda x: order.index(x["k"]) if x.get("k") in KINDS else len(order)):
        if it.get("k") not in KINDS or not str(it.get("t") or "").strip():
            continue
        rec = {"k": it["k"], "t": str(it["t"]).strip(), "src": index(it.get("src"))}
        if it.get("c"):
            rec["c"] = str(it["c"]).strip()
        items.append(rec)
    card = {"checked": entry.get("checked"), "items": items}
    price = entry.get("price") or {}
    rules = []
    for r in price.get("rules") or []:
        if not isinstance(r.get("price"), int) or not str(r.get("t") or "").strip():
            continue
        rule = {"price": r["price"], "t": str(r["t"]).strip()}
        for k in ("minMonths", "maxMonths"):
            if isinstance(r.get(k), int):
                rule[k] = r[k]
        rules.append(rule)
    if rules:
        card["price"] = {"rules": rules, "src": index(price.get("src"))}
        if price.get("more"):
            card["price"]["more"] = str(price["more"]).strip()
    card["sources"] = [{"label": sources[k]["label"], "url": sources[k]["url"]} for k in used]
    return card


def attach(venues: list[dict], cfg: dict) -> list[str]:
    """把設施併入場館（就地修改）；回傳設定檔中找不到場館的項目（館名），給更新紀錄提示。"""
    sources = cfg.get("sources") or {}
    entries = cfg.get("venues") or {}
    by_id = {v.get("id"): v for v in venues}
    by_name = {v.get("name"): v for v in venues}
    for v in venues:
        v.pop("fac", None)
    missing = []
    for vid, entry in entries.items():
        v = by_id.get(vid) or by_name.get(entry.get("name"))
        if not v:
            missing.append(entry.get("name") or vid)
            continue
        card = _card(entry, sources)
        if card["items"] or card.get("price"):
            v["fac"] = card
    return missing
