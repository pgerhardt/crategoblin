"""What the store says about its copy: the price, and notes such as Sealed, Promo or UK
import, on a sticker or a sticky note (pmg, 2026-12-15: "All these records were sleeved and
had metadata post it notes with valuable info like sealed or promo or uk import").

A kind of its own, apart from what an owner wrote on a cover (handwriting.py) or on a label
(onlabel.py), and never used to name a record.

The notes are small and handwritten, so the picture is read again enlarged: once whole and
once in two halves. A price needs its dollar sign, and two different prices on one picture
(the record behind shows its note too) give none: a missed price is better than a wrong one.
A note word is sure only beside a price or a grade, as shops write them; else it is
"possible", for a cover can say PROMO or MONO in print. Measured on Basement Books:
docs/store-notes-2026-12-15.md.
"""
from __future__ import annotations

import itertools
import json
import os
import re
import tempfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PRICE = re.compile(r"(?:^|[\s\-—–~/])\$\s?(\d{1,3})(?:\.(\d\d))?$")
GRADE = re.compile(r"(?<![a-z])(?:vg\s?\+|vg\+?\s?/\s?nm|nm\s?-|vg\s?/\s?vg)", re.IGNORECASE)
_LAND = {"uk": "UK", "u.k.": "UK", "british": "UK", "german": "Germany", "japanese": "Japan",
         "japan": "Japan", "french": "France", "italian": "Italy", "dutch": "Netherlands",
         "canadian": "Canada"}
IMPORT = re.compile(r"\b(" + "|".join(re.escape(k) for k in _LAND)
                    + r")\s*(import|pressing)\b", re.IGNORECASE)
ALONE = re.compile(r"(?:still\s+)?sealed$", re.IGNORECASE)  # a note of its own
FILE = "storenotes.json"
WORDS = (("Sealed", re.compile(r"\bsealed\b", re.IGNORECASE)),
         ("Promo", re.compile(r"\bpromo(?:tional)?(?:\s+copy)?\b", re.IGNORECASE)),
         ("Reissue", re.compile(r"\bre-?(?:issue|release)\b", re.IGNORECASE)),
         ("First press", re.compile(r"\b(?:1st|first)\s+press(?:ing)?\b", re.IGNORECASE)),
         ("180g", re.compile(r"\b180\s?(?:g|gr|gram)\b", re.IGNORECASE)),
         ("In original shrink", re.compile(r"\bin\s+orig(?:inal)?[.,]?\s*shrink", re.IGNORECASE)),
         ("Poster", re.compile(r"\bw/\s?poster\b", re.IGNORECASE)))


def look(read: Callable[[Path], list[dict]], picture: Path, cfg: dict) -> list[dict]:
    """The text lines of one picture read enlarged, boxes in fractions of the whole."""
    import cv2

    im = cv2.imread(str(picture))
    if im is None:
        return []
    h, w = im.shape[:2]
    y0, y1 = int(cfg.get("top", 0.15) * h), int(cfg.get("bottom", 0.85) * h)
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        for n, (x0, x1, k) in enumerate(((0.0, 1.0, 2), (0.0, 0.6, 3), (0.4, 1.0, 3))):
            a, b = int(x0 * w), int(x1 * w)
            part = cv2.resize(im[y0:y1, a:b], None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
            f = Path(tmp) / f"{n}.jpg"
            cv2.imwrite(str(f), part, [cv2.IMWRITE_JPEG_QUALITY, 95])
            for ln in read(f):
                q = ln["box"]
                out.append({"text": ln["text"].strip(), "conf": ln["conf"], "look": n,
                            "box": [(a + q[0] * (b - a)) / w, (y0 + q[1] * (y1 - y0)) / h,
                                    (a + q[2] * (b - a)) / w, (y0 + q[3] * (y1 - y0)) / h]})
    return out


def price_of(lines: list[dict], cfg: dict) -> float | None:
    """The one price on the picture, or None."""
    seen: dict[float, set[int]] = {}
    for ln in lines:
        m = PRICE.search(ln["text"])
        if m and ln["conf"] >= cfg.get("price_min_conf", 0.7):
            seen.setdefault(int(m[1]) + int(m[2] or 0) / 100, set()).add(ln["look"])
    if len(seen) != 1:
        return None
    price, looks = seen.popitem()
    if price == 1 and any(PRICE.search(ln["text"]) and ln["box"][2] >= cfg.get("cut_at", 0.985)
                          for ln in lines):
        return None  # "$12" with the picture's side through it
    if price >= cfg.get("price_twice_from", 100) and len(looks) < 2:
        return None  # "$16" and the edge of the note read "$160" in one look of three
    return price if 0 < price <= cfg.get("max_price", 300) else None


def two_prices(lines: list[dict], cfg: dict) -> bool:
    """The record behind shows its price too: nobody can say here which is whose."""
    return len({m.group(0).strip(" -—–~/") for ln in lines if (m := PRICE.search(ln["text"]))
                and ln["conf"] >= cfg.get("price_min_conf", 0.7)}) > 1


ASK = (
    "This photo shows records in a shop. Look at the upright record cover at the front. A shop "
    "may have put a sticker or a small handwritten sticky note on it with its price. Read the "
    'price on that note. Answer JSON only: {"price": "the price exactly as written, with its '
    'dollar sign, or empty when there is no note or you cannot read the price"}. Do not guess.')
BOX = (
    "This photo shows records in a shop. Find the price, a number with a dollar sign, on the "
    "sticker or handwritten sticky note of the upright record cover at the front. Answer JSON "
    'only: {"price": "as written", "box": [x1, y1, x2, y2]} with the box tight around the price '
    "itself, in 0-1000 coordinates. Empty price when there is none. Do not guess.")
CLOSE = (
    "This is a close-up of a price sticker or a handwritten note on a record in a shop. Read the "
    'price on it. Answer JSON only: {"price": "exactly as written, with its dollar sign, or empty '
    'when you cannot read every digit"}. Do not guess.')
KNOWN = (
    "This photo shows records in a shop. A sticker or handwritten sticky note on one of them says "
    '{price}. Answer JSON only: {{"price": "as written", "box": [x1, y1, x2, y2]}} with the box '
    "tight around that price itself, in 0-1000 coordinates. Empty price when {price} is not on the "
    "picture. Do not guess.")
PRESSED = (
    "This is a close-up of a handwritten sticky note or sticker that a record shop put on a "
    "record. Does the note say which pressing the record is, with words such as \"UK pressing\", "
    '"Pinckneyville pressing", "Canadian import" or "1st press"? Answer JSON only: {"pressing": '
    '"those words exactly as written on the note, or empty when the note has none or you cannot '
    'read them"}. Do not guess.')
PARTS = ((0.0, 1.0, 0.38, 0.85), (0.3, 1.0, 0.4, 0.8))  # x0, x1, y0, y1: the notes' place
NEAR = ((80, 40), (45, 26))  # half the width and height of the two looks at the price alone, px
PLANT = re.compile(r"^([A-Za-z][A-Za-z .]{3,24}?)\s+press(?:ing)?$", re.IGNORECASE)


def _dollars(said: object, cfg: dict) -> float | None:
    m = PRICE.fullmatch(str(said or "").strip())
    price = int(m[1]) + int(m[2] or 0) / 100 if m else 0
    return price if 0 < price <= cfg.get("max_price", 300) else None


class Closer:
    """The vision model's closer looks at one picture. A price stands when two wide looks say
    the same, the price can be pointed at, and two looks at that spot alone say it again; a
    note cut off by the picture's edge shows half a number and gives none (Basement Books: 14
    of the 16 wrong readings go this way, docs/store-notes-2026-12-15.md)."""

    def __init__(self, ask: Callable[[Path, str], str], picture: Path, cfg: dict, tmp: Path):
        import cv2

        self.ask, self.cfg, self.tmp, self.n = ask, cfg, tmp, 0
        self.im = cv2.imread(str(picture))

    def look(self, x0: float, x1: float, y0: float, y1: float, scale: float, q: str) -> dict:
        import cv2

        from crategoblin.identify.vlm import parse_json

        h, w = self.im.shape[:2]
        part = self.im[max(0, int(y0)):min(h, int(y1)), max(0, int(x0)):min(w, int(x1))]
        if not part.size:
            return {}
        self.n += 1
        f = self.tmp / f"{self.n}.jpg"
        cv2.imwrite(str(f), cv2.resize(part, None, fx=scale, fy=scale,
                                       interpolation=cv2.INTER_CUBIC),
                    [cv2.IMWRITE_JPEG_QUALITY, 95])
        got = parse_json(self.ask(f, q))
        return got if isinstance(got, dict) else {}

    def price(self) -> tuple[float | None, list[float] | None]:
        """(the price or None, its box in pixels or None)."""
        h, w = self.im.shape[:2]
        k, said = self.cfg.get("ask_scale", 2.2), None
        for n, (x0, x1, y0, y1) in enumerate(PARTS):
            now = _dollars(self.look(x0 * w, x1 * w, y0 * h, y1 * h, k, ASK).get("price"), self.cfg)
            if now is None or (n and now != said):
                return None, None
            said = now
        x0, x1, y0, y1 = PARTS[0]
        got = self.look(0, w, y0 * h, y1 * h, k, BOX)
        try:
            a, b, c, d = (float(v) for v in got.get("box") or [])
        except (TypeError, ValueError):
            return None, None
        edge = self.cfg.get("ask_edge", 0.015) * 1000
        box = [a / 1000 * w, y0 * h + b / 1000 * (y1 - y0) * h,
               c / 1000 * w, y0 * h + d / 1000 * (y1 - y0) * h]
        if _dollars(got.get("price"), self.cfg) != said or a <= edge or c >= 1000 - edge:
            return None, None
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        for rx, ry in NEAR:
            near = self.look(cx - rx, cx + rx, cy - ry, cy + ry, 5, CLOSE)
            if _dollars(near.get("price"), self.cfg) != said:
                return None, box
        return said, box

    def find(self, price: float) -> list[float] | None:
        """Where a price known already (one put right by hand) stands, in shares of the picture:
        pointed at by the wide look, and read again by both close ones."""
        h, w = self.im.shape[:2]
        for x0, x1, y0, y1 in PARTS:
            got = self.look(x0 * w, x1 * w, y0 * h, y1 * h, self.cfg.get("ask_scale", 2.2),
                            KNOWN.format(price=money(price)))
            try:
                a, b, c, d = (float(v) / 1000 for v in got.get("box") or [])
            except (TypeError, ValueError):
                continue
            if _dollars(got.get("price"), self.cfg) != price:
                continue
            box = [x0 + a * (x1 - x0), y0 + b * (y1 - y0), x0 + c * (x1 - x0), y0 + d * (y1 - y0)]
            cx, cy = (box[0] + box[2]) / 2 * w, (box[1] + box[3]) / 2 * h
            if all(_dollars(self.look(cx - rx, cx + rx, cy - ry, cy + ry, 5, CLOSE).get("price"),
                            self.cfg) == price for rx, ry in NEAR):
                return box
        return None

    def pressing(self, box: list[float]) -> dict | None:
        """The pressing the note names, as a note: a country's, or a plant's, which counts
        only once a Discogs entry of the album names that plant too (price/pressing.noted)."""
        said = str(self.look(box[0] - 130, box[2] + 45, box[1] - 110, box[3] + 20, 4,
                             PRESSED).get("pressing") or "").strip()
        m = IMPORT.search(said)
        if m:
            return _import(m)
        m = PLANT.match(said)
        if not m or m[1].split()[0].lower() in ("first", "second", "third", "stereo", "mono",
                                                "original", "early", "late", "limited", "new"):
            return None
        return {"note": f"{m[1].title()} pressing", "sure": False, "plant": m[1]}


def _import(m: re.Match, sure: bool = True) -> dict:
    land = _LAND[m[1].lower()]
    return {"note": f"{land} import" if land == "UK" else f"Import, {land}", "sure": sure,
            "country": land}


def closer(ask: Callable[[Path, str], str], picture: Path, lines: list[dict], price: float | None,
           cfg: dict) -> tuple[float | None, list[dict], list[float], list[float] | None]:
    """(price, notes, height of the price on the picture, its box in shares of the picture) with
    the model's help: the price where the text reader has none, and the pressing on the note."""
    at, where = (price_at(lines), box_of(lines, price)) if price is not None else ([], None)
    with tempfile.TemporaryDirectory() as tmp:
        c = Closer(ask, picture, cfg, Path(tmp))
        if c.im is None:
            return price, [], at, where
        h, w = c.im.shape[:2]
        try:
            if price is None:
                price, box = c.price()
                if box and price is not None:
                    at = [(box[1] + box[3]) / 2 / h]
                    where = [box[0] / w, box[1] / h, box[2] / w, box[3] / h]
            else:
                q = next(ln["box"] for ln in lines if PRICE.search(ln["text"]))
                box = [q[0] * w, q[1] * h, q[2] * w, q[3] * h]
            note = c.pressing(box) if box else None
        except OSError:  # the model is away: what the text reader has stands
            return price, [], at, where
    return price, [note] if note else [], at, where


def price_at(lines: list[dict]) -> list[float]:
    """How far down the picture the price stands, as shares of its height."""
    return [(ln["box"][1] + ln["box"][3]) / 2 for ln in lines if PRICE.search(ln["text"])]


def box_of(lines: list[dict], price: float | None) -> list[float] | None:
    """Where on the picture this price was read best, in shares of its width and height."""
    said = [ln for ln in lines if (m := PRICE.search(ln["text"]))
            and int(m[1]) + int(m[2] or 0) / 100 == price]
    return list(max(said, key=lambda ln: ln["conf"])["box"]) if said else None


def beside(lines: list[dict], at: list[float]) -> list[list]:
    """[[text, how far above or below the price]], each text once, the nearest first."""
    near: dict[str, float] = {}
    for ln in lines:
        far = round(min(abs((ln["box"][1] + ln["box"][3]) / 2 - y) for y in at), 3)
        if "$" not in ln["text"] and far < near.get(ln["text"], 9):
            near[ln["text"]] = far
    return [[t, d] for t, d in sorted(near.items(), key=lambda kv: kv[1])]


def _says(word: str, text: str, alike: float = 80) -> bool:
    """Whether a name's word stands in a line, also one read without its spaces
    ("JETHROTULL") or a letter or two wrong ("SPMFIRE"). A short word must stand alone: Paul
    is not in PAULA."""
    from rapidfuzz import fuzz

    from crategoblin.web.fixes import words

    seen = words(text)
    if len(word) < 5:
        return word in seen
    run = "".join(seen)
    return word in run or any(fuzz.ratio(word, t) >= alike for t in (*seen, run)) or (
        len(run) >= len(word) - 1 and fuzz.partial_ratio(word, run) >= alike)


def _name(*parts: str) -> list[str]:
    from crategoblin.web.fixes import SMALL, words

    return [w for w in words(" ".join(parts)) if w not in SMALL and (len(w) > 1 or w.isdigit())]


def not_its_own(note: dict, artist: str, title: str, others: list[tuple[str, str]]) -> bool:
    """Whether a price belongs to the record behind (or leaning in front): this record's name was
    read on the picture but nowhere near the price's height, and another record of the crate is
    named in full right beside it. One without the other is not enough: a title stands at the
    top of a cover and its own note well below (docs/whose-price-2026-12-16.md)."""
    lines = note.get("beside") or []
    act, name = _name(artist), _name(title)
    far = [d for t, d in lines if any(_says(w, t) for w in (*act, *name))]
    if not far or min(far) <= note["reach"]:
        return False
    by = [t for t, d in lines if d <= note["near"]]
    for a, t in others:
        a, t = _name(a), _name(t)
        if set(a) & set(act) or set(t) & set(name):
            continue
        if any(sum(map(len, ws)) >= 5 and all(any(_says(w, x) for x in by) for w in ws)
               for ws in (a, t)):
            return True
    return False


def whole_dollars(prices: dict[str, float | None], cfg: dict) -> dict[str, float | None]:
    """An odd-cents price ($3.98, printed or left by some shop decades ago) counts only in a
    crate priced that way: at least `cents_min` of them, and no fewer than the whole ones."""
    odd = [c for c, p in prices.items() if p is not None and p != int(p)]
    whole = sum(p is not None for p in prices.values()) - len(odd)
    if len(odd) >= max(cfg.get("cents_min", 4), whole):
        return prices
    return {c: None if c in odd else p for c, p in prices.items()}


def unread(lines: list[dict]) -> bool:
    """A shop's note is there (a grade, or a dollar sign) though no price came off it."""
    return any("$" in ln["text"] or GRADE.search(ln["text"]) for ln in lines)


def _near(a: dict, b: dict, reach: float) -> bool:
    """Two lines on one note: not further apart than `reach` of the picture each way."""
    p, q = a["box"], b["box"]
    return (max(p[0], q[0]) - min(p[2], q[2]) <= reach
            and max(p[1], q[1]) - min(p[3], q[3]) <= reach)


def notes_of(lines: list[dict], cfg: dict) -> list[dict]:
    """[{"note": "UK import", "country": "UK", "sure": True}], in the order of WORDS."""
    least, reach = cfg.get("note_min_conf", 0.85), cfg.get("note_reach", 0.08)
    lines = [ln for ln in lines if ln["conf"] >= least]
    shop = [ln for ln in lines if PRICE.search(ln["text"]) or GRADE.search(ln["text"])]
    found: dict[str, dict] = {}

    def add(note: str, at: dict, **more) -> None:
        sure = any(_near(at, s, reach) for s in shop) or bool(ALONE.match(at["text"]))
        old = found.get(note)
        found[note] = {"note": note, "sure": sure or bool(old and old["sure"]), **more}

    for ln in lines:
        for note, words in WORDS:
            if words.search(ln["text"]):
                add(note, ln)
        # "GERMAN" over "IMPORT": two lines of one note, read in the same look
        below = [m["text"] for m in lines if m["look"] == ln["look"] and m is not ln
                 and m["box"][1] >= ln["box"][1] and _near(ln, m, reach / 4)]
        for text in (ln["text"], *(f"{ln['text']} {t}" for t in below)):
            m = IMPORT.search(re.sub(r"(?i)uk(?=import|press)", "UK ", text))
            if m:
                add(_import(m)["note"], ln, country=_LAND[m[1].lower()])
    order = [n for n, _ in WORDS]
    return sorted(found.values(), key=lambda f: order.index(f["note"]) if f["note"] in order
                  else -1)


def read_run(run: Path, crops: list[str], read: Callable[[Path], list[dict]], cfg: dict,
             ask: Callable[[Path, str], str] | None = None) -> dict:
    """{crop: {"price", "notes"}} for every picture with a shop's note, kept in
    run/storenotes.json. Nothing here goes back to the naming steps. Where the text reader
    finds no price, `ask` (the vision model) gets a closer look."""
    found = {}
    crops = [c for c in sorted(set(crops)) if (run / c).exists()]
    seen = {c: look(read, run / c, cfg) for c in crops}
    prices = {c: price_of(seen[c], cfg) for c in crops}
    at = {c: price_at(seen[c]) for c in crops}
    where = {c: box_of(seen[c], prices[c]) for c in crops}
    said: dict[str, list[dict]] = {}
    if ask:
        todo = [c for c in crops if prices[c] is not None or not two_prices(seen[c], cfg)]
        with ThreadPoolExecutor(cfg.get("ask_workers", 2)) as ex:
            got = list(ex.map(lambda c: closer(ask, run / c, seen[c], prices[c], cfg), todo))
        prices.update({c: g[0] for c, g in zip(todo, got, strict=True)})
        said = {c: g[1] for c, g in zip(todo, got, strict=True)}
        at.update({c: g[2] for c, g in zip(todo, got, strict=True)})
        where.update({c: g[3] for c, g in zip(todo, got, strict=True)})
    prices = whole_dollars(prices, cfg)
    for crop in crops:
        lines, price = seen[crop], prices[crop]
        notes = notes_of(lines, cfg)
        have = {n["note"]: n for n in notes}
        for n in said.get(crop, []):
            if n["note"] not in have:
                notes.append(n)
            elif n["sure"]:
                have[n["note"]]["sure"] = True
        if price is not None or notes or unread(lines):
            found[crop] = {"price": price, "notes": notes}
            if price is not None and where[crop]:
                found[crop]["box"] = [round(v, 4) for v in where[crop]]
            if price is not None and at[crop] and cfg.get("own_reach"):
                found[crop] |= {"beside": beside(lines, at[crop]), "reach": cfg["own_reach"],
                                 "near": cfg.get("other_reach", 0.08)}
    tmp = run / f"{FILE}.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(found, indent=1))
    tmp.replace(run / FILE)
    return found


def place(run: Path, found: dict, read: Callable[[Path], list[dict]], cfg: dict,
          ask: Callable[[Path, str], str] | None = None) -> int:
    """The box of each price of a run that has none yet: where the text reader reads that price
    on the picture (also beside another one), or the closer look says the same. Nothing else in
    run/storenotes.json changes. How many have one."""
    for crop, n in found.items():
        if n["price"] is None or n.get("box") or not (run / crop).exists():
            continue
        lines = look(read, run / crop, cfg)
        box = box_of(lines, n["price"])
        if not box and price_of(lines, cfg) is None and ask and not two_prices(lines, cfg):
            price, _, _, at = closer(ask, run / crop, lines, None, cfg)
            box = at if price == n["price"] else None
        if not box and ask:
            with tempfile.TemporaryDirectory() as tmp:
                c = Closer(ask, run / crop, cfg, Path(tmp))
                box = None if c.im is None else c.find(n["price"])
        if box:
            n["box"] = [round(v, 4) for v in box]
    tmp = run / f"{FILE}.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(found, indent=1))
    tmp.replace(run / FILE)
    return sum(bool(n.get("box")) for n in found.values())


def link(rows: list[dict], preds: list[dict], found: dict) -> int:
    """Rows whose price was read on another view of the record, in a list from before that was
    kept: r["store_crop"] says which. Only a view that shows the row's own price at a known
    place, and not beside another record's name. Nothing else on a row changes. How many."""
    stamp(preds, found)
    crate, n = named(rows), 0
    for r in rows:
        if not r.get("store_price") or r.get("views") or sticker(r, found):
            continue
        views = [c for e in preds if _same(e, r) for c in e["store"]]
        crop = next((c for c in views
                     if found[c].get("box") and found[c]["price"] == r["store_price"]
                     and not not_its_own(found[c], r.get("artist") or "", r.get("title") or "",
                                         crate)), "")
        if crop:
            r["store_crop"] = crop
            n += 1
    return n


def _same(e: dict, r: dict) -> bool:
    """Whether a view is of this row's record: its own look, or the same Discogs entry."""
    return abs(float(e["t"]) - float(r["t"])) < 0.05 or bool(
        r.get("id") and r.get("kind") and str(e.get(f"{r['kind']}_id") or "") == str(r["id"]))


def sticker(r: dict, found: dict) -> str:
    """The picture a row's shop price was read on, when its place is known; '' when not."""
    if not r.get("store_price"):
        return ""
    at = [c for c in found if c.endswith(f"_{float(r['t']):06.1f}s.jpg")]
    return next((c for c in (r.get("store_crop"), r.get("crop"), r.get("alt_crop"), *at)
                 if c in found and found[c].get("box") and found[c]["price"] == r["store_price"]), "")


def cut(picture: Path, box: list[float], out: Path, width: int = 480) -> None:
    """The sticker around a price: the names on it stand above the price, so more of that side."""
    from PIL import Image, ImageDraw

    with Image.open(picture) as im:
        im = im.convert("RGB")
        w, h = im.size
        x0, y0, x1, y1 = box[0] * w, box[1] * h, box[2] * w, box[3] * h
        half, mid = 0.19 * w, (x0 + x1) / 2
        left = max(0.0, min(w - 2 * half, mid - half))
        top = max(0.0, min(h - 1.5 * half, (y0 + y1) / 2 - 1.1 * half))
        ImageDraw.Draw(im).rectangle((x0 - 6, y0 - 6, x1 + 6, y1 + 6), outline="#ff9f2e", width=4)
        im = im.crop((int(left), int(top), int(left + 2 * half), int(top + 1.5 * half)))
        im = im.resize((width, width * 3 // 4), Image.LANCZOS)
        tmp = out.with_suffix(f".{os.getpid()}.tmp")
        im.save(tmp, "JPEG", quality=85)
        tmp.replace(out)


def load(run: Path) -> dict:
    try:
        return json.loads((run / FILE).read_text())
    except (OSError, ValueError):
        return {}


def stamp(preds: list[dict], found: dict) -> None:
    """e["store"]: what the shop's note says on each picture of this record, the ones
    merged into it too (a crop's name ends in its time)."""
    by_time = {Path(c).stem.rsplit("_", 1)[-1].rstrip("s"): c for c in found}
    for e in preds:
        times = [e["t"], *e.get("merged_t", [])]
        at = {e.get("crop"), (e.get("clearer") or {}).get("crop"), *(by_time.get(f"{float(t):06.1f}") for t in times)}
        e["store"] = {c: found[c] for c in sorted(filter(None, at)) if c in found}
    between(preds, found, by_time)


def _who(e: dict) -> tuple:
    ids = [(k, str(e[f"{k}_id"])) for k in ("master", "release") if e.get(f"{k}_id")]
    return ids[0] if ids else (str(e.get("artist") or "").lower(), str(e.get("title") or "").lower())


def between(preds: list[dict], found: dict, by_time: dict[str, str]) -> int:
    """A picture of no view of its own that lies between two views of one record, with no
    other record's view between them, is that record's too (Steely Dan's Gold, CSNY crate
    2:10.6: its $20 note was read on a still dropped between the record's two views; pmg,
    2026-12-18). How many pictures were given."""
    taken = {c for e in preds for c in e["store"]}
    order = sorted((e for e in preds if e.get("artist") or e.get("title")),
                   key=lambda e: float(e["t"]))
    n = 0
    for a, b in itertools.pairwise(order):
        if _who(a) != _who(b) or not _who(a)[1]:
            continue
        lo, hi = float(a.get("t_end") or a["t"]), float(b.get("t_start") or b["t"])
        for t, c in by_time.items():
            try:
                at = float(t)
            except ValueError:
                continue
            if lo < at < hi and c not in taken and found[c].get("price") is not None:
                a["store"][c] = b["store"][c] = found[c]
                taken.add(c)
                n += 1
    return n


def settle(found: dict, crops: list[str], title: str = "", artist: str = "",
           others: list[tuple[str, str]] = ()) -> dict:
    """One record's store fields from all its pictures: {"store_price", "store_notes",
    "store_unread"}. Pictures that disagree on the price give none; a note word that is in
    the record's own title ("Signed, Sealed & Delivered") is not the shop's, and a price
    beside another record's name (`others`: the crate's acts and titles) is not this one's."""
    got = [found[c] for c in dict.fromkeys(crops) if c in found]
    prices = {g["price"] for g in got if g["price"] is not None
              and not not_its_own(g, artist, title, others)}
    notes: dict[str, dict] = {}
    for n in (n for g in got for n in g["notes"]):
        if n["note"].split()[0].lower() in title.lower():
            continue
        if n["note"] not in notes or n["sure"]:
            notes[n["note"]] = n
    price = prices.pop() if len(prices) == 1 else None
    return {"store_price": price, "store_notes": list(notes.values()),
            "store_unread": bool(got) and price is None,
            "store_crop": "" if price is None else next(
                c for c in crops if c in found and found[c]["price"] == price
                and not not_its_own(found[c], artist, title, others))}


def respell(notes: list[dict], text: str) -> list[dict]:
    """A plant's name as the text reader saw it on the same record, where the model's reading
    is another word with its first letters ("EUROPEAN PRESS" for the Europadisk Press note on
    Steely Dan's Gold, CSNY crate 2:08; pmg 2026-12-18)."""
    seen = {w.lower() for w in re.findall(r"[A-Za-z]{6,}", text or "")}
    for n in notes:
        word = str(n.get("plant") or "").strip().lower()
        if not word or " " in word or word in seen:
            continue
        like = [w for w in seen if w[:5] == word[:5] and w != word]
        if len(like) == 1:
            n["plant"] = like[0].upper()
            n["note"] = f"{like[0].title()} pressing"
    return notes


def named(rows: list[dict]) -> list[tuple[str, str]]:
    return sorted({(r["artist"], r["title"]) for r in rows if r.get("artist") and r.get("title")})


def fill(rows: list[dict], preds: list[dict], found: dict) -> int:
    """The store fields on rows that are already priced (a live crate after it closes): price,
    notes and "not read" only, never a name or a value. A row's pictures are its own and those
    of every view that named the same record. How many rows have a price."""
    stamp(preds, found)
    by: dict[object, dict] = {}
    for e in preds:
        keys = [f"{float(e['t']):.1f}"]
        keys += [(k, str(e[f"{k}_id"])) for k in ("master", "release") if e.get(f"{k}_id")][:1]
        for k in keys:
            by.setdefault(k, {}).update(e["store"])
    crate = named(rows)
    for r in rows:
        if r.get("views"):  # one of two copies: its own note was read apart (identify/copies.py)
            continue
        mine = {**by.get(f"{float(r['t']):.1f}", {}), **by.get((r.get("kind"), str(r.get("id"))), {})}
        crops = [*mine, *filter(None, (r.get("crop"), r.get("alt_crop")))]
        r.update(settle(found, crops, r.get("title") or "", r.get("artist") or "", crate))
        respell(r["store_notes"], r.get("text") or "")
    return sum(r.get("store_price") is not None for r in rows)


def line(r: dict) -> str:
    """"UK import · Promo (possible)" for the record's sheet, or ''."""
    return " · ".join(n["note"] + ("" if n["sure"] else " (possible)")
                      for n in r.get("store_notes") or [] if n["sure"] or not n.get("plant"))


def money(price: float) -> str:
    return f"${price:,.0f}" if price == int(price) else f"${price:,.2f}"
