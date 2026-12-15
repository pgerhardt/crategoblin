"""Records that went by without ever holding still.

Cutting takes a picture only where the view stands still for a moment. A cover that is moved all
the time it is in view gets none, and the record is missing from the crate's list. So cutting also
saves the sharpest frames of the stretches between the cuts (segment.moving, moving.json), and
here the local model says which of them show a record that is not listed yet. Nearly all show the
record before or after, so a frame counts only when all of this holds:

- a printed cover stands at the front, and the model reads a title on it;
- the model sees another record on it than on the pictures of the records listed around it;
- less than half the words read are in the names and readings of those records.

What is left becomes an entry of its own with e["moving"]. It keeps a name only when that is as
certain as a glimpse's must be (merge.sure_glimpse); otherwise it is listed as seen, not named.
No entry that was there is changed, and the paid model is not asked.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from rapidfuzz import fuzz

from crategoblin.identify import merge, unnamed, vlm

FILE = "moving.json"


def away(e: dict, t: float) -> float:
    """Seconds between a moment and the nearest one an entry was in view."""
    at = [float(x) for x in (e["t"], e.get("t_first", e["t"]), *e.get("merged_t", []))]
    a, b = float(e.get("t_start", e["t"])), float(e.get("t_end", e["t"]))
    return min([abs(x - t) for x in at] + [max(a - t, t - b, 0.0)])


def _said(*texts: object) -> set[str]:
    return {w for w in vlm._fold(" ".join(str(x or "") for x in texts)).split() if len(w) > 2}


def _listed(e: dict) -> set[str]:
    reads = [e.get(k) or {} for k in ("vlm_read", "claude_read")]
    return _said(e.get("artist"), e.get("title"),
                 *(r.get(k) for r in reads for k in ("artist", "title")))


def shared(read: set[str], other: set[str]) -> float:
    """The share of the words read that are in `other` too."""
    return sum(any(fuzz.ratio(w, o) >= 80 for o in other) for w in read) / max(1, len(read))


def read_ahead(run: Path, cfg: dict, transport: vlm.Transport | None = None) -> int:
    """Read the frames into the answer cache while the paid step waits for the network; add()
    then finds most of its answers there."""
    try:
        frames = json.loads((run / FILE).read_text()) if (run / FILE).exists() else []
        client = vlm.Client(cfg, run / "vlm_cache", transport)
        with ThreadPoolExecutor(cfg.get("workers", 8)) as ex:
            list(ex.map(lambda f: client.ask(run / f["crop"], vlm.extract_prompt(cfg)), frames))
        client.save()
        return client.calls
    except Exception as e:  # noqa: BLE001 - only a head start: add() asks again
        print(f"moving: early reads stopped ({e})", flush=True)
        return 0


def add(run: Path, con: sqlite3.Connection, entries: list[dict], cfg: dict,
        min_score: float = 85.0, min_artist: float = 85.0,
        transport: vlm.Transport | None = None) -> list[dict]:
    """The entries plus the records only seen moving. `cfg` is [vlm] with [moving] over it."""
    path = run / FILE
    frames = json.loads(path.read_text()) if path.exists() else []
    frames = [f for f in frames if (run / f["crop"]).exists()]
    if not frames:
        return entries
    # whole pictures, at the size the questions were measured at (as in unnamed.py)
    client = vlm.Client({**cfg, "fill_hole": False,
                         "image_long_side": cfg.get("look_long_side", 1280)},
                        run / "vlm_cache", transport)
    reader = vlm.Client(cfg, run / "vlm_cache", transport)
    gap, reach, most = (cfg.get("max_gap_seconds", 3.0), cfg.get("reach", 4),
                        cfg.get("max_shared", 0.5))
    tmp = run / "moving_pairs"
    tmp.mkdir(exist_ok=True)

    def near(t: float) -> list[dict]:
        return sorted((e for e in entries if away(e, t) <= gap), key=lambda e: away(e, t))

    def fresh(f: dict) -> dict | None:
        crop, t = run / f["crop"], float(f["t"])
        around = near(t)
        try:  # the title first: for most frames that one question settles it
            read = vlm.read_crop(reader, crop, cfg)
        except Exception:  # noqa: BLE001 - the model is away or answered no JSON
            return None
        words = _said(read.get("artist"), read.get("title"))
        if not _said(read.get("title")) or any(
                shared(words, _listed(e)) >= most for e in around):
            return None
        if unnamed._ask(client, crop, unnamed.WHAT, "front") != "cover" \
                or unnamed._ask(client, crop, unnamed.EMPTY, "front") != "record":
            return None
        for k, e in enumerate([e for e in around
                               if e.get("crop") and (run / e["crop"]).exists()][:reach]):
            both = tmp / f"{crop.stem}-{k}.jpg"
            a, b = (run / e["crop"], crop) if float(e["t"]) < t else (crop, run / e["crop"])
            unnamed._beside(a, b, both)
            same = unnamed._ask(client, both, unnamed.SAME, "same")
            if same is False or (not unnamed.is_named(e) and unnamed._ask(
                    client, run / e["crop"], unnamed.EMPTY, "front") == "empty"):
                continue  # another record, or only the empty crate
            return None  # in doubt it is the record already listed
        return {**f, "moving": True, "vlm_read": read}

    try:
        with ThreadPoolExecutor(cfg.get("workers", 8)) as ex:
            found = [e for e in ex.map(fresh, frames) if e]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        client.save()
        reader.save()
    new: list[dict] = []  # frames of one record: the sharpest stands for them
    for e in sorted(found, key=lambda e: -float(e.get("sharpness") or 0)):
        if not any(abs(float(o["t"]) - float(e["t"])) <= gap
                   and max(shared(_listed(e), _listed(o)), shared(_listed(o), _listed(e))) >= most
                   for o in new):
            new.append(e)
    if not new:
        return entries
    vlm.identify_run(run, con, cfg, new, transport)
    out = list(entries)
    for e in new:
        if not merge.sure_glimpse(e, min_score, min_artist):
            for k in (*merge.NAMES, "kind"):
                e.pop(k, None)
        key = merge.identity(e)
        if key is not None and any(merge.identity(o) == key for o in near(float(e["t"]))):
            continue
        if key is None:
            e["unnamed"] = "show"
        out.append(e)
    return sorted(out, key=lambda e: float(e["t"]))
