"""Merge crops that turn out to show the same record.

The segmenter splits one record into several crops when the hand or a wobble disturbs the
picture. Once crops are named, neighbours with the same name are one sighting: keep the
first and fold the others into it.
"""

from __future__ import annotations

from rapidfuzz import fuzz

from crategoblin.identify import catalog


def identity(entry: dict) -> str | None:
    """What a named entry names: its master or release ID, else its normalized text."""
    if entry.get("master_id"):
        return f"m{entry['master_id']}"
    if entry.get("release_id"):
        return f"r{entry['release_id']}"
    if entry.get("artist") or entry.get("title"):
        return "t" + catalog.normalize(f"{entry.get('artist') or ''} {entry.get('title') or ''}")
    return None


def label_number(entry: dict, min_chars: int = 4) -> str | None:
    """The catalog number read off a single's label, letters and digits only (45s mode)."""
    n = catalog._plain_catno(str((entry.get("vlm_read") or {}).get("catalog_number") or ""))
    return f"c{n}" if len(n) >= min_chars else None


def sure_glimpse(entry: dict, min_score: float, min_artist: float) -> bool:
    """Whether a glimpse's name is certain enough to add a record nobody else saw.
    Read by OCR: a high catalog score. Read by the local model: the artist it read is the
    artist named. A title alone is not enough ("Living Stereo" is a banner on every RCA
    sleeve; "The King Is Coming" by Bill Michael is not the compilation of that name)."""
    if identity(entry) is None:
        return False
    if entry.get("method") == "ocr":
        return float(entry.get("score") or 0) >= min_score
    if entry.get("method") != "vlm":
        return False
    read = catalog.normalize(str((entry.get("vlm_read") or {}).get("artist") or ""))
    return bool(read) and fuzz.token_set_ratio(
        read, catalog.normalize(str(entry.get("artist") or ""))) >= min_artist


def add_glimpses(entries: list[dict], glimpses: list[dict], max_gap: float = 3.0,
                 min_score: float = 85.0, min_artist: float = 85.0) -> list[dict]:
    """The records of a crate plus those only ever seen for a moment ([video]
    glimpse_seconds). `entries` are the settled sightings, already merged. A glimpse counts
    when its name is certain and no settled view (or earlier glimpse) within `max_gap`
    seconds names the same record. The record before it often falls back over it and is seen
    again: that one is then timed by its views before the glimpse, so the crate's order holds.
    """
    out = list(entries)
    for g in sorted(glimpses, key=lambda e: float(e["t"])):
        key = identity(g)
        if key is None:
            continue
        same = next((o for o in out if identity(o) == key and any(
            abs(float(t) - float(g["t"])) <= max_gap for t in
            (o["t"], o.get("t_first", o["t"]), *o.get("merged_t", [])))), None)
        if same is not None:  # listed already; the glimpse may still be its best picture
            if g.get("crop"):
                same.setdefault("glimpse_crops", []).append(g["crop"])
            continue
        if not sure_glimpse(g, min_score, min_artist):
            continue
        for o in out:
            first = float(o.get("t_first", o["t"]))
            if first < float(g["t"]) < float(o["t"]):
                before = [t for t in sorted([first, *map(float, o.get("merged_t", []))])
                          if t < float(g["t"])]
                o["t"] = before[-1]
        out.append(g)
    return sorted(out, key=lambda e: float(e["t"]))


def merge_adjacent(entries: list[dict], max_gap: float = 3.0, absorb_unnamed: bool = True,
                   by_catno: bool = False) -> list[dict]:
    """Drop entries that repeat the record named just before them.

    Two named entries in a row (time order) with the same identity, the second at most
    `max_gap` seconds after the crop before it, are one sighting. With `absorb_unnamed`, unnamed entries between two
    such entries go too: a crop between two views of the same cover is that cover.
    The kept entry lists the dropped times in "merged_t" and is re-timed to the middle
    crop of the group (the upper middle for an even count), its first time in "t_first".
    """
    if by_catno:
        # 45s: neighbours with the same catalog number read off the label are one single,
        # however they were named (or left unnamed); the named view is kept
        entries = _fold_label_numbers(sorted(entries, key=lambda e: e["t"]), max_gap)
    order = sorted(entries, key=lambda e: e["t"])
    out: list[dict] = []
    pending: list[dict] = []  # unnamed entries since the last named one
    for e in order:
        key = identity(e)
        if key is None:
            pending.append(e)
            continue
        last = next((o for o in reversed(out) if identity(o) is not None), None)
        prev = [last["t"], *last.get("merged_t", []), *(p["t"] for p in pending)] if last else []
        close = bool(prev) and e["t"] - max(prev) <= max_gap
        if last is not None and identity(last) == key and close and (
                absorb_unnamed or not pending):
            last.setdefault("merged_t", []).extend([p["t"] for p in pending] + [e["t"]])
            pending = []
            continue
        out.extend(pending)
        pending = []
        out.append(e)
    out.extend(pending)
    for o in out:  # a merged sighting is timed at its middle crop, not its first
        if o.get("merged_t"):
            times = sorted([o["t"], *o["merged_t"]])
            o["t_first"] = o["t"]
            o["t"] = times[(len(times) - 1) // 2 + (len(times) % 2 == 0)]
    return out


def _fold_label_numbers(order: list[dict], max_gap: float) -> list[dict]:
    out: list[dict] = []
    for e in order:
        key = label_number(e)
        last = out[-1] if out else None
        if (key and last is not None and label_number(last) == key
                and e["t"] - max([last["t"], *last.get("merged_t", [])]) <= max_gap):
            if identity(last) is None and identity(e) is not None:  # keep the named view
                e.setdefault("merged_t", []).extend([last["t"], *last.pop("merged_t", [])])
                out[-1] = e
            else:
                last.setdefault("merged_t", []).append(e["t"])
            continue
        out.append(e)
    return out
