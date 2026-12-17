"""Does the cover in the picture match Discogs' picture of the record it was named as?

For names the reading alone leaves unsure (title hidden, only the act read), and for covers
whose act was read but no album found. The picture is compared with the catalog cover of the
name, then, if that is not it, with the act's other albums: matching points (SIFT) that agree
on one flat cover lying in the picture. Text is not looked at, so it is a second opinion that
does not repeat the first one's mistake. Measured in docs/cover-check-2026-12-15.md.

`cg covercheck RUN` runs between naming and pricing. A match makes the name sure (`cover_ok`,
price/confidence.py) or corrects the album; no match changes nothing. Pictures are fetched
once from Discogs (read-only, [discogs] requests_per_minute) and kept under [cover_check] dir.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from rapidfuzz import fuzz

FILE = "covercheck.json"
READS = ("front_read", "vlm_read", "claude_read")  # what the models read off a picture
NUMBER = re.compile(r"\b[A-Z]{1,4}\d?[ -]?\d{4,6}\b")
NOBODY = {"", "various", "various artists", "unknown", "unknown artist", "no artist"}


@dataclass(frozen=True)
class Match:
    points: int = 0       # matching points that agree on one flat cover
    area: float = 0.0     # share of the picture that cover fills
    centre: bool = False  # it lies across the middle of the picture
    spread: float = 0.0   # share of the cover those points span (a logo alone spans little)
    reach: float = 1.0    # how far down the picture they go (1 = its bottom)


def features(path: Path, side: int, cfg: dict):
    """Points and descriptors of a picture at most `side` px, or None."""
    import cv2
    import numpy as np

    g = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if g is None:
        return None
    s = side / max(g.shape)
    g = cv2.resize(g, None, fx=s, fy=s,
                   interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
    sift = cv2.SIFT_create(nfeatures=int(cfg.get("features", 3000)), contrastThreshold=0.02)
    kp, d = sift.detectAndCompute(g, None)
    if d is None or len(d) < 8:
        return None
    d = np.sqrt(d / (d.sum(1, keepdims=True) + 1e-7)).astype(np.float32)
    return np.float32([k.pt for k in kp]), d, g.shape


def _fit(photo, cover, cfg: dict):
    """(homography, cover points, photo points, agreeing) of a cover laid on a photo, or None."""
    import cv2
    import numpy as np

    if photo is None or cover is None or len(cover[0]) < 8:
        return None
    ratio = float(cfg.get("ratio", 0.75))
    pairs = cv2.BFMatcher(cv2.NORM_L2).knnMatch(cover[1], photo[1], k=2)
    good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < ratio * p[1].distance]
    if len(good) < 6:
        return None
    src = np.float32([cover[0][m.queryIdx] for m in good])
    dst = np.float32([photo[0][m.trainIdx] for m in good])
    cv2.setRNGSeed(7)  # the same picture gives the same answer every time
    hom, mask = cv2.findHomography(src, dst, cv2.RANSAC, 5.0)
    return None if hom is None else (hom, src, dst, mask.ravel() > 0)


def _count(dst, on) -> int:
    import numpy as np

    return len({tuple(p) for p in np.round(dst[on]).tolist()})  # one photo spot counts once


def _corners(hom, shape):
    import cv2
    import numpy as np

    h, w = shape
    return cv2.perspectiveTransform(np.float32([[[0, 0], [w, 0], [w, h], [0, h]]]), hom)[0]


def match(photo, cover, cfg: dict) -> Match:
    """How well a catalog cover is found in a photo (both from `features`)."""
    import cv2
    import numpy as np

    fit = _fit(photo, cover, cfg)
    if fit is None:
        return Match()
    hom, src, dst, on = fit
    points, (h, w), box = _count(dst, on), cover[2], _corners(hom, cover[2])
    ph, pw = photo[2]
    area = float(cv2.contourArea(box)) / (ph * pw)
    if (not cv2.isContourConvex(np.round(box).astype(np.int32)) or np.linalg.det(hom[:2, :2]) <= 0
            or not 0.05 < area < 4):  # folded, mirrored, or no size a cover can have
        return Match()
    spread = float(cv2.contourArea(cv2.convexHull(src[on]))) / (h * w)
    return Match(points, round(area, 3),
                 any(cv2.pointPolygonTest(box, (pw / 2, ph * y), False) >= 0
                     for y in (0.35, 0.5, 0.65)), round(spread, 3),
                 round(float(np.percentile(dst[on][:, 1], 90)) / ph, 3))


def same_copy(photo: Path, theirs: Path, cover: Path, cfg: dict) -> bool:
    """Whether a photo shows the record another photo shows: compared only where that record's
    cover lies in the other photo, so that the crate and the sleeves around do not count. The
    same copy agrees in far more than its cover's print (the light, the sleeve, the sticker)."""
    import cv2
    import numpy as np

    side = int(cfg.get("photo_side", 1024))
    b = features(theirs, side, cfg)
    fit = _fit(b, features(cover, int(cfg.get("side", 600)), cfg), cfg)
    if fit is None:
        return False
    known = _count(fit[2], fit[3])
    h, w = cv2.imread(str(cover), cv2.IMREAD_GRAYSCALE).shape
    s = int(cfg.get("side", 600)) / max(h, w)
    box = _corners(fit[0], (round(h * s), round(w * s)))
    on = np.array([cv2.pointPolygonTest(box, (float(x), float(y)), False) >= 0 for x, y in b[0]])
    if known < int(cfg.get("points", 20)) * 0.75:
        return False
    got = _fit(features(photo, side, cfg), (b[0][on], b[1][on], b[2]), cfg)
    n = 0 if got is None else _count(got[2], got[3])
    return n >= int(cfg.get("copy_points", 40)) and n >= known * float(cfg.get("copy_share", 0.5))


def looked_again(photo: Path, theirs: Path, cover: Path, cfg: dict) -> bool:
    """Whether a photo shows the record another photo shows, when too little of the cover is in
    it to tell by the cover. Only points where that cover is really seen in the other photo
    count, not the records in front of it, whose tops are in both photos."""
    import cv2
    import numpy as np

    side, small = int(cfg.get("photo_side", 1024)), int(cfg.get("side", 600))
    b = features(theirs, side, cfg)
    fit = _fit(b, features(cover, small, cfg), cfg)
    if fit is None or _count(fit[2], fit[3]) < int(cfg.get("again_known", 10)):
        return False
    h, w = cv2.imread(str(cover), cv2.IMREAD_GRAYSCALE).shape
    s = small / max(h, w)
    box = _corners(fit[0], (round(h * s), round(w * s)))
    low = np.percentile(fit[2][fit[3]][:, 1], 97) + 8
    on = np.array([y <= low and cv2.pointPolygonTest(box, (float(x), float(y)), False) >= 0
                   for x, y in b[0]])
    if on.sum() < int(cfg.get("again_points", 30)):
        return False
    got = _fit(features(photo, side, cfg), (b[0][on], b[1][on], b[2]), cfg)
    n = 0 if got is None else _count(got[2], got[3])
    return n >= int(cfg.get("again_points", 30)) and n >= on.sum() * float(cfg["again_share"])


def albums(con, artist: str, kinds: set[str], cap: int, read: str = "",
           parts: bool = False) -> list[tuple]:
    """(kind, id, artist, title) of the act's albums in the local catalog: those whose title
    was read first, then the most pressed. `parts`: also those it shares with others
    ("Frédéric Chopin, Vladimir Horowitz"), and when there are none at all, those of an act
    with one word spelled a little otherwise (a sticker's "Steve Back" is Steve Bach)."""
    from crategoblin.identify import catalog

    name = catalog.normalize(artist)
    if len(name) < 2 or name in NOBODY:
        return []
    words = " ".join(f'"{w}"' for w in name.split())

    def close(a: str) -> bool:
        each = [a or "", *(re.split(r"(?i)[,/&]| and | with ", a or "") if parts else ())]
        return any(max(fuzz.ratio(name, n), fuzz.token_sort_ratio(name, n)) >= 80
                   for n in map(catalog.normalize, each))

    rows = con.execute(
        "SELECT m.master_id, m.artist, m.title, m.fmts, "
        "(SELECT count(*) FROM releases r WHERE r.master_id = m.master_id) "
        "FROM masters_fts f JOIN masters m ON m.master_id = f.rowid "
        "WHERE masters_fts MATCH ? LIMIT 600", (f"artist : ({words})",)).fetchall()
    out = [("master", str(i), a, t, n) for i, a, t, fmts, n in rows
           if set((fmts or "").split(",")) & kinds and close(a)]
    rows = con.execute(
        "SELECT r.release_id, r.artist, r.title, r.fmt FROM releases_fts f "
        "JOIN releases r ON r.release_id = f.rowid "
        "WHERE releases_fts MATCH ? AND r.master_id IS NULL LIMIT 200",
        (f"artist : ({words})",)).fetchall()
    out += [("release", str(i), a, t, 1) for i, a, t, fmt in rows if fmt in kinds and close(a)]
    if parts and not out:
        near = {a for w in name.split() if len(w) >= 4 for (a,) in con.execute(
            "SELECT DISTINCT m.artist FROM masters_fts f JOIN masters m ON m.master_id = f.rowid "
            "WHERE masters_fts MATCH ? LIMIT 400", ("artist : (" + " ".join(
                f'"{w[:max(3, len(w) // 2)]}"*' if x == w else f'"{x}"' for x in name.split()) + ")",))}
        near = {a for a in near if fuzz.ratio(name, catalog.normalize(a)) >= 88}
        if len(near) == 1 and len(name.split()) > 1:
            return albums(con, near.pop(), kinds, cap, read)
    seen = catalog.normalize(read)

    def was_read(t: str) -> bool:
        t = catalog.normalize(t or "")
        return len(t) > 4 and fuzz.partial_ratio(t, seen) >= 90

    out.sort(key=lambda r: (not was_read(r[3]), -r[4]))
    return [r[:4] for r in out[:cap]]


def titled(con, words: str, kinds: set[str], cap: int) -> list[tuple]:
    """Albums with all these words in the title, the most pressed first."""
    from crategoblin.identify import catalog

    q = " ".join(f'"{w}"' for w in catalog.normalize(words).split() if w != "and")
    rows = con.execute(
        "SELECT m.master_id, m.artist, m.title, m.fmts, "
        "(SELECT count(*) FROM releases r WHERE r.master_id = m.master_id) "
        "FROM masters_fts f JOIN masters m ON m.master_id = f.rowid "
        "WHERE masters_fts MATCH ? LIMIT 300", (f"title : ({q})",)).fetchall() if q else []
    rows = [r for r in rows if set((r[3] or "").split(",")) & kinds]
    return [("master", str(i), a, t) for i, a, t, _, n in sorted(rows, key=lambda r: -r[4])[:cap]]


def pressings(con, e: dict, names: list[tuple], kinds: set[str], cap: int) -> list[tuple]:
    """(kind, id, artist, title, album) of the pressings whose title was read, the closest
    first, then the US ones: an album's own picture may be another country's cover, under
    another title ("Spanish Guitar Music" is The Guitar In The Spanish Golden
    Age)."""
    from crategoblin.identify import catalog

    said = [t for t in dict.fromkeys(catalog.normalize(t) for _, t in said_names(e))
            if len(t) >= 5]

    def close(title: str) -> float:
        title = catalog.normalize(title or "")
        return max((max(fuzz.token_set_ratio(title, t), fuzz.token_sort_ratio(title, t),
                        fuzz.partial_ratio(title, t) if min(len(t), len(title)) >= 10 else 0)
                    + fuzz.token_sort_ratio(title, t) / 1000 for t in said), default=0)

    more = [n for act in reads(e)[0] for n in albums(con, act, kinds, 200)
            if close(n[3]) >= 85] if said else []
    found, have = [], {n[1] for n in names if n[0] == "release"}  # compared once, not twice at once
    for n in {n[1]: n for n in [*more, *names] if n[0] == "master"}.values():
        rows = con.execute("SELECT release_id, title, country FROM releases WHERE "
                           "master_id = ?", (int(n[1]),)).fetchall()
        found += [(-round(close(t)), c != "US", -close(t), i, n) for i, t, c in rows
                  if close(t) >= 85 and str(i) not in have]
    return [("release", str(i), n[2], n[3], n[1]) for *_, i, n in sorted(found)[:cap]]


class Covers:
    """Discogs' picture of an album, fetched once and kept; None when it has none."""

    def __init__(self, client, folder: Path, cfg: dict, fetch: Callable[[str], bytes]):
        self.client, self.dir, self.cfg, self.fetch = client, folder, cfg, fetch
        self.dir.mkdir(parents=True, exist_ok=True)

    def path(self, kind: str, rid: str) -> Path | None:
        from crategoblin.price import art
        from crategoblin.price.discogs import DiscogsError

        f = self.dir / f"{kind}-{rid}.jpg"
        none = f.with_suffix(".none")
        if f.exists():
            return f
        if none.exists():
            return None
        try:
            url = art.pick(self.client.master(rid) if kind == "master"
                           else self.client.release(rid))
            if not url:
                none.touch()
                return None
            data = self.fetch(url)
        except (DiscogsError, OSError):
            return None  # asked again next time
        return f if art.save(data, f, int(self.cfg.get("side", 600)), 80) else None

    def others(self, kind: str, rid: str) -> list[Path]:
        """The entry's other pictures ([cover_check] all_pictures): another sleeve, the back,
        a picture filed second. Never one of a disc: a label stands for its whole series."""
        from crategoblin.price import art
        from crategoblin.price.discogs import DiscogsError

        try:
            d = self.client.master(rid) if kind == "master" else self.client.release(rid)
        except (DiscogsError, OSError):
            return []
        urls = [i["uri"] for i in d.get("images") or [] if i.get("uri")]
        out = []
        for n, url in enumerate(urls[: int(self.cfg.get("pictures", 10))]):
            f = self.dir / f"{kind}-{rid}-{n}.jpg"
            if url == art.pick(d):
                continue
            try:
                if not f.exists() and not art.save(self.fetch(url), f,
                                                   int(self.cfg.get("side", 600)), 80):
                    continue
            except OSError:
                continue  # asked again next time
            if not looks_like_disc(f):
                out.append(f)
        return out


def looks_like_disc(path: Path) -> bool:
    """A round thing fills the picture, or a spindle hole is in its middle: a record or its
    label. Too many are called so (covers with a circle on them), never too few."""
    import cv2

    g = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if g is None:
        return True
    s = 240 / max(g.shape)
    g = cv2.GaussianBlur(cv2.resize(g, None, fx=s, fy=s, interpolation=cv2.INTER_AREA), (5, 5), 1)
    h, w = g.shape
    m = min(h, w)

    def round_at(low: float, high: float, perfect: float, off: float) -> bool:
        c = cv2.HoughCircles(g, cv2.HOUGH_GRADIENT_ALT, 1.5, 8, param1=150, param2=perfect,
                             minRadius=max(2, int(low * m)), maxRadius=int(high * m))
        return c is not None and any(abs(x - w / 2) < off * w and abs(y - h / 2) < off * h
                                     for x, y, _ in c[0])

    return round_at(.2, .75, .7, .2) or round_at(0, .06, .6, .08)


def sure(m: Match, cfg: dict) -> bool:
    """Enough points on the cover in the middle of the picture. A cover seen only along the
    top stands behind the record the picture is of."""
    return (m.points >= int(cfg.get("points", 20)) and m.centre
            and m.spread >= float(cfg.get("spread", 0.02))
            and m.reach >= float(cfg.get("reach", 0.35)))


def choose(found: list[tuple[Match, tuple]], cfg: dict) -> tuple[Match, tuple] | None:
    """The album whose cover is in the picture: sure, and clearly ahead of every other. Of
    covers that match alike (an album entered twice, a reissue) the name read, the first in
    `found`, wins; else they must be one title; else nothing is said."""
    from crategoblin.identify import catalog

    if not found:
        return None
    best = max(found, key=lambda f: f[0].points)
    if not sure(best[0], cfg):
        return None
    lead = float(cfg.get("lead", 2.0))
    near = [f for f in found if f[0].points * lead > best[0].points]
    if found[0] in near and sure(found[0][0], cfg):
        return found[0]
    title = catalog.normalize(best[1][3])
    if all(fuzz.ratio(title, catalog.normalize(f[1][3])) >= 85 for f in near):
        return best
    return None


def strip_of(photo: Path, name: tuple, others: list[tuple], folder: Path, cfg: dict) -> bool:
    """Whether the part of a cover that shows is this album's: its points lie on the catalog
    cover, `lead` times as many as on any other album of the act. Less than `sure`: a strip
    with only the name on it spans too little to name a record by. Kept covers only, no fetch."""
    side = int(cfg.get("side", 600))
    files = [folder / f"{n[0]}-{n[1]}.jpg" for n in (name, *others)]
    if not files[0].exists():
        return False
    seen = features(photo, int(cfg.get("photo_side", 1024)), cfg)
    own = match(seen, features(files[0], side, cfg), cfg)
    if not sure(own, {**cfg, "spread": 0}):
        return False
    return all(match(seen, features(f, side, cfg), cfg).points * float(cfg.get("lead", 2.0))
               <= own.points for f in files[1:] if f.exists() and f != files[0])


def few(photo: Path, names: list[tuple], folder: Path, cfg: dict) -> Match | None:
    """The row's own name (the first of `names`) with too few points to name a record by, yet
    enough to end the doubt about one: well down the cover, and `lead` times those of every
    other album compared, of which there must be some (one cover alone says little: the film's
    Hair had 11 points on the stage cast's). Kept covers only, no fetch."""
    least = int(cfg.get("few_points", 0))
    files = [f for n in names if (f := folder / f"{n[0]}-{n[1]}.jpg").exists()]
    if not least or len(files) <= int(cfg.get("few_others", 3)) or files[0].stem != "-".join(
            names[0][:2]):
        return None
    side = int(cfg.get("side", 600))
    seen = features(photo, int(cfg.get("photo_side", 1024)), cfg)
    own = match(seen, features(files[0], side, cfg), cfg)
    if own.points < least or not own.centre or own.reach < float(cfg.get("few_reach", 0.47)):
        return None
    lead = float(cfg.get("lead", 2.0))
    return own if all(match(seen, features(f, side, cfg), cfg).points * lead <= own.points
                      for f in files[1:]) else None


def reads(e: dict) -> tuple[list[str], str]:
    """(acts, text) read off a picture: by the models, and printed on the cover."""
    said = [e.get(k) for k in READS if isinstance(e.get(k), dict)]
    acts = [e.get("artist"), *(r.get("artist") for r in said)]
    text = " ".join([*(str(r.get("title") or "") for r in said), str(e.get("ocr_text") or "")])
    return [a for a in dict.fromkeys(str(x).strip() for x in acts if x) if a], text


def candidates(con, e: dict, kinds: set[str], cfg: dict, near: list[tuple] = ()) -> list[tuple]:
    """The name itself first, then the records seen seconds away (`near`: a second look at one
    of them shows half its name), the closest text matches, then the act's other albums."""
    out: dict[tuple[str, str], tuple] = {}

    def add(kind, rid, artist, title) -> None:
        if kind in ("master", "release") and rid:
            out.setdefault((kind, str(rid)), (kind, str(rid), artist or "", title or ""))

    if e.get("master_id") or e.get("release_id"):
        add("master" if e.get("master_id") else "release", e.get("master_id") or
            e.get("release_id"), e.get("artist"), e.get("title"))
    for n in near:
        add(*n)
    for c in (e.get("candidates") or [])[: int(cfg.get("text_matches", 4))]:
        add(c.get("kind"), c.get("id"), c.get("artist"), c.get("title"))
    # a title some reader gave, whoever it is filed under: the cover says "Richard Betts", the
    # catalog "Dickey Betts"; seven players' names, the catalog "Traffic"
    from crategoblin.identify import catalog

    for d in (e.get(k) for k in READS):
        title = str((d or {}).get("title") or "")
        if len(catalog.normalize(title)) >= 5:
            for q in (f"{d.get('artist') or ''} {title}", title):
                for c in catalog.search(con, q, int(cfg.get("title_matches", 5)),
                                        int(cfg.get("title_rows", 300))):
                    add(c.kind, c.id, c.artist, c.title)
    # no title read: what was taken for the act may be one ("Ruben & The Jets", by the Mothers)
    if cfg.get("act_as_title") and not any((e.get(k) or {}).get("title") for k in READS):
        for act in reads(e)[0]:
            if len(catalog.normalize(act)) >= 8:
                for c in catalog.search(con, act, int(cfg.get("title_matches", 5)),
                                        int(cfg.get("title_rows", 300))):
                    add(c.kind, c.id, c.artist, c.title)
                for row in titled(con, act, kinds, int(cfg.get("title_matches", 5))):
                    add(*row)
    # and a long catalog number printed on it ("APL1-1167"), though spines show theirs too
    for n in list(dict.fromkeys(NUMBER.findall(str(e.get("ocr_text") or "").upper())))[:4]:
        for c in catalog.by_catno(con, n)[:2]:
            add(c.kind, c.id, c.artist, c.title)
    acts, text = reads(e)
    for act in acts:
        for c in albums(con, act, kinds, int(cfg.get("albums", 15)), text):
            add(*c)
    return list(out.values())[: int(cfg.get("most", 30))]


def by_print(con, e: dict, cfg: dict) -> list[tuple]:
    """More albums to compare: by the rarest words on the picture, in any field of the catalog
    ("SHURE TEST RECORD"). The words may be a cover's that stands behind."""
    from crategoblin.identify import catalog

    if not int(cfg.get("by_words", 0)):
        return []
    said = [str(d.get(k) or "") for d in (e.get(r) or {} for r in READS)
            for k in ("artist", "title", "label", "other_text")]
    texts = [e.get("artist"), e.get("title"), *said, *str(e.get("ocr_text") or "").split(" | ")]
    return [(c.kind, str(c.id), c.artist or "", c.title or "") for c in catalog.by_words(
        con, texts, int(cfg["by_words"]), leave=cfg.get("leave") or ())]


NO_NAME = ("various", "artist", "artists", "unknown", "orchestra", "volume", "with", "from")


def half_read(e: dict, title: str) -> bool:
    """Half the words of an album's title were read. One jacket serves a whole series, and
    "Music Treasures Of The World: Nutcracker Suite" is not the Wagner in it."""
    from crategoblin.identify import catalog

    read = catalog.normalize(" ".join([reads(e)[1], *(t for _, t in said_names(e))])).split()
    want = [w for w in catalog.normalize(title).split() if len(w) > 2 and w not in ("the", "and")]
    have = sum(any(fuzz.ratio(w, r) >= 75 for r in read) for w in want)
    return bool(want) and 2 * have >= len(want)


def stands(hit: tuple, listed: set, cfg: dict) -> bool:
    """An album found by its words alone must agree more, and when the crate has that album
    anyway it stands behind this one."""
    return hit[0].points >= int(cfg.get("by_words_points", 0)) and hit[1][:2] not in listed


def said_names(e: dict) -> list[tuple[str, str]]:
    """(artist, title) as each reader of the picture gave them."""
    got = [(str(d.get("artist") or ""), str(d.get("title") or ""))
           for d in (*(e.get(k) or {} for k in READS), e)]
    return [g for g in dict.fromkeys(got) if any(g)]


def names_it(e: dict, name: tuple) -> bool:
    """A word of this name was read on the picture. A subscription series puts every record in
    one jacket ("Music Treasures of the World"): the cover alone does not say which it is."""
    from crategoblin.identify import catalog

    def words(*texts) -> set[str]:
        return {w for w in catalog.normalize(" ".join(str(t or "") for t in texts)).split()
                if len(w) > 3 and w not in NO_NAME}

    acts, text = reads(e)
    if not any(e.get(k) for k in READS):  # a row kept from an earlier reading: its name is left
        text = f"{text} {e.get('title') or ''}"
    read = words(*acts, text, *(d.get("label") for d in (e.get(k) or {} for k in READS)))
    have = words(name[2], name[3])
    return not have or any(fuzz.ratio(w, r) >= 80 for w in have for r in read)


def check(photo: Path, names: list[tuple], covers: Covers, cfg: dict) -> tuple | None:
    """(Match, name) whose catalog cover is in the photo, or None. The name read is tried
    alone first: when its cover is there no other is fetched."""
    if not names:
        return None
    side, seen = int(cfg.get("side", 600)), features(photo, int(cfg.get("photo_side", 1024)), cfg)
    if seen is None:
        return None

    def one(n: tuple) -> tuple:
        p = covers.path(n[0], n[1])
        return (match(seen, features(p, side, cfg), cfg) if p else Match(), n)

    first = one(names[0])
    if first[0].points >= int(cfg.get("alone_points", 60)) and sure(first[0], cfg):
        return first
    with ThreadPoolExecutor(int(cfg.get("workers", 4))) as ex:
        found = [first, *ex.map(one, names[1:])]
    hit = choose(found, cfg)
    if hit or not cfg.get("all_pictures") or sure(max(found, key=lambda f: f[0].points)[0], cfg):
        return hit  # settled, or two albums alike: more pictures would not part them

    def rest(f: tuple) -> tuple:
        ms = [f[0], *(match(seen, features(p, side, cfg), cfg) for p in covers.others(*f[1][:2]))]
        return max(ms, key=lambda m: (sure(m, cfg), m.points)), f[1]

    few = found[: int(cfg.get("pictures_names", 10))]
    with ThreadPoolExecutor(2) as ex:  # the image host refuses more at a time
        return choose([*ex.map(rest, few), *found[len(few):]], cfg)


# --- on a finished list -------------------------------------------------------------------
def save(f: Path, what, indent: int = 0) -> None:
    """Written whole or not at all: a page may be reading it."""
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(json.dumps(what, indent=indent))
    tmp.replace(f)


def _rkey(r: dict) -> str:
    return f"{float(r['t']):.1f}"


def ruled(run: Path) -> set[str]:
    """Moments the owner said something about (a verdict, a mark, bought, a favorite): never
    touched. From the app's own database beside the crates, read only, and run/ruled.json."""
    import sqlite3

    out = set()
    try:
        out |= {_rkey(e) for e in json.loads((run / "ruled.json").read_text())}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    db = run.resolve().parents[2] / "jobs.db"
    if db.exists():
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            have = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
            for t in ("ratings", "marks", "bought", "favorites"):
                if t in have:
                    out |= {r[0] for r in con.execute(
                        f"select rkey from {t} where job = ?", (run.resolve().parent.name,))}
        finally:
            con.close()
    return out


def predictions(run: Path) -> dict[str, dict]:
    """crop -> its prediction: the run's own, else a live crate's batches."""
    from crategoblin.identify.ruled import NAMES

    files = [run / n for n in NAMES if (run / n).exists()][:1]
    if not files:
        files = [next((d / n for n in NAMES if (d / n).exists()), None)
                 for d in sorted((run.parent / "live").glob("b[0-9]*"))]
    out: dict[str, dict] = {}
    for f in filter(None, files):
        try:
            out.update({e["crop"]: e for e in json.loads(f.read_text()) if e.get("crop")})
        except (OSError, ValueError):
            continue
    return out


def own_name(con, master_id: str) -> tuple[str, str] | None:
    """An album's own name: it may have been found by a pressing filed under another ("Every
    Picture Tells A Story" is "Rod Stewart" in Argentina)."""
    row = con.execute("SELECT artist, title FROM masters WHERE master_id = ?",
                      (int(master_id),)).fetchone() if con is not None else None
    return (row[0], row[1]) if row and row[1] else None


def doubted(recs: list[dict], keep: set[str]) -> list[dict]:
    """Rows whose name the cover could settle: unsure of the name, or seen and not named."""
    return [r for r in recs if r.get("crop") and r.get("check") and _rkey(r) not in keep
            and not r.get("cover_ok")]


def beside(r: dict, recs: list[dict], seconds: float, views: list[dict] = ()) -> list[tuple]:
    """The sure records seen within `seconds` of this row, the nearest first. `views`: the
    predictions, for the other moments a record was seen at."""
    times: dict[tuple, list[float]] = {}
    for e in views:
        for kind in ("master", "release"):
            if e.get(f"{kind}_id") and e.get("crop") != r.get("crop"):
                times.setdefault((kind, str(e[f"{kind}_id"])), []).extend(
                    float(t) for t in (e["t"], *(e.get("merged_t") or [])))
    by = []
    for x in recs:
        if x is r or x.get("check") or x.get("kind") not in ("master", "release"):
            continue
        seen = [float(x["t"]), *times.get((x["kind"], str(x["id"])), [])]
        by.append((min(abs(t - float(r["t"])) for t in seen), x))
    return [(x["kind"], str(x["id"]), x["artist"], x["title"])
            for far, x in sorted(by, key=lambda b: b[0]) if far <= seconds]


def numbered(con, e: dict, kinds: set[str], cfg: dict) -> tuple | None:
    """The one album of the act that carries the number printed on the cover, when the one
    named never did ("David Lindley and El Rayo-X, 60178" is Win This Record!: the band's name
    was taken for the title)."""
    from crategoblin.identify import catalog

    at = int(e.get("master_id") or 0)
    if not at:
        return None
    text = " ".join([str(e.get("ocr_text") or ""), *(
        str((e.get(k) or {}).get("catalog_number") or "") for k in READS)]).upper()
    nums = {n for w in re.findall(r"[A-Z0-9][A-Z0-9 -]*[0-9]", text)
            for n in (catalog._plain_catno(w), *map(catalog._plain_catno, w.split()))
            if len(re.sub(r"\D", "", n)) >= 3}
    long = {n for n in nums if len(re.sub(r"\D", "", n)) >= int(cfg.get("number_digits", 5))}
    if not long:
        return None
    acts = [e.get("artist"), *reads(e)[0], f"{e.get('artist') or ''} {e.get('title') or ''}"]
    ids = {a[1]: a for act in dict.fromkeys(filter(None, acts))
           for a in albums(con, act, kinds, 200) if a[0] == "master"}
    has = {i: {catalog._plain_catno(c or "") for (c,) in con.execute(
        "SELECT catno FROM releases WHERE master_id = ?", (int(i),))} for i in {*ids, str(at)}}
    if nums & has[str(at)]:
        return None
    hit = [ids[i] for i in ids if long & has[i]]
    return hit[0] if len({catalog.normalize(h[3]) for h in hit}) == 1 else None


def _photos(run: Path, key: tuple, recs: list[dict], preds: dict, t: float) -> list[Path]:
    """The run's pictures of a record, the nearest in time first."""
    seen = {x["crop"]: abs(float(x["t"]) - t) for x in [*preds.values(), *recs] if x.get("crop")
            and key in ((x.get("kind"), str(x.get("id"))), ("master", str(x.get("master_id"))),
                        ("release", str(x.get("release_id"))))}
    return [run / c for c in sorted(seen, key=seen.get) if (run / c).is_file()]


def by_number(con, recs: list[dict], preds: dict, keep: set[str], kinds: set[str], cfg: dict,
              only: list[str] | None) -> list[dict]:
    """The rows, sure ones too, whose printed number is another album's of the act."""
    out = []
    for r in recs:
        e = preds.get(r.get("crop"))
        if (e is None or r.get("kind") != "master" or _rkey(r) in keep or r.get("cover_ok")
                or only and r["crop"] not in only):
            continue
        e = {**e, "artist": r["artist"], "title": r["title"], "master_id": int(r["id"])}
        hit = numbered(con, e, kinds, cfg)
        if hit:
            artist, title = own_name(con, hit[1]) or hit[2:]
            out.append({**e, "artist": artist, "title": title, "master_id": int(hit[1]),
                        "release_id": None, "print_ok": True, "behind": True, "t": r["t"],
                        "row": _rkey(r)})
    return out


def settle(run: Path, con, client, kinds: set[str], cfg: dict, folder: Path,
           fetch: Callable[[str], bytes], log: Callable[[str], None] = print,
           only: list[str] | None = None,
           propose: Callable[[list, str], list[tuple]] | None = None) -> list[dict]:
    """The predictions the cover settled, ready to be priced again: the same name made sure, or
    the right album of the act. Writes run/covercheck.json: what was said of each row. `only`:
    these pictures. `propose`: more albums to compare when none of the first is it, from a
    search that forgives misread words ([cover_check] loose_names)."""
    from crategoblin.identify import catalog, clearer

    recs = json.loads((run / "ranked.json").read_text())
    preds, covers, out, said = predictions(run), Covers(client, folder, cfg, fetch), [], {}
    listed = {(r.get("kind"), str(r.get("id"))) for r in recs if not r.get("check")}
    keep = ruled(run)
    if cfg.get("act_numbers"):
        out = by_number(con, recs, preds, keep, kinds, cfg, only)
    done, left = {e["row"] for e in out}, []
    for r in doubted(recs, keep):
        if _rkey(r) in done:
            continue
        if only and r["crop"] not in only:
            continue
        e = preds.get(r["crop"])
        if not (run / r["crop"]).is_file() or (e is None and not r.get("artist")):
            continue
        e = dict(e or {"crop": r["crop"], "t": r["t"]})  # a row kept from an earlier reading
        if r.get("kind") == "read" and not e.get("artist"):  # read, no album found
            e.update(artist=r.get("artist"), title=r.get("title"))
        if r.get("kind") in ("master", "release"):  # the row's name: the ranking may have set it
            e.update(artist=r["artist"], title=r["title"], master_id=None, release_id=None)
            e[f"{r['kind']}_id"] = int(r["id"])
        near = beside(r, recs, float(cfg.get("second_look_seconds", 0)), preds.values())
        beside_it = {n[:2] for n in near}
        if near and not clearer.unspelled(e):
            near = []  # it says itself what it is: the neighbour's cover stands behind it
        # first without the neighbours and the act as a title: of two entries of one album the
        # closest to what was read wins, and a neighbour put before them would undo that
        names = candidates(con, e, kinds, {**cfg, "act_as_title": False})
        more = [n for n in by_print(con, e, cfg) if n[:2] not in {x[:2] for x in names}]
        hit = check(run / r["crop"], names + more, covers, cfg)
        if hit and hit[1] in more and not stands(hit, listed, cfg):
            hit = None
        only_near: set = set()
        if hit is None and (near or cfg.get("act_as_title")):
            own = candidates(con, e, kinds, cfg)
            names = candidates(con, e, kinds, cfg, near) if near else own
            only_near = {n[:2] for n in near} - {n[:2] for n in own}
            more = [n for n in more if n[:2] not in {x[:2] for x in names}]
            hit = check(run / r["crop"], names + more, covers, cfg)
        if hit is None and propose:
            text = " ".join(str(e.get(k) or "") for k in ("ocr", "ocr_text"))
            tried = {n[:2] for n in names + more} | listed
            wide = [n for n in propose(said_names(e), text) if n[:2] not in tried]
            if r.get("kind") in ("master", "release"):  # only another entry of the title read:
                wide = [n for n in wide if fuzz.token_set_ratio(  # else a record behind is lost
                    catalog.normalize(n[3]), catalog.normalize(r["title"])) >= 85]
            # beside the first ones: a band's logo is on all its albums (The New Christy Minstrels)
            hit = check(run / r["crop"], names + more + wide, covers, cfg) if wide else None
            if hit and (hit[1] not in wide or hit[0].points < int(cfg.get("loose_points", 50))
                        or not half_read(e, hit[1][3])):
                hit = None
            more = wide
        own_title = r.get("kind") in ("master", "release") and any(fuzz.token_set_ratio(
            catalog.normalize(t), catalog.normalize(r["title"])) >= 85
            for k in READS for t in [str((e.get(k) or {}).get("title") or "")] if t
            and catalog.normalize(t) not in catalog.normalize(r["artist"]))  # "Horowitz" is no title
        if hit is None and int(cfg.get("every_album", 0)) and not own_title:
            # only the act can be read: every album of it, not just the most pressed. One the
            # crate has as a sure record is compared, never taken: it stands behind this one
            tried = {n[:2] for n in names}
            every = [n for n in dict.fromkeys(
                n for act in reads(e)[0] for n in albums(
                    con, act, kinds, int(cfg["every_album"]), reads(e)[1], parts=True))
                if n[:2] not in tried]
            hit = check(run / r["crop"], names + every, covers, cfg) if every else None
            if hit and (hit[1] not in every or hit[1][:2] in listed
                        or hit[0].points < int(cfg.get("every_points", 25))
                        or hit[0].reach < float(cfg.get("every_reach", 0.52))):
                hit = None
            more = [n for n in more if n not in every]
        if hit is None and int(cfg.get("pressings", 0)):
            each = pressings(con, e, names, kinds, int(cfg["pressings"]))
            hit = check(run / r["crop"], names + each, covers, cfg) if each else None
            # listed as a sure record: a second look at it when seen seconds apart and clear
            if hit and hit[1] in each and ("master", hit[1][4]) in listed and (
                    ("master", hit[1][4]) not in beside_it
                    or hit[0].points < int(cfg.get("alone_points", 60))):
                hit = None
            if hit and (hit[1] not in each
                        or hit[0].points < int(cfg.get("pressing_points", 40))
                        or hit[0].reach < float(cfg.get("pressing_reach", 0.52))):
                hit = None
            if hit:
                hit = (hit[0], ("master", hit[1][4], *hit[1][2:4]))
        if hit is None and names and names[0][:2] == (r.get("kind"), str(r.get("id"))):
            own = few(run / r["crop"], names, covers.dir, cfg)
            hit = (own, names[0]) if own else None
        if hit is None and float(cfg.get("again_share", 0)) and not own_title:
            left.append((r, e))
        said[_rkey(r)] = None
        if hit is None or (hit[1] in more and not stands(hit, listed, cfg)):
            continue
        m, (kind, rid, artist, title) = hit
        if (kind, rid) in only_near:
            if m.reach < float(cfg.get("second_look_reach", 0.47)):
                continue  # the record beside it stands behind this one
            if m.points < int(cfg.get("alone_points", 60)):  # few points: two albums of one act
                by = [p for p in _photos(run, (kind, rid), recs, preds, float(r["t"]))
                      if p.name != r["crop"]]
                if not any(same_copy(run / r["crop"], p, covers.path(kind, rid), cfg)
                           for p in by[:3]):
                    continue
        same = (r.get("kind"), str(r.get("id"))) == (kind, rid)
        if not same and not names_it(e, hit[1]):
            continue
        if kind == "master" and not same:
            artist, title = own_name(con, rid) or (artist, title)
        said[_rkey(r)] = {"kind": kind, "id": rid, "points": m.points, "same": same}
        e.update(artist=artist, title=title, master_id=None, release_id=None, cover_ok=m.points,
                 t=r["t"], row=_rkey(r))
        e[f"{kind}_id"] = int(rid)
        e.pop("unnamed", None)
        out.append(e)
    # the act was read, no title: the same record as a sure one seen seconds apart? Last, so the
    # rows just made sure count too
    now = {e["row"]: {"check": False, "kind": k, "id": str(e[f"{k}_id"]), "artist": e["artist"],
                      "title": e["title"]}
           for e in out for k in ["master" if e.get("master_id") else "release"]}
    recs = [{**r, **now.get(_rkey(r), {})} for r in recs] if left else recs
    for r, e in left:
        acts = [a for a in map(catalog.normalize, reads(e)[0]) if a]
        for n in beside(r, recs, float(cfg.get("again_seconds", 5)), preds.values()):
            theirs = next((p for p in _photos(run, n[:2], recs, preds, float(r["t"]))
                           if p.name != r["crop"]), None)
            flat = covers.path(*n[:2]) if theirs and any(fuzz.token_set_ratio(
                a, catalog.normalize(n[2])) >= 85 for a in acts) else None
            if flat and looked_again(run / r["crop"], theirs, flat, cfg):
                said[_rkey(r)] = {"kind": n[0], "id": n[1], "points": 0, "same": False}
                e.update(artist=n[2], title=n[3], master_id=None, release_id=None, t=r["t"],
                         row=_rkey(r))
                e[f"{n[0]}_id"] = int(n[1])
                e.pop("unnamed", None)
                out.append(e)
                break
    save(run / FILE, said)
    n = sum(bool(x and x["same"]) for x in said.values())
    log(f"covers compared for {len(said)} unsure records: {n} names confirmed, "
        f"{len(out) - n - len(done)} albums found by their cover, {len(done)} by the number on it")
    return out


def remember(run: Path, settled: list[dict]) -> None:
    """The settled names in the run's own predictions, so a later pricing keeps them."""
    from crategoblin.identify.ruled import NAMES

    f = next((run / n for n in NAMES if (run / n).exists()), None)
    if f is None:  # a live crate: its rows are the record
        return
    keep = ruled(run)
    new = {e["crop"]: {k: v for k, v in e.items() if k != "row"} for e in settled
           if e["row"] not in keep}
    preds = [{**new[e["crop"]], "t": e["t"]} if e.get("crop") in new else e
             for e in json.loads(f.read_text())]
    save(f, preds, 1)


def put_back(run: Path, priced: list[dict], settled: list[dict]) -> int:
    """The priced rows in place of the unsure ones they settle; how many went in. The list is
    read again first (the owner may have answered meanwhile: such a row stays as it is). A
    record the list already has as a sure row is not listed twice (one read again from under a
    cover that stands behind, identify/behind.py: only when seen within [behind] join seconds)."""
    from crategoblin.web.live import order_key

    f = run / "ranked.json"
    recs, keep = json.loads(f.read_text()), ruled(run)
    rows = {(r.get("kind"), str(r.get("id"))): r for r in priced}
    n, behind = 0, []
    for e in settled:
        kind = "master" if e.get("master_id") else "release"
        key = (kind, str(e[f"{kind}_id"]))
        at = next((i for i, r in enumerate(recs) if _rkey(r) == e["row"]
                   and r.get("crop") == e["crop"] and (r.get("check") or e.get("behind"))), None)
        if at is None or key not in rows or e["row"] in keep:
            continue
        if isinstance(e.get("behind"), str):  # named; True only lets a sure row be corrected
            behind.append(dict(recs[at]))
        twin = next((r for i, r in enumerate(recs) if i != at and not r.get("check")
                     and (r.get("kind"), str(r.get("id"))) == key
                     and ("join" not in e or abs(r["t"] - recs[at]["t"]) <= e["join"])), None)
        if twin is not None:
            twin["sightings"] = int(twin.get("sightings") or 1) + int(
                recs[at].get("sightings") or 1)
            recs.pop(at)
        else:
            shop = {k: v for k, v in recs[at].items() if k.startswith("store_") and v}
            recs[at] = {**rows[key], **shop, "t": recs[at]["t"], "crop": recs[at]["crop"],
                        **{k: e[k] for k in ("cover_ok", "print_ok") if k in e}}
            if "join" in e and not recs[at].get("check"):  # its own unsure second view, now known
                now = recs[at]
                for x in [x for x in recs if x is not now and x.get("check")
                          and (x.get("kind"), str(x.get("id"))) == key and _rkey(x) not in keep
                          and abs(x["t"] - now["t"]) <= e["join"]]:
                    now["sightings"] = int(now.get("sightings") or 1) + int(x.get("sightings") or 1)
                    recs.remove(x)
        n += 1
    stand_apart(run, recs, behind)
    save(f, sorted(recs, key=order_key), 1)
    return n


def stand_apart(run: Path, recs: list[dict], behind: list[dict]) -> None:
    """A record that stands behind the one looked at was seen too: when its picture goes to the
    one in front and the list has it nowhere else, it gets a row of its own, a tenth of a second
    on, with the same picture under another name (Ruben & The Jets and Tarkus, crate 8, were
    only ever seen at the back). The shop's note in the picture is the front record's."""
    import shutil

    def same(r: dict) -> tuple:
        return tuple(str(r.get(k) or "") for k in ("kind", "id", "master_id", "release_id"))

    for old in sorted(behind, key=lambda r: float(r["t"])):
        if any(same(r) == same(old) for r in recs):
            continue
        taken, t = {_rkey(r) for r in recs}, float(old["t"])
        while f"{t:.1f}" in taken:
            t += 0.1
        crop = old["crop"]
        if (run / crop).is_file():
            crop = "behind_" + crop
            shutil.copyfile(run / old["crop"], run / crop)
        recs.append({**{k: v for k, v in old.items() if not k.startswith("store_")},
                     "t": round(t, 2), "crop": crop})
