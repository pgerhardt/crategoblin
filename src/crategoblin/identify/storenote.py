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
PARTS = ((0.0, 1.0, 0.38, 0.85), (0.3, 1.0, 0.4, 0.8))  # x0, x1, y0, y1: the notes' place


def ask_price(ask: Callable[[Path, str], str], picture: Path, cfg: dict) -> float | None:
    """The price as the vision model reads it on two close-ups, when both say the same."""
    import cv2

    from crategoblin.identify.vlm import parse_json

    im = cv2.imread(str(picture))
    if im is None:
        return None
    h, w = im.shape[:2]
    said, k = None, cfg.get("ask_scale", 2.2)
    with tempfile.TemporaryDirectory() as tmp:
        for n, (x0, x1, y0, y1) in enumerate(PARTS):
            part = im[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]
            f = Path(tmp) / f"{n}.jpg"
            cv2.imwrite(str(f), cv2.resize(part, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC),
                        [cv2.IMWRITE_JPEG_QUALITY, 94])
            try:
                said_now = parse_json(ask(f, ASK)).get("price")
            except OSError:  # the model is away: the price stays unread
                return None
            m = PRICE.fullmatch(str(said_now or "").strip())
            price = int(m[1]) + int(m[2] or 0) / 100 if m else None
            if not price or price > cfg.get("max_price", 300) or (n and price != said):
                return None
            said = price
    return said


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
                land = _LAND[m[1].lower()]
                add(f"{land} import" if land == "UK" else f"Import, {land}", ln, country=land)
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
    if ask:
        missed = [c for c in crops if prices[c] is None and not two_prices(seen[c], cfg)]
        with ThreadPoolExecutor(cfg.get("ask_workers", 2)) as ex:
            prices.update(zip(missed, ex.map(lambda c: ask_price(ask, run / c, cfg), missed),
                              strict=True))
    for crop in crops:
        lines, price = seen[crop], prices[crop]
        notes = notes_of(lines, cfg)
        if price is not None or notes or unread(lines):
            found[crop] = {"price": price, "notes": notes}
    tmp = run / f"{FILE}.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(found, indent=1))
    tmp.replace(run / FILE)
    return found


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
        at = {e.get("crop"), *(by_time.get(f"{float(t):06.1f}") for t in times)}
        e["store"] = {c: found[c] for c in sorted(filter(None, at)) if c in found}


def settle(found: dict, crops: list[str], title: str = "") -> dict:
    """One record's store fields from all its pictures: {"store_price", "store_notes",
    "store_unread"}. Pictures that disagree on the price give none; a note word that is in
    the record's own title ("Signed, Sealed & Delivered") is not the shop's."""
    got = [found[c] for c in dict.fromkeys(crops) if c in found]
    prices = {g["price"] for g in got if g["price"] is not None}
    notes: dict[str, dict] = {}
    for n in (n for g in got for n in g["notes"]):
        if n["note"].split()[0].lower() in title.lower():
            continue
        if n["note"] not in notes or n["sure"]:
            notes[n["note"]] = n
    price = prices.pop() if len(prices) == 1 else None
    return {"store_price": price, "store_notes": list(notes.values()),
            "store_unread": bool(got) and price is None}


def line(r: dict) -> str:
    """"UK import · Promo (possible)" for the record's sheet, or ''."""
    return " · ".join(n["note"] + ("" if n["sure"] else " (possible)")
                      for n in r.get("store_notes") or [])


def money(price: float) -> str:
    return f"${price:,.0f}" if price == int(price) else f"${price:,.2f}"
