"""End-to-end run of the orchestrator with every HTTP call served from fixtures."""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

from scraper import build
from scraper.common import TW
from tests.fakes import FakeFetcher

ROOT = Path(__file__).resolve().parent.parent
FROZEN_DAY = date(2026, 12, 3)
FROZEN_NOW = datetime(2026, 12, 3, 12, 40, tzinfo=TW)


def run_build(out_dir: Path, *extra: str, fail: tuple[str, ...] = ()) -> int:
    def make_fetcher(*args, **kwargs):
        return FakeFetcher(fail=fail)

    with mock.patch.object(build, "Fetcher", make_fetcher), \
            mock.patch.object(build, "today_tw", return_value=FROZEN_DAY), \
            mock.patch.object(build, "now_tw", return_value=FROZEN_NOW), \
            mock.patch.object(build, "log", lambda _m: None):
        return build.main(["--config", str(ROOT / "config" / "sites.json"),
                           "--out", str(out_dir), "--delay", "0", *extra])


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def load(self, name: str) -> dict:
        return json.loads((self.out / name).read_text(encoding="utf-8"))

    def test_full_run(self):
        self.assertEqual(run_build(self.out), 0)
        events = self.load("events.json")
        venues = self.load("venues.json")
        self.assertEqual(events["today"], "2026-12-03")
        self.assertTrue(all(s["ok"] for s in events["sources"].values()))
        self.assertEqual({e["source"] for e in events["events"]}, {"taipei", "ntpc", "hsinyi", "culture"})
        keys = [(e["date"], e.get("start") or "99:99") for e in events["events"]]
        self.assertEqual(keys, sorted(keys), "events are sorted by date and time")
        ids = [e["id"] for e in events["events"]]
        self.assertEqual(len(ids), len(set(ids)))

        by_id = {v["id"]: v for v in venues["venues"]}
        self.assertIn("tp-1022", by_id)
        self.assertIn("nt-Z0035", by_id)
        self.assertNotIn("tp-1008", by_id, "北投 is not near any location")
        self.assertEqual(by_id["tp-1020"]["calendars"][0]["month"], "2026-12")
        self.assertEqual(by_id["paid-hsinyi-sun"]["type"], "paid")
        self.assertEqual([n["loc"] for n in by_id["paid-papark-tucheng"]["near"]], ["tucheng", "banqiao"])
        self.assertTrue(all(v.get("near") for v in venues["venues"]), "every venue is near some location")

    def test_compact_records(self):
        run_build(self.out)
        text = (self.out / "events.json").read_text(encoding="utf-8")
        records = self.load("events.json")["events"]
        self.assertTrue(records)
        for r in records:
            self.assertFalse([k for k, v in r.items() if v is None or v is False or v == []],
                             "None/False/[] fields are omitted")
        lines = [ln for ln in text.splitlines() if ln.startswith('    {"')]
        self.assertEqual(len(lines), len(records), "one record per line")

    def test_failed_source_keeps_previous_records(self):
        self.assertEqual(run_build(self.out), 0)
        before = [e for e in self.load("events.json")["events"] if e["source"] == "ntpc"]
        self.assertTrue(before)

        code = run_build(self.out, fail=("lovebaby.sw.ntpc.gov.tw",))
        self.assertEqual(code, 0, "a single failing source is not fatal")
        doc = self.load("events.json")
        after = [e for e in doc["events"] if e["source"] == "ntpc"]
        self.assertEqual(len(after), len(before))
        self.assertTrue(all(e.get("stale") for e in after))
        self.assertFalse(doc["sources"]["ntpc"]["ok"])
        self.assertEqual(doc["sources"]["ntpc"]["updatedAt"], FROZEN_NOW.isoformat())
        venues = self.load("venues.json")["venues"]
        self.assertIn("nt-Z0035", {v["id"] for v in venues}, "venues of the failed source are kept")

    def test_partial_run_leaves_other_sources_untouched(self):
        self.assertEqual(run_build(self.out), 0)
        first = self.load("events.json")
        self.assertEqual(run_build(self.out, "--sources", "ntpc"), 0)
        doc = self.load("events.json")
        for src in ("taipei", "hsinyi", "culture"):
            self.assertEqual(doc["sources"][src], first["sources"][src], f"{src} status is carried over")
            before = [e for e in first["events"] if e["source"] == src]
            after = [e for e in doc["events"] if e["source"] == src]
            self.assertTrue(before)
            self.assertEqual(after, before, f"{src} records are carried over unchanged, not marked stale")
        self.assertTrue(doc["sources"]["ntpc"]["ok"])
        by_id = {v["id"]: v for v in self.load("venues.json")["venues"]}
        self.assertEqual(by_id["tp-1020"]["calendars"][0]["month"], "2026-12",
                         "Taipei calendars survive a partial run")

    def test_strict_and_total_failure_exit_codes(self):
        self.assertEqual(run_build(self.out, "--strict", fail=("store.kimy.com.tw",)), 1)
        everything = ("welfare.gov.taipei", "lovebaby.sw.ntpc.gov.tw", "store.kimy.com.tw", "cloud.culture.tw")
        self.assertEqual(run_build(self.out, fail=everything), 2)

    def test_dry_run_writes_nothing(self):
        self.assertEqual(run_build(self.out, "--dry-run"), 0)
        self.assertFalse((self.out / "events.json").exists())


if __name__ == "__main__":
    unittest.main()
