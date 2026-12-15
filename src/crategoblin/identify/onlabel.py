"""What somebody added to a 45's paper label: a sticker, pen writing, a rubber stamp. Sellers
on Discogs list these, so the record's sheet says it in one quiet line with the close-up as
evidence (pmg, 2026-12-15). It is not a grade, and no price or name moves.

Two looks by the local model. First the label alone, the centre hole painted over (the record
underneath shows through it, stickers and all): what was added, and where. Then each place
cut out: a sticker, writing, a stamp, or only print, wear or the hole. Both must agree that
something is there. Words on a sticker are often a person's name: they are not kept.

Kept beside the results (run/onlabel.json, by crop), never in them. Measured on 45s only:
docs/label-notes-2026-12-15.md.
"""
from __future__ import annotations

import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

import cv2
import numpy as np

from crategoblin.identify import labelcrop
from crategoblin.identify.vlm import Client, Transport, parse_json

FILE = "onlabel.json"
DIR = "onlabel"
KINDS = ("sticker", "handwriting", "stamp")
WORDS = {"sticker": "sticker", "handwriting": "writing", "stamp": "stamp"}
_ASK = ('Give the box of each in pixels from 0 to 1000. Printed logos, printed script, artwork, '
        'scratches and wear are NOT added. Most labels have nothing added. '
        'Answer JSON only: {"added": [{"kind": "sticker" or "handwriting" or "stamp", '
        '"box": [x1, y1, x2, y2], "words": "words on it, or empty"}]}')
_LIST = ("Look at the paper label of this 45 rpm record. List every thing a previous owner or a "
         "shop ADDED to it: ")
FIRST = (_LIST + "stickers or pieces of paper or tape stuck on, pen or marker writing, rubber "
         "stamps. " + _ASK,
         _LIST + 'stickers (blank, numbered, a price tag, or a printed owner sticker such as "my '
         'record" or "property of"), pieces of paper or tape stuck on, pen or marker writing, '
         "rubber stamps. " + _ASK)
SECOND = (
    "This is a close-up of one spot on the paper label of an old 45 rpm record. What is at the "
    'middle of it? "sticker": a separate piece of paper, tape or a price tag stuck on top of the '
    'label. "handwriting": pen or marker strokes made by a person. "stamp": an inked rubber '
    'stamp. "printed": the label\'s own printed text, logo or artwork. "worn": scratches, '
    'stains, torn or faded paper. "hole": the centre hole or another record seen through it. '
    'Answer JSON only: {"is": "sticker" or "handwriting" or "stamp" or "printed" or "worn" or '
    '"hole"}')
# The places are read straight from the text: one stray bracket in the words of one of them
# (IMG_5964 0:55.2) must not lose the rest.
ADDED = re.compile(r'"kind":\s*"(sticker|handwriting|stamp)",\s*"box":\s*\[\s*'
                   + r",\s*".join([r"(\d+(?:\.\d+)?)"] * 4) + r"\s*\]")


def _write(path: Path, img: np.ndarray) -> Path:
    cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
    return path


def radius(run: Path, crop: str) -> tuple[int, int, int] | None:
    frame = cv2.imread(str(run / crop))
    return None if frame is None else labelcrop.find(frame)


def label_of(run: Path, crop: str, at: tuple[int, int, int] | None, usual: float
             ) -> np.ndarray | None:
    """The label cut out of the frame. The centre hole is taken for the label now and then
    (IMG_5965 0:32.3): a circle 0.39 to 0.45 of the crate's usual label, where real labels
    are 0.74 or more. Then the cut is made again around it, at label size."""
    if at and at[2] < usual * 0.6:
        x, y, r = at[0], at[1], int(at[2] / 0.43 * 1.08)
        return cv2.imread(str(run / crop))[max(0, y - r):y + r, max(0, x - r):x + r].copy()
    got = labelcrop.crops(run, crop)
    return cv2.imread(str(got[0])) if got else None


def look(client: Client, run: Path, crop: str, circle: tuple[int, int, int] | None = None,
         usual: float = 0.0) -> dict:
    """{"kinds": [...], "pic": "<close-up>.jpg"} for one single, {} when nothing was added."""
    img = label_of(run, crop, circle, usual)
    if img is None:
        return {}
    h, w = img.shape[:2]
    # the label fills the crop, so its hole is in the middle when the circle is not seen
    x, y, r = labelcrop.hole(img) or (w // 2, h // 2, int(min(w, h) / 2 / 1.08 * 0.43))
    asis = img.copy()
    cv2.circle(img, (x, y), int(r * 1.04), (128, 128, 128), -1)
    out = run / DIR
    out.mkdir(exist_ok=True)
    stem = Path(crop).stem
    label = _write(out / f"{stem}_label.jpg", img)
    kinds: set[str] = set()
    spots: list[tuple[int, Path, np.ndarray]] = []
    for p, prompt in enumerate(FIRST):
        for n, (kind, *box) in enumerate(ADDED.findall(client.ask(label, prompt))):
            x1, y1, x2, y2 = (float(v) * s / 1000
                              for v, s in zip(box, (w, h, w, h), strict=True))
            if np.hypot((x1 + x2) / 2 - x, (y1 + y2) / 2 - y) < r * 0.9:
                continue  # through the hole: another record's
            m = max(x2 - x1, y2 - y1) * 0.35 + w * 0.02
            at = np.s_[int(max(0, y1 - m)):int(y2 + m), int(max(0, x1 - m)):int(x2 + m)]
            cut = img[at]
            if not cut.size:
                continue
            pic = _write(out / f"{stem}_{p}{n}.jpg", cut)
            says = parse_json(client.ask(pic, SECOND)).get("is")
            if says not in KINDS:
                pic.unlink()
                continue
            # writing on a sticker: each look may name one of the two. A stamp needs both.
            both = {says, kind}
            kinds |= both if both == {"stamp"} else both - {"stamp"}
            spots.append((cut.shape[0] * cut.shape[1], pic, asis[at]))
    label.unlink()
    if not spots:
        return {}
    _, best, shown = max(spots, key=lambda s: s[0])
    for _, f, _ in spots:
        if f != best:
            f.unlink(missing_ok=True)
    _write(best, shown)  # the person sees the photo, not the painted hole
    return {"kinds": [k for k in KINDS if k in kinds], "pic": best.name}


def mark(run: Path, entries: list[dict], cfg: dict, transport: Transport | None = None) -> int:
    """run/onlabel.json for every single with a crop, named or not. How many have something."""
    client = Client({**cfg, "fill_hole": False}, run / "vlm_cache", transport)
    crops = sorted({e["crop"] for e in entries if e.get("crop") and (run / e["crop"]).exists()})
    with ThreadPoolExecutor(int(cfg.get("workers", 8))) as ex:
        at = list(ex.map(lambda c: radius(run, c), crops))
        usual = median([a[2] for a in at if a] or [0])
        found = dict(zip(crops, ex.map(lambda c, a: look(client, run, c, a, usual), crops, at),
                         strict=True))
    client.save()
    tmp = run / f"{FILE}.{os.getpid()}.tmp"
    tmp.write_text(json.dumps({c: f for c, f in found.items() if f}, indent=1))
    tmp.replace(run / FILE)
    return sum(bool(f) for f in found.values())


def annotate(run: Path, recs: list[dict]) -> list[dict]:
    """r["on_label"] = {"line": "sticker and writing", "pic": ...} for the record's sheet."""
    try:
        found = json.loads((run / FILE).read_text())
    except (OSError, ValueError):
        return recs
    for r in recs:
        f = found.get(str(r.get("crop") or ""))
        if f:
            r["on_label"] = {"line": " and ".join(WORDS[k] for k in f["kinds"] if k in WORDS),
                             "pic": f["pic"]}
    return recs
