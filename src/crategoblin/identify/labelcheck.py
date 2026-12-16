"""Which of several pressings is this 45? The label in the picture against each one's own label.

A number shared by a regular copy, a promo and a later label design leaves the catalog several
entries, and the list used to show one of them. Here the photographed label is laid over
Discogs' pictures of every entry: type set the same way lands on the same points (colour is not
used, light changes it). An entry is picked only when its own label is clearly ahead, the label
read off the photo is that side of the record, no other entry's own picture looks the same, and
promo wording agrees: "not for sale" read means a promo, not read means never a promo. Owner
counts are never used. Anything else stays open, and the record's sheet lists the entries.

`cg labelcheck RUN` runs on a crate of 45s after the list is priced ([singles.label_check]); a
pressing it changes is priced again by itself. Rows the owner ruled on are not looked at. What
was said of each row is in run/labelcheck.json. Measured in docs/label-match-2026-12-15.md.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

from rapidfuzz import fuzz

from crategoblin.identify import covercheck

FILE = "labelcheck.json"
PROMO = re.compile(r"promo|not\s*for\s*sale|audition|demonstration|d\.?j\.?\s*copy|sample\s*copy|"
                   r"for broadcast|radio station", re.IGNORECASE)
PROMO_FORMATS = {"Promo", "Test Pressing", "White Label", "Acetate"}
# words every label of a company carries: they do not tell one side from the other
COMMON = {
    "records", "record", "stereo", "time", "produced", "with", "from", "music", "inc", "side",
    "corp", "trade", "mark", "made", "manufactured", "registered", "marca", "patent"}


@dataclass
class Look:
    """One catalog entry beside the photo."""
    id: str
    points: int = 0        # points of its best picture that land on the photo's label
    spread: float = 0.0    # share of that picture they span
    pic: str = ""
    pics: int = 0          # pictures Discogs has of it
    promo: bool = False    # a promo, by its format or the wording on its pictures
    side: float = 0.0      # share of its label's own words that the photo shows
    own: int = 0           # points its pictures share with the best entry's picture
    other_side: bool = False  # its pictures show only the side the photo does not


def _fold(s: str) -> str:
    return " ".join(re.findall("[a-z0-9]+", (s or "").lower()))


def _plain(s: str) -> str:
    return re.sub("[^A-Z0-9]", "", (s or "").upper())


def _words(s: str) -> set[str]:
    return {w for w in _fold(s).split() if len(w) > 3} - COMMON


def same_side(photo: str, pic: str) -> float:
    """Share of a catalog label's own words that were read off the photo."""
    a, b = _words(photo), _words(pic)
    if len(b) < 3:
        return 0.0
    return sum(any(w == x or fuzz.ratio(w, x) >= 82 for x in a) for w in b) / len(b)


def reads(track: str, text: str) -> bool:
    t = _fold(re.sub(r"\(.*?\)", "", track))
    return len(t) > 3 and fuzz.partial_ratio(t, _fold(text)) >= 82


def first_look(text: str, looks: list[Look], cfg: dict) -> tuple[str, Look | None]:
    """("", entry) when one label is clearly ahead of the others, else (why not, None)."""
    promo = bool(PROMO.search(text or ""))
    looks = sorted(looks, key=lambda x: -x.points)
    live = ([x for x in looks if x.promo] or looks) if promo else [
        x for x in looks if not x.promo]
    if not live:
        return "only promos are listed, and no promo wording was read", None
    best, rest = live[0], live[1:]
    if best.points < int(cfg.get("points", 60)) or best.spread < float(cfg.get("spread", 0.25)):
        return "the label is not clear enough", None
    for x in rest:
        if x.points * float(cfg.get("lead", 1.8)) > best.points:
            return "two labels look alike", None
        if not x.pics:
            return "one has no picture", None
        if x.points >= 12 and x.side < 0.6 * best.side:
            return "one shows only its other side", None
    if best.side < 0.25:
        return "only the other side is pictured", None
    return "", best


def settled(best: Look, own_side: bool, text: str, looks: list[Look], cfg: dict) -> str:
    """"" when the entries' own pictures tell them apart too, else why it stays open."""
    promo = bool(PROMO.search(text or ""))
    live = [x for x in looks if x is not best and x.pics and x.promo == promo]
    if not own_side:
        return "the side was not read"
    if any(x.other_side and x.own >= 12 for x in live):
        return "one shows only its other side"
    if any(x.own > float(cfg.get("alike", 0.5)) * best.points for x in live):
        return "two labels look alike"
    return ""


def entries(con: sqlite3.Connection, r: dict, cfg: dict) -> tuple[list[str], bool]:
    """The releases the row could be, and whether a number ties them to it: those the naming
    left open, those with the same title and number, or the album's 45s that carry the number
    read."""
    from crategoblin.price.pressing import catno_match

    known = [str(x) for x in r.get("pressing_ids") or []]
    if len(known) > 1:
        return known, True
    if r.get("kind") == "release":
        me = con.execute("select artist, title, catno from releases where release_id = ?",
                         (int(r["id"]),)).fetchone()
        num = _plain(me[2]) if me else ""
        if not num:
            return [], False
        q = " ".join(f'"{w}"' for w in re.findall(r"\w+", f"{me[0]} {me[1]}")[:6])
        try:
            same = con.execute(
                "select release_id, catno from releases where release_id in (select rowid from "
                "releases_fts where releases_fts match ? limit 200)", (q,)).fetchall()
        except sqlite3.Error:
            return [], False
        out = [str(i) for i, c in same
               if _plain(c) == num or num in [_plain(y) for y in (c or "").split(",")]]
        return list(dict.fromkeys([str(r["id"]), *out])), True
    if r.get("kind") != "master":
        return [], False
    all_ = con.execute("select release_id, catno, fmt, country from releases where master_id = ?",
                       (int(r["id"]),)).fetchall()
    all_ = [x for x in all_ if '12"' not in (x[2] or "") and "LP" not in (x[2] or "")] or all_
    text = r.get("text") or ""
    numbers = [w for w in re.split(r"\s*\|\s*", text) if any(ch.isdigit() for ch in w)]
    hit = [x for x in all_ if len(_plain(x[1])) > 3 and (
        _plain(x[1]) in _plain(text) or any(catno_match(w, x[1], 80) for w in numbers))]
    out, home = hit or all_, cfg.get("home", "US")
    if len(out) > 8:
        out = [x for x in out if x[3] == home] or out
    return [str(x[0]) for x in out], bool(hit)


class Labels:
    """Discogs' pictures of a release, their text and its facts; fetched and read once."""

    def __init__(self, client, folder: Path, cfg: dict, fetch: Callable[[str], bytes],
                 read: Callable[[Path], list[dict]]):
        self.client, self.dir, self.cfg, self.fetch, self.read = client, folder, cfg, fetch, read
        self.dir.mkdir(parents=True, exist_ok=True)
        self._rel: dict[str, dict] = {}
        self._feat: dict[Path, object] = {}

    def release(self, rid: str) -> dict:
        from crategoblin.price.discogs import DiscogsError

        if rid not in self._rel:
            try:
                self._rel[rid] = self.client.release(rid)
            except (DiscogsError, OSError):
                self._rel[rid] = {}
        return self._rel[rid]

    def pictures(self, rid: str) -> list[Path]:
        from crategoblin.price import art

        out = []
        for k, im in enumerate((self.release(rid).get("images") or [])[:8]):
            f = self.dir / f"{rid}-{k}.jpg"
            if not f.exists() and im.get("uri"):
                try:
                    art.save(self.fetch(im["uri"]), f, int(self.cfg.get("side", 700)), 80)
                except OSError:
                    continue  # asked again next time
            if f.exists():
                out.append(f)
        return out

    def text(self, pic: Path) -> str:
        f = pic.with_suffix(".txt")
        if not f.exists():
            f.write_text(" ".join(x["text"] for x in self.read(pic)))
        return f.read_text()

    def features(self, pic: Path):
        if pic not in self._feat:
            self._feat[pic] = covercheck.features(pic, int(self.cfg.get("side", 700)), {
                "features": self.cfg.get("features", 4000)})
        return self._feat[pic]

    def tracks(self, rid: str) -> list[str]:
        return [t.get("title") or "" for t in self.release(rid).get("tracklist") or []
                if t.get("type_", "track") == "track"]

    def promo(self, rid: str) -> bool:
        said = {d for f in self.release(rid).get("formats") or []
                for d in [*(f.get("descriptions") or []), f.get("text") or ""]}
        return bool(said & PROMO_FORMATS)

    def forget(self) -> None:
        self._feat.clear()


def points(photo, label) -> tuple[int, float]:
    """(points, spread) of a catalog label laid over a photo (both covercheck.features)."""
    import cv2
    import numpy as np

    if photo is None or label is None:
        return 0, 0.0
    pairs = cv2.BFMatcher(cv2.NORM_L2).knnMatch(label[1], photo[1], k=2)
    good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < 0.75 * p[1].distance]
    if len(good) < 8:
        return 0, 0.0
    src = np.float32([label[0][m.queryIdx] for m in good])
    dst = np.float32([photo[0][m.trainIdx] for m in good])
    cv2.setRNGSeed(7)  # the same picture gives the same answer every time
    hom, mask = cv2.findHomography(src, dst, cv2.RANSAC, 5.0)
    if hom is None or np.linalg.det(hom[:2, :2]) <= 0:
        return 0, 0.0
    on = mask.ravel() > 0
    n = len({tuple(p) for p in np.round(dst[on]).tolist()})
    area = cv2.contourArea(cv2.convexHull(src[on])) if on.sum() > 2 else 0.0
    return n, round(float(area) / (label[2][0] * label[2][1]), 3)


def compare(photo: Path, text: str, ids: list[str], tied: bool, labels: Labels, cfg: dict
            ) -> tuple[str, Look | None, list[Look]]:
    """(why it stays open or "", the entry picked or None, every entry looked at)."""
    seen = covercheck.features(photo, int(cfg.get("photo_side", 1600)),
                               {"features": cfg.get("photo_features", 6000)})
    looks, pics = [], {i: labels.pictures(i) for i in ids}
    for i in ids:
        said = [labels.text(p) for p in pics[i]]
        x = Look(i, pics=len(pics[i]), side=max([same_side(text, s) for s in said] or [0.0]),
                 promo=labels.promo(i) or any(PROMO.search(s) for s in said))
        with ThreadPoolExecutor(int(cfg.get("workers", 4))) as ex:
            got = list(ex.map(lambda p: (*points(seen, labels.features(p)), p.name), pics[i]))
        if got:  # the first of equals, as the pictures are listed
            x.points, x.spread, x.pic = max(got, key=lambda g: g[0])
        looks.append(x)
    why, best = first_look(text, looks, cfg)
    if best is not None:
        on = [t for t in labels.tracks(best.id) if reads(t, text)]

        def shows(p: Path) -> bool:
            return any(reads(t, labels.text(p)) for t in on)

        mine = labels.dir / best.pic
        for x in looks:
            if x is best or not pics[x.id]:
                continue
            side = [p for p in pics[x.id] if shows(p)]
            x.other_side = not side
            x.own = max(points(labels.features(mine), labels.features(p))[0]
                        for p in side or pics[x.id])
        why = settled(best, shows(mine), text, looks, cfg)
        if not why and not tied:
            why = "the number does not fit"
    labels.forget()
    return why, None if why else best, sorted(looks, key=lambda x: -x.points)


def run(d: Path, con, labels: Labels, cfg: dict, log: Callable[[str], None] = print
        ) -> list[dict]:
    """run/labelcheck.json for a crate, and the predictions whose pressing changes, ready to
    be priced again."""
    recs = json.loads((d / "ranked.json").read_text())
    keep, preds, said, out = covercheck.ruled(d), covercheck.predictions(d), {}, []
    for r in recs:
        key = f"{float(r['t']):.1f}"
        if (key in keep or not r.get("title") or r.get("kind") not in ("master", "release")
                or not r.get("crop") or not (d / r["crop"]).is_file()):
            continue
        ids, tied = entries(con, r, cfg)
        if not 2 <= len(ids) <= int(cfg.get("most", 14)):
            continue
        why, best, looks = compare(d / r["crop"], r.get("text") or "", ids, tied, labels, cfg)
        said[key] = {"id": best.id if best else "", "why": why, "was": [r["kind"], str(r["id"])],
                     "entries": [{**asdict(x), "line": line(labels.release(x.id))}
                                 for x in looks]}
        if best is None or (r["kind"], str(r["id"])) == ("release", best.id):
            continue
        e = dict(preds.get(r["crop"]) or {"crop": r["crop"]})
        e.update(artist=r["artist"], title=r["title"], master_id=None, release_id=int(best.id),
                 t=r["t"], row=key)
        out.append(e)
    covercheck.save(d / FILE, said)
    log(f"labels compared for {len(said)} singles: {sum(bool(x['id']) for x in said.values())} "
        f"pressings settled, {len(out)} of them to price again")
    return out


def line(rel: dict) -> str:
    """"RCA Victor 47-9960 · US 1971 · Promo": what tells one entry from the next."""
    lab = (rel.get("labels") or [{}])[0]
    kinds = [d for f in rel.get("formats") or []
             for d in [*(f.get("descriptions") or []), f.get("text") or ""]
             if d and d not in ('7"', "45 RPM", "Single", "Stereo", "Mono")]
    place = " ".join(str(x) for x in (rel.get("country"), rel.get("year") or "") if x)
    return " · ".join(x for x in (f"{lab.get('name', '')} {lab.get('catno', '')}".strip(), place,
                                  ", ".join(dict.fromkeys(kinds))) if x)


def put_back(d: Path, priced: list[dict], changed: list[dict]) -> int:
    """The priced rows in place of the ones whose pressing changed; how many went in. The list
    is read again first: a row the owner answered meanwhile stays as it is."""
    from crategoblin.web.live import order_key

    f = d / "ranked.json"
    recs, keep, n = json.loads(f.read_text()), covercheck.ruled(d), 0
    rows = {str(r["id"]): r for r in priced if r.get("kind") == "release"}
    for e in changed:
        new = rows.get(str(e["release_id"]))
        for i, r in enumerate(recs):
            if (new is None or e["row"] in keep or r.get("crop") != e["crop"]
                    or f"{float(r['t']):.1f}" != e["row"]):
                continue
            shop = {k: v for k, v in r.items() if k.startswith("store_") and v}
            same = {k: r[k] for k in ("t", "crop", "sightings") if k in r}
            recs[i] = {**new, **shop, **same}
            n += 1
    covercheck.save(f, sorted(recs, key=order_key), 1)
    return n


def annotate(d: Path, recs: list[dict], on: bool = True) -> list[dict]:
    """r["label_match"] for the record's sheet: the entry picked, or the ones still open. A row
    that shows another record by now (the owner's fix, a re-run) says nothing."""
    try:
        said = json.loads((d / FILE).read_text()) if on else {}
    except (OSError, ValueError):
        return recs
    for r in recs:
        x = said.get(f"{float(r['t']):.1f}")
        if not x or r.get("wrong_only") or r.get("renamed") or r.get("fixed_url"):
            continue
        now = [r.get("kind"), str(r.get("id"))]
        if x["id"] and now == ["release", x["id"]]:
            r["label_match"] = {"id": x["id"], "of": len(x["entries"]), "line": next(
                e["line"] for e in x["entries"] if e["id"] == x["id"])}
        elif not x["id"] and now == x["was"]:
            r["label_match"] = {"id": "", "why": x["why"], "entries": x["entries"]}
    return recs
