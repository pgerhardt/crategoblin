"""Fetch Cover Art Archive front covers (500 px) for Discogs masters and releases
(docs/cover-model-plan.md). Read-only, one request per second across both hosts,
resumable, written under data/cover-model/caa/. Not run without pmg's own yes.

For each Discogs key ('m123' = master, '123' = release): ask MusicBrainz which release
group / release links to that Discogs page, then fetch its CAA front-500 image.
Outcomes are recorded in data/cover-model/caa/state.jsonl so a restart skips done keys.

    python eval/cover_model/fetch_caa.py KEYS.txt [--max 30000] [--min-free-gb 62]
        [--map data/cover-model/mb-masters.tsv]

With --map (built by mb_map.py from the MusicBrainz dump) MusicBrainz is not asked at all:
a key the map does not have is recorded as "no mb link".

KEYS.txt: one line per cover, "OUTKEY [LOOKUP]": the file is saved as OUTKEY.jpg and
MusicBrainz is asked about LOOKUP (default OUTKEY). A catalog cover kept under its
release id is looked up by its master ('m...'), which MusicBrainz links far more often.
A busy answer (429 / 503) or a network error is retried with a growing wait and never
recorded as done.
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
FINAL = ("ok", "no mb link", "no front cover", "http 4")  # outcomes not worth retrying
BUSY = (429, 502, 503, 504)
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


MAP: dict[str, str] | None = None  # "m123" -> release group mbid, from the dump


def mbid_for(c: httpx.Client, pace: Pace, key: str) -> tuple[str, str] | None:
    if MAP is not None:
        return ("release-group", MAP[key]) if key in MAP else None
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
    ap.add_argument("--gap", type=float, default=1.1, help="seconds between requests")
    ap.add_argument("--map", help="Discogs master -> release group TSV (mb_map.py)")
    a = ap.parse_args(argv)
    global MAP
    if a.map:
        MAP = dict(line.split("\t") for line in Path(a.map).read_text().splitlines() if line)
    out = Path(a.root) / "data/cover-model/caa"
    out.mkdir(parents=True, exist_ok=True)
    state = out / "state.jsonl"
    done = set()
    if state.exists():
        for line in state.read_text().splitlines():
            if line and json.loads(line).get("status", "").startswith(FINAL):
                done.add(json.loads(line)["key"])
    pairs = {}
    for line in Path(a.keys).read_text().splitlines():
        parts = line.split()
        if parts:
            pairs.setdefault(parts[0], parts[1] if len(parts) > 1 else parts[0])
    keys = [k for k in pairs if k not in done][: max(0, a.max - len(done))]
    pace = Pace(1 / a.gap)
    got = 0
    with httpx.Client(headers={"User-Agent": UA}, timeout=30, follow_redirects=True) as c, \
            state.open("a") as log:
        for i, key in enumerate(keys):
            if shutil.disk_usage(out).free / 1e9 < a.min_free_gb:
                print(f"stopping: under {a.min_free_gb} GB free", flush=True)
                return 2
            rec = {"key": key, "at": time.time()}
            for tries in range(6):
                try:
                    one(c, pace, out, key, pairs[key], rec)
                    break
                except httpx.HTTPStatusError as e:
                    rec["status"] = f"http {e.response.status_code}"
                    if e.response.status_code not in BUSY:
                        break
                except httpx.HTTPError as e:
                    rec["status"] = f"error {type(e).__name__}"
                time.sleep(min(300, 15 * 2 ** tries))
            got += rec.get("status") == "ok"
            log.write(json.dumps(rec) + "\n")
            log.flush()
            if (i + 1) % 100 == 0:
                print(f"{i + 1}/{len(keys)} tried, {got} covers", flush=True)
    print(f"done: {got} covers from {len(keys)} keys", flush=True)
    return 0


def one(c, pace, out: Path, key: str, lookup: str, rec: dict) -> None:
    """One cover: MusicBrainz link, then the CAA front image. Raises on HTTP errors."""
    hit = mbid_for(c, pace, lookup)
    if not hit:
        rec["status"] = "no mb link"
        return
    kind, mbid = hit
    rec["mbid"] = mbid
    pace.wait()
    r = c.get(f"{CAA}/{kind}/{mbid}/front-500")
    if r.status_code == 404:
        rec["status"] = "no front cover"
        return
    r.raise_for_status()
    (out / f"{key}.jpg").write_bytes(r.content)
    rec["status"], rec["bytes"] = "ok", len(r.content)


if __name__ == "__main__":
    sys.exit(main())
