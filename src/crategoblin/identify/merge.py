"""Merge crops that turn out to show the same record.

The segmenter splits one record into several crops when the hand or a wobble disturbs the
picture. Once crops are named, neighbours with the same name are one sighting: keep the
first and fold the others into it.
"""

from __future__ import annotations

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


def merge_adjacent(entries: list[dict], max_gap: float = 3.0, absorb_unnamed: bool = True
                   ) -> list[dict]:
    """Drop entries that repeat the record named just before them.

    Two named entries in a row (time order) with the same identity, the second at most
    `max_gap` seconds after the crop before it, are one sighting. With `absorb_unnamed`, unnamed entries between two
    such entries go too: a crop between two views of the same cover is that cover.
    The kept entry lists the dropped times in "merged_t" and is re-timed to the middle
    crop of the group (the upper middle for an even count), its first time in "t_first".
    """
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
