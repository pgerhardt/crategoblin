"""A record or divider that stands behind the one being looked at, read in its place.

A cover at the back of the bin, or a divider, stays in view while one record after another is
looked at in front of it. Its print is large and upright, so both readers took it for the record
(Basement Books crate 8: "Ruben & The Jets" read on eleven different records). What stays gives it
away: the same words in picture after picture, seconds apart. `cg identify` then looks again at
the picture with everything down to those words cut off, for a view

- that got no name, or
- that got the name of what stands behind.

Only what later pictures still show counts: a record, once looked at, is flipped away.

A name is taken only when a title was read below the cut; the act alone is kept as `front_read`
(identify/covercheck.py goes by it). Local readers only. Measured in docs/behind-2026-12-16.md;
[behind] in config.toml.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from rapidfuzz import fuzz

from crategoblin.identify import ocr, vlm

PREFIX = "front_"  # the cut picture, beside the crops


def _at(e: dict) -> float:
    return float(e.get("t") or 0)


class Standing:
    """The words that stay in view across a crate's pictures."""

    def __init__(self, entries: list[dict], lines: dict[str, list[dict]], cfg: dict):
        self.cfg, self.least = cfg, int(cfg.get("letters", 6))
        self.seen: dict[str, set[float]] = {}
        self.below: dict[tuple[str, float], set[str]] = {}  # the words under a line, by picture
        for e in entries:
            ls = lines.get(e.get("crop") or "", [])
            for x in ls:
                if len(k := vlm._fold(x["text"])) >= self.least:
                    self.seen.setdefault(k, set()).add(_at(e))
                    self.below[k, _at(e)] = {
                        w for y in ls if y["box"][1] >= x["box"][3]
                        for w in vlm._fold(y["text"]).split() if len(w) > 3}
        self._stays: dict[str, bool] = {}

    def same(self, text: str) -> list[str]:
        """These words, or nearly these, as they were read."""
        k, alike = vlm._fold(text), float(self.cfg.get("alike", 85))
        if len(k) < self.least:
            return []
        return [o for o in self.seen if o == k or (
            abs(len(o) - len(k)) <= 3 and fuzz.ratio(o, k) >= alike)]

    def times(self, text: str) -> set[float]:
        return {t for o in self.same(text) for t in self.seen[o]}

    def stays(self, text: str) -> bool:
        """In picture after picture, while what is below it changes: a record filmed for long
        keeps its own words in view too, but all of them."""
        k = vlm._fold(text)
        if k not in self._stays:
            ts = self.times(text)
            self._stays[k] = (len(ts) >= int(self.cfg.get("pictures", 4))
                              and max(ts) - min(ts) >= float(self.cfg.get("seconds", 12))
                              and self._fronts(text) >= int(self.cfg.get("records", 3)))
        return self._stays[k]

    def _fronts(self, text: str) -> int:
        """How many different things were read below these words."""
        out: list[set[str]] = []
        for o in self.same(text):
            for t in self.seen[o]:
                ws = self.below[o, t]
                if len(ws) >= 2 and all(len(ws & f) < 0.3 * min(len(ws), len(f)) for f in out):
                    out.append(ws)
        return len(out)

    def still_there(self, text: str, t: float) -> bool:
        """In two pictures or more well after `t`, with another record below it by then."""
        later, names = float(self.cfg.get("later", 3)), self.same(text)
        now = set().union(*(self.below.get((o, t), set()) for o in names))
        after = [self.below[o, x] for o in names for x in self.seen[o] if x > t + later]
        return sum(len(ws) >= 2 and len(ws & now) < 0.3 * len(ws) for ws in after) >= 2


def cut(lines: list[dict], standing: Standing, t: float
        ) -> tuple[float, list[dict], list[dict]]:
    """(where what stands behind ends, the lines down to there, the lines below it) in the
    picture at `t`; 0.0 when nothing stands there that later pictures show too."""
    back = [x for x in lines if x["box"][1] < 0.5 and standing.stays(x["text"])
            and standing.still_there(x["text"], t)]
    if not back:
        return 0.0, [], lines
    y = max(x["box"][3] for x in back)
    above = [x for x in lines if (x["box"][1] + x["box"][3]) / 2 <= y]
    return y, above, [x for x in lines if not any(x is b for b in above)]


def named_from(e: dict, above: list[dict]) -> bool:
    """The entry's title is what the words above the cut say."""
    said = vlm._fold(" ".join(x["text"] for x in above))
    title = vlm._fold(e.get("title") or "")
    return len(title) >= 6 and (fuzz.token_set_ratio(title, said) >= 85 or fuzz.partial_ratio(
        title.replace(" ", ""), said.replace(" ", "")) >= 90)  # "SOFTLIGHTSWARMMOOD"


def in_title(e: dict, x: dict) -> bool:
    """A line that is part of the entry's title."""
    k, title = vlm._fold(x["text"]), vlm._fold(e.get("title") or "")
    return len(k) >= 6 and len(title) >= 6 and fuzz.partial_ratio(k, title) >= 85 \
        and len(k) <= len(title) + 3


def read_below(client, con, run: Path, e: dict, y: float, below: list[dict], icfg: dict,
               vcfg: dict) -> dict | None:
    """The entry as the picture under the cut reads, or None when it cannot be cut."""
    import cv2

    im = cv2.imread(str(run / e["crop"]))
    if im is None:
        return None
    h = im.shape[0]
    p = run / (PREFIX + e["crop"])
    cv2.imwrite(str(p), im[int(h * y):int(h * min(1.0, y + 0.6))], [cv2.IMWRITE_JPEG_QUALITY, 92])
    new = {"crop": p.name, "t": e["t"], "ocr_text": " | ".join(x["text"] for x in below)}
    m = ocr.match_lines(con, below, icfg, None) if below else None
    if m and m.candidates:
        new["candidates"] = [{"kind": c.kind, "id": c.id, "artist": c.artist, "title": c.title,
                              "year": c.year, "score": round(c.score, 1)}
                             for c in m.candidates[:5]]
    vlm.name_crop(client, con, p, new, vcfg, below)
    p.unlink(missing_ok=True)
    by_number(con, new, below, vcfg)
    return new


def by_number(con, e: dict, below: list[dict], vcfg: dict) -> None:
    """A title many acts recorded ("My Fair Lady") goes to the one entry whose catalog number is
    printed below the cut, when one is: CXS 243 is the Roxy Theater Orchestra's."""
    if not titled(e):
        return
    hits = vlm.number_hits(con, e.get("vlm_read") or {}, below, vcfg)
    title = vlm._fold(e.get("title") or "")
    if len(hits) == 1 and vlm._fold(hits[0].title or "") == title \
            and str(hits[0].id) != str(e.get(f"{hits[0].kind}_id")):
        e.pop("master_id", None)
        e.pop("release_id", None)
        ocr.name_entry(e, hits[0], "vlm")


def titled(e: dict) -> bool:
    """Named, and by a title the model read: an act alone is named after its self-titled album,
    and print alone may be the spine of a record in front."""
    return bool(e.get("method") and vlm._fold(str((e.get("vlm_read") or {}).get("title") or "")))


KEYS = ("artist", "title", "year", "method", "master_id", "release_id", "candidates", "vlm_read",
        "vlm_rejected", "vlm_number")


def look_again(run: Path, con, entries: list[dict], lines: dict[str, list[dict]], cfg: dict,
               icfg: dict, vcfg: dict, client=None, only: set[str] | None = None,
               log: Callable[[str], None] = print) -> list[dict]:
    """Change the entries (in place) that were read from what stands behind; returns those
    that got a name. `only`: just these crops."""
    standing, out, looked = Standing(entries, lines, cfg), [], 0
    client = client or vlm.Client(vcfg, run / "vlm_cache")
    low, high = cfg.get("cut", [0.08, 0.65])
    for e in entries:
        crop = e.get("crop")
        if not crop or (only is not None and crop not in only):
            continue
        y, back, below = cut(lines.get(crop, []), standing, _at(e))
        if not low < y < high:
            continue
        named = bool(e.get("method") or e.get("master_id") or e.get("release_id"))
        # named after words that stay in view, not after a title that only this picture shows
        if named and not (named_from(e, back) and any(
                in_title(e, x) and standing.stays(x["text"])
                and standing.still_there(x["text"], _at(e)) for x in back)):
            continue
        new = read_below(client, con, run, e, y, below, icfg, vcfg)
        looked += 1
        if new is None or (named and not titled(new)) or (titled(new) and named_from(new, back)):
            continue
        if titled(new):
            if named and all(new.get(k) == e.get(k) for k in ("master_id", "release_id")):
                continue
            if named:
                e["behind"] = f"{e.get('artist')} – {e.get('title')}"
            for k in KEYS:
                e.pop(k, None)
            e.update({k: new[k] for k in KEYS if k in new}, front=round(y, 3))
            out.append(e)
        elif (new.get("vlm_read") or {}).get("artist"):
            # the act at least is the front record's: kept beside the first reading, which the
            # later steps go by (Ray Conniff, IMG_5926 2:22, was lost without it)
            e["front_read"] = new["vlm_read"]
    client.save()
    log(f"behind: {looked} pictures read again under what stands behind, {len(out)} named")
    return out
