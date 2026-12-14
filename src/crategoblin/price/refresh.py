"""Nightly price refresh: keep the Discogs cache warm for albums already seen, so a crate
of familiar records prices from the cache the next day. Read-only GETs, a request budget
per night ([refresh] budget), most recent crates first, and nothing while the app is busy
(an upload, a job or a live crate). Run under `cg guard --resource net` by a timer.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

BUSY = ("queued", "running", "uploading", "live")


def busy(db: Path) -> bool:
    """An upload, a job or a live crate in progress (or a re-run waiting)."""
    if not db.exists():
        return False
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        n = c.execute("select count(*) from jobs where deleted_at is null and (status in "
                      f"({','.join('?' * len(BUSY))}) or rerun != '')", BUSY).fetchone()[0]
    finally:
        c.close()
    return n > 0


def paths(jobs_dir: Path, days: float, now: float | None = None) -> list[str]:
    """The Discogs answers the pages price from, for crates finished in the last `days`:
    each master, and the releases its price comes from; newest crate first, no repeats."""
    now = now or time.time()
    runs = sorted((f for f in jobs_dir.glob("*/run/ranked.json")
                   if now - f.stat().st_mtime < days * 86400),
                  key=lambda f: -f.stat().st_mtime)
    out: dict[str, None] = {}
    for f in runs:
        try:
            recs = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        for r in recs:
            if r.get("check"):
                continue  # unsure names: not worth a request each night
            if r.get("kind") == "master" and r.get("id"):
                out.setdefault(f"/masters/{r['id']}")
            elif r.get("kind") == "release" and r.get("id"):
                out.setdefault(f"/releases/{r['id']}")
            for i in [*(r.get("common_ids") or []), *(r.get("pressing_ids") or [])]:
                out.setdefault(f"/releases/{i}")
    return list(out)


def run(client, jobs_dir: Path, db: Path, cfg: dict, log=print) -> dict:
    """Refresh what would go stale before tomorrow, within the budget. Stops at once if the
    app gets busy."""
    budget = int(cfg.get("budget", 600))
    ahead = float(cfg.get("ahead_days", 1.0))  # refresh answers this close to going stale
    got = {"checked": 0, "refreshed": 0, "skipped_busy": False, "errors": 0}
    if busy(db):
        got["skipped_busy"] = True
        return got
    t0 = time.time()
    for p in paths(jobs_dir, float(cfg.get("days", 60))):
        if client.requests >= budget:
            break
        got["checked"] += 1
        stats = p.replace("/releases/", "/marketplace/stats/") if p.startswith("/releases/") else p
        keep = max(client.cache_days(stats) - ahead, 0.0)
        before = client.requests
        try:
            client.get(p, max_age_days=keep)
        except Exception:  # noqa: BLE001 - one answer missing is no reason to stop
            got["errors"] += 1
        if client.requests > before:
            got["refreshed"] += 1
            if got["refreshed"] % 50 == 0 and busy(db):
                got["skipped_busy"] = True
                break
    got["requests"], got["minutes"] = client.requests, round((time.time() - t0) / 60, 1)
    return got
