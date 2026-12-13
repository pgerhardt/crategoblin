"""Fetch Cover Art Archive front covers (500 px) for Discogs masters and releases
(docs/cover-model-plan.md). Read-only, one request per second across both hosts,
resumable, written under data/cover-model/caa/. Not run without pmg's own yes.

For each Discogs key ('m123' = master, '123' = release): ask MusicBrainz which release
group / release links to that Discogs page, then fetch its CAA front-500 image.
Outcomes are recorded in data/cover-model/caa/state.jsonl so a restart skips done keys.

    python eval/cover_model/fetch_caa.py KEYS.txt [--max 30000] [--min-free-gb 62]
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

import httpx

UA = "cover-fetch/0.1 (personal research; read-only, 1 req/s)"  # no names or contacts
MB = "https://musicbrainz.org/ws/2/url"
CAA = "https://coverartarchive.org"


class Pace:
    def __init__(self, per_s: float = 1.0):
        self.gap, self.last = 1.0 / per_s, 0.0

    def wait(self) -> None:
        d = self.last + self.gap - time.monotonic()
        if d > 0:
            time.sleep(d)
        self.last = time.monotonic()


def discogs_url(key: str) -> tuple[str, str]:
    """('release-group' | 'release', discogs URL) for a key."""
    if key.startswith("m"):
        return "release-group", f"https://www.discogs.com/master/{key[1:]}"
    return "release", f"https://www.discogs.com/release/{key}"


def mbid_for(c: httpx.Client, pace: Pace, key: str) -> tuple[str, str] | None:
    kind, url = discogs_url(key)
    pace.wait()
    r = c.get(MB, params={"resource": url, "inc": f"{kind}-rels", "fmt": "json"})
    if r.status_code == 404:
        return None
    r.raise_for_status()
    for rel in r.json().get("relations") or []:
        ent = rel.get(kind.replace("-", "_")) or rel.get(kind)
        if ent and ent.get("id"):
            return kind, ent["id"]
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("keys", help="file with one Discogs key per line (m123 or 123)")
    ap.add_argument("--root", default=".", help="checkout whose data/ to write")
    ap.add_argument("--max", type=int, default=30000)
    ap.add_argument("--min-free-gb", type=float, default=62)
    a = ap.parse_args(argv)
    out = Path(a.root) / "data/cover-model/caa"
    out.mkdir(parents=True, exist_ok=True)
    state = out / "state.jsonl"
    done = set()
    if state.exists():
        done = {json.loads(line)["key"] for line in state.read_text().splitlines() if line}
    keys = [k.strip() for k in Path(a.keys).read_text().split() if k.strip()]
    keys = [k for k in dict.fromkeys(keys) if k not in done][: max(0, a.max - len(done))]
    pace = Pace(1.0)
    got = 0
    with httpx.Client(headers={"User-Agent": UA}, timeout=30, follow_redirects=True) as c, \
            state.open("a") as log:
        for i, key in enumerate(keys):
            if shutil.disk_usage(out).free / 1e9 < a.min_free_gb:
                print(f"stopping: under {a.min_free_gb} GB free", flush=True)
                return 2
            rec = {"key": key, "at": time.time()}
            try:
                hit = mbid_for(c, pace, key)
                if not hit:
                    rec["status"] = "no mb link"
                else:
                    kind, mbid = hit
                    rec["mbid"] = mbid
                    pace.wait()
                    r = c.get(f"{CAA}/{kind}/{mbid}/front-500")
                    if r.status_code == 404:
                        rec["status"] = "no front cover"
                    else:
                        r.raise_for_status()
                        (out / f"{key}.jpg").write_bytes(r.content)
                        rec["status"], rec["bytes"] = "ok", len(r.content)
                        got += 1
            except httpx.HTTPStatusError as e:
                rec["status"] = f"http {e.response.status_code}"
                if e.response.status_code in (429, 503):
                    time.sleep(30)
            except httpx.HTTPError as e:
                rec["status"] = f"error {type(e).__name__}"
                time.sleep(5)
            log.write(json.dumps(rec) + "\n")
            log.flush()
            if (i + 1) % 100 == 0:
                print(f"{i + 1}/{len(keys)} tried, {got} covers", flush=True)
    print(f"done: {got} covers from {len(keys)} keys", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
