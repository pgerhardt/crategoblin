"""A 45's big centre hole shows the label of the record under it (pmg, 2026-12-18, IMG_5966
0:05: "there are two records, the front on and the one underneath. 45's have such large
holes").

The hole is found in the row's own picture (labelcrop.hole: a clear circle in the middle of
the label) and the words read there (the OCR lines, with their boxes) are kept apart from the
words read on the label around it. A name or a guess whose words were read only inside the
hole is the record underneath's:
- a guess ("may say: ...") on a row with no name is taken off. If a later row nearby has that
  name, the row says so: that record, seen early through this one's hole.
- a row the app named from such words only is marked unsure.

Unlike painting the hole out before reading (tried 2026-12-14, left off: it lost three right
names), nothing is read again and nothing changes where the words are also outside the hole.
Answers in run/hole.json.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

GUESS = "may say: "
SKIP = {"the", "and", "of", "in", "with", "his", "her", "orchestra", "band", "on", "to", "for",
        "me", "you", "my", "it", "is", "records", "record", "rpm"}


def words(s: str | None) -> set[str]:
    return set(re.findall(r"[a-z]{3,}", (s or "").lower())) - SKIP


def split(run: Path, crop: str, ocr: dict, seen: dict) -> tuple[set[str], set[str]] | None:
    """(words inside the hole, words around it) on one picture; None with no hole."""
    if crop not in seen:
        import cv2

        from crategoblin.identify import labelcrop

        img = cv2.imread(str(run / crop))
        at = labelcrop.hole(img) if img is not None else None
        seen[crop] = [list(at), img.shape[:2]] if at else None
    if not seen[crop]:
        return None
    (x, y, r), (h, w) = seen[crop]
    ins, outs = set(), set()
    for line in ocr.get(crop) or []:
        b = line.get("box") or [0, 0, 0, 0]
        cx, cy = (b[0] + b[2]) / 2 * w, (b[1] + b[3]) / 2 * h
        (ins if (cx - x) ** 2 + (cy - y) ** 2 < (r * 0.97) ** 2 else outs).update(
            words(line.get("text")))
    return ins, outs


def annotate(run: Path, recs: list[dict], on: bool, seconds: float = 8.0) -> list[dict]:
    if not on:
        return recs
    from crategoblin.identify import ocr as ocr_mod

    ocr = ocr_mod._load_cache(run / ocr_mod.CACHE_NAME)
    if not ocr:
        return recs
    store = run / "hole.json"
    seen = json.loads(store.read_text()) if store.exists() else {}
    n = len(seen)
    order = sorted(recs, key=lambda r: float(r.get("t") or 0))
    for i, r in enumerate(order):
        crop = r.get("crop") or ""
        named = bool(r.get("title") or r.get("artist"))
        guess = next((w for w in r.get("why") or [] if w.startswith(GUESS)), "")
        said = words(f"{r.get('artist')} {r.get('title')}") if named else words(guess[len(GUESS):])
        if not crop or not said or crop not in ocr:
            continue
        got = split(run, crop, ocr, seen)
        if not got or not (said & got[0]) or said & got[1]:
            continue
        t = float(r.get("t") or 0)
        if named:
            r["check"] = True
            r["why"] = [*(r.get("why") or []), "name read through the centre hole"]
            continue
        nxt = next((q for q in order[i + 1:] if float(q.get("t") or 0) - t <= seconds
                    and said & words(f"{q.get('artist')} {q.get('title')}")), None)
        r["why"] = [w for w in r["why"] if not w.startswith(GUESS)] + [
            f"the label in its hole is the next record's ({float(nxt['t']):.1f})" if nxt
            else "a label seen through its hole is the record underneath"]
        if nxt:
            r["hole_next"] = float(nxt["t"])
    if len(seen) != n:
        store.write_text(json.dumps(seen))
    return recs
