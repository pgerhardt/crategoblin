"""Two copies of one record stay two records: each has the shop's own note (pmg's crate 2: two
Mason Proffit albums side by side, $5 "VG, scuffs inside" and $10 "VG+/NM-", were joined as two
looks at one).

A note's price is no way to tell: on nine crates the two prices of a row were always the
neighbour's sticker. The note itself is: every view is laid flat on the catalog cover, where a
note has a colour and a place. Two views show two copies when each has a note that the other,
with that very spot in plain view, has not, and the notes differ in colour or stand far apart
(a sleeve slips: the same note moves a little). docs/notes-2026-12-17.md.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

SIDE = 500  # the flat cover, px
GRADES = r"(?:M|NM|EX|VG|G|F|P)[+-]?"


class Note(NamedTuple):
    fill: float  # how much of its rectangle it fills
    size: float  # share of the cover
    x: float
    y: float
    a: float     # its colour (Lab)
    b: float


class View(NamedTuple):
    crop: str
    flat: object
    seen: object    # which part of the flat cover the photo shows
    back: object    # flat cover -> photo
    notes: list


def _lab(im):
    import cv2

    return cv2.cvtColor(cv2.GaussianBlur(im, (0, 0), 3), cv2.COLOR_BGR2LAB).astype(float)


def _far(p, q):
    import numpy as np

    return np.hypot(p[..., 1] - q[..., 1], p[..., 2] - q[..., 2])


def notes_on(flat, seen, cover, cfg: dict) -> list[Note]:
    """The even, upright patches of one strong colour that the catalog cover has not."""
    import cv2
    import numpy as np

    hsv = cv2.cvtColor(cv2.GaussianBlur(flat, (0, 0), 3), cv2.COLOR_BGR2HSV)
    lab = _lab(flat)
    strong = (hsv[..., 1] > 55) & (hsv[..., 2] > 110) & (_far(lab, _lab(cover)) > 18) & seen
    kernel, found = np.ones((9, 9), np.uint8), []
    for hue in range(0, 180, 10):
        m = (((hsv[..., 0].astype(int) - hue) % 180 < 24) & strong).astype(np.uint8)
        m = cv2.morphologyEx(cv2.morphologyEx(m, cv2.MORPH_CLOSE, kernel), cv2.MORPH_OPEN, kernel)
        n, which, stats, _ = cv2.connectedComponentsWithStats(m)
        for i in range(1, n):
            size = stats[i, 4] / SIDE ** 2
            if not cfg.get("copy_note_min", 0.012) <= size <= cfg.get("copy_note_max", 0.045):
                continue
            at = which == i
            (x, y), (w, h), _ = cv2.minAreaRect(np.argwhere(at)[:, ::-1].astype(np.float32))
            fill = float(stats[i, 4] / max(1.0, w * h))
            if fill >= cfg.get("copy_note_fill", 0.85) and max(w, h) <= 2.6 * max(1.0, min(w, h)):
                found.append(Note(fill, float(size), x / SIDE, y / SIDE,
                                  float(np.median(lab[..., 1][at])), float(np.median(lab[..., 2][at]))))
    keep: list[Note] = []
    for n in sorted(found, key=lambda n: -n.fill * n.size ** 0.3):
        if all(abs(n.x - k.x) + abs(n.y - k.y) > 0.08 for k in keep):
            keep.append(n)
    return keep


def view(picture: Path, cover_file: Path, ccfg: dict, cfg: dict) -> View | None:
    """A picture laid flat on the catalog cover; None when the cover is not found in it."""
    import cv2
    import numpy as np

    from crategoblin.identify import covercheck as cc

    photo, cover = cc.features(picture, int(ccfg.get("photo_side", 1024)), ccfg), cc.features(
        cover_file, int(ccfg.get("side", 600)), ccfg)
    fit = cc._fit(photo, cover, ccfg)
    if fit is None or cc._count(fit[2], fit[3]) < cfg.get("copy_match", 15):
        return None
    im, (ph, pw), (ch, cw) = cv2.imread(str(picture)), photo[2], cover[2]
    h, w = im.shape[:2]
    back = np.diag([w / pw, h / ph, 1]) @ fit[0] @ np.diag([cw / SIDE, ch / SIDE, 1])
    how = cv2.WARP_INVERSE_MAP
    flat = cv2.warpPerspective(im, back, (SIDE, SIDE), flags=cv2.INTER_AREA | how)
    seen = cv2.warpPerspective(np.full((h, w), 255, np.uint8), back, (SIDE, SIDE),
                               flags=cv2.INTER_NEAREST | how) > 0
    own = cv2.resize(cv2.imread(str(cover_file)), (SIDE, SIDE), interpolation=cv2.INTER_AREA)
    return View(picture.name, flat, seen, back, notes_on(flat, seen, own, cfg))


def bare(v: View, cover, n: Note, cfg: dict) -> bool:
    """The note's place is in view there, and shows the cover itself."""
    import numpy as np

    r = int(n.size ** 0.5 * SIDE * 0.3)
    x, y = int(n.x * SIDE), int(n.y * SIDE)
    at = slice(max(0, y - r), y + r), slice(max(0, x - r), x + r)
    if v.seen[at].size < 2 * r * r or v.seen[at].mean() < 0.97:
        return False
    here, own, off = _lab(v.flat)[at], _lab(cover)[at], cfg.get("copy_colour", 22)
    return float(np.median(np.hypot(here[..., 1] - n.a, here[..., 2] - n.b))) > off > float(
        np.median(_far(here, own)))


def two(a: View, b: View, cover, cfg: dict) -> bool:
    """Whether two views show two copies."""
    mine = [n for n in a.notes if bare(b, cover, n, cfg)]
    theirs = [n for n in b.notes if bare(a, cover, n, cfg)]
    return any(((m.a - t.a) ** 2 + (m.b - t.b) ** 2) ** 0.5 > cfg.get("copy_colour", 22)
               or abs(m.x - t.x) + abs(m.y - t.y) > cfg.get("copy_far", 0.3)
               for m in mine for t in theirs)


def groups(views: list[View], cover, cfg: dict) -> list[list[View]]:
    """The views by copy, in the order seen. A view that fits both goes with the one before it:
    a copy is leafed past once."""
    out: list[list[View]] = []
    for v in views:
        fits = [g for g in out if not any(two(v, o, cover, cfg) for o in g)]
        if fits:
            fits[-1].append(v)
        else:
            out.append([v])
    return out


def read(ask: Callable[[Path, str], str], picture: Path, v: View, n: Note,
         cfg: dict) -> tuple[float | None, str, list[float]]:
    """(price, grade as written, where the note is in shares of the picture): the first two
    only when two close looks say the same."""
    import re
    import tempfile

    import cv2
    import numpy as np

    from crategoblin.identify.storenote import _dollars
    from crategoblin.identify.vlm import parse_json

    q = ("This is a close-up of a handwritten sticky note a record shop put on a record. Answer "
         'JSON only: {"price": "exactly as written, with its dollar sign", "grade": "the condition '
         'exactly as written, such as VG+ or VG+/NM-"}. Empty for what you cannot read. Do not '
         "guess.")
    half, im, said = n.size ** 0.5 * SIDE * 0.75, cv2.imread(str(picture)), []
    x, y = n.x * SIDE, n.y * SIDE
    box = cv2.perspectiveTransform(np.float32([[[x - half, y - half], [x + half, y - half],
                                                [x + half, y + half], [x - half, y + half]]]), v.back)[0]
    with tempfile.TemporaryDirectory() as tmp:
        for k, more in ((4, 0), (3, 25)):
            x0, y0 = (max(0, int(c) - more) for c in box.min(0))
            x1, y1 = (int(c) + more for c in box.max(0))
            f = Path(tmp) / f"{k}.jpg"
            cv2.imwrite(str(f), cv2.resize(im[y0:y1, x0:x1], None, fx=k, fy=k,
                                           interpolation=cv2.INTER_CUBIC))
            got = parse_json(ask(f, q))
            got = got if isinstance(got, dict) else {}
            # the words beside it are misread too often, the same way twice ("on side" for
            # "scuffs inside"): the grade alone
            m = re.match(rf"({GRADES}(?:\s?/\s?{GRADES})?)\s*(?:\(.*)?$",
                         str(got.get("grade") or "").strip(), re.IGNORECASE)
            said.append((_dollars(got.get("price"), cfg),
                         re.sub(r"\s", "", m[1]).upper() if m else ""))
    (p, g), (p2, g2) = said
    h, w = im.shape[:2]
    at = [round(float(c), 4) for c in (*(box.min(0) / (w, h)), *(box.max(0) / (w, h)))]
    return p if p == p2 else None, g if g == g2 else "", at


def pictures(run: Path, r: dict, preds: list[dict]) -> list[str]:
    """Every picture of a row's record, in the order filmed: the views that named it and the
    ones merged into them."""
    from crategoblin.identify.storenote import _same

    at: dict[str, str] = {}
    for p in sorted(run.glob("crop_*.jpg")):
        at.setdefault(p.stem.rsplit("_", 1)[-1], p.name)
    out = {r["crop"]} if r.get("crop") else set()
    for e in preds:
        if _same(e, r):
            out |= {e.get("crop"), *(at.get(f"{float(t):06.1f}s") for t in e.get("merged_t") or [])}
    return sorted((c for c in out if c and (run / c).is_file()), key=lambda c: c.rsplit("_", 1)[-1])


def split(run: Path, rows: list[dict], preds: list[dict], found: dict, cover_of: Callable, ccfg: dict,
          cfg: dict, ask: Callable[[Path, str], str] | None = None,
          keep: set[str] = frozenset()) -> int:
    """Rows that stand for two copies become two: the second right behind the first, with the
    picture, the price and the grade of its own note. r["views"] says which pictures are whose.
    `found` (run/storenotes.json) gets the notes read. What the owner ruled on (`keep`) stays. How many rows were added."""
    import cv2

    added = 0
    for r in list(rows):
        key = f"{float(r['t']):.1f}"
        if r.get("check") or r.get("views") or key in keep or r.get("kind") not in ("master", "release"):
            continue
        crops = pictures(run, r, preds)
        f = cover_of(r["kind"], str(r["id"])) if len(crops) > 1 else None
        if not f:
            continue
        seen = [v for c in crops if (v := view(run / c, f, ccfg, cfg))]
        if sum(bool(v.notes) for v in seen) < 2:
            continue
        own = cv2.resize(cv2.imread(str(f)), (SIDE, SIDE), interpolation=cv2.INTER_AREA)
        apart = groups(seen, own, cfg)
        if len(apart) < 2:
            continue
        first = next((g for g in apart if r["crop"] in [v.crop for v in g]), apart[0])
        for g in [first, *(g for g in apart if g is not first)]:
            x = r if g is first else {**r, "copy_of": key}
            best = max((v for v in g if v.notes), key=lambda v: v.notes[0].size)
            price, grade, at = (read(ask, run / best.crop, best, best.notes[0], cfg) if ask
                                else (None, "", []))
            if price and not ((found.get(best.crop) or {}).get("box")
                              and found[best.crop]["price"] == price):
                found[best.crop] = {"price": price, "notes": [], "box": at}  # its picture
            x.update(views=[v.crop for v in g], sightings=len(g), store_price=price,
                     store_unread=price is None, store_crop=best.crop if price else "",
                     store_notes=[{"note": grade, "sure": True}] if grade else [])
            if g is not first:
                taken = {f"{float(o['t']):.1f}" for o in rows}
                t = float(best.crop.rsplit("_", 1)[-1][:-5])
                while f"{t:.1f}" in taken:
                    t += 0.1
                x.update(t=round(t, 2), crop=best.crop)
                rows.insert(rows.index(r) + 1, x)
                added += 1
    return added
