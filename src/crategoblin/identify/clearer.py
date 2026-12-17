"""The frame where a record's name is read best, not only the sharpest one.

Cutting keeps the sharpest frame of each look at a record. That one can be taken as the next
record comes up and half hides the title (Elvis, "Moody Blue": ELVIS at 2:21.6, the whole title
for the second and a half before). So for a look whose picture does not spell its name out, So for a look without a name, or whose title was not read, other, by the local readers only. Those frames often show the record
before or after: taking whatever they say cost a right name and added 6 wrong ones (2026-12-14).
A frame counts only when all of this holds:

- the whole title of the record it names is printed on it, and its act, or one word of the act
  with a title of two words (ELVIS, MOODY BLUE). The shop's note is left out: it names nothing;
- the title says more than the act, or nothing would be gained;
- a look without a name shares a telling word with it; one with a name shares the act, and keeps
  its name where its own title was read;
- no look within `max_gap_seconds` already goes by that name: then it shows the neighbour.

The look then takes that frame as its picture and the name with it (docs/clearer-2026-12-16.md).
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from crategoblin.identify import handwriting, merge, ocr, vlm

KEEP = ("t", "t_start", "t_end", "t_first", "merged_t", "merged_crops", "glimpse", "store")
NAMED = ("artist", "title", "master_id", "release_id")


def _text(e: dict) -> str:
    reads = [e.get(k) or {} for k in ("vlm_read", "claude_read")]
    return " ".join(str(x or "") for x in (e.get("ocr_text"), *(
        r.get(k) for r in reads for k in ("artist", "title", "other_text"))))


def printed(lines: list[dict]) -> list[dict]:
    """The lines on a picture without those on the shop's note: the ones stacked closely with a
    price, a grade or a year, in letters of about its size."""
    lines = [ln for ln in lines if ln.get("box")]

    def tall(ln: dict) -> float:
        return ln["box"][3] - ln["box"][1]

    def stacked(p: dict, q: dict) -> bool:
        (ax, ay, bx, by), (cx, cy, dx, dy) = p["box"], q["box"]
        small, big = sorted((tall(p), tall(q)))
        return (min(bx, dx) - max(ax, cx) >= 0.3 * min(bx - ax, dx - cx)
                and max(cy - by, ay - dy) <= 1.5 * big and big <= 2 * small)
    note = [ln for ln in lines if handwriting.SHOP.search(ln["text"])]
    for ln in note:  # grows while it is walked
        note += [q for q in lines if not any(q is n for n in note) and stacked(ln, q)]
    return [ln for ln in lines if not any(ln is n for n in note)]


def in_print(r: dict, lines: list[dict]) -> bool:
    """Whether a record's name can be read off the cover itself (see above)."""
    from crategoblin.web.spare import _among, _tell

    seen = {w for ln in printed(lines) for w in _tell(ln["text"])}
    act = _tell(str(r.get("artist") or "").split(" / ")[0])
    title = _tell(re.sub(r"\(.*?\)", " ", r.get("title") or "")) or _tell(r.get("title"))
    if not set(title) - set(act) or act and set(act) <= set(title):
        return False
    if not all(_among(w, seen) for w in title if len(w) > 2 or w.isdigit()):
        return False
    shown = [w for w in act if _among(w, seen, 80)]  # ELUIS; the title is already there in full
    return len(shown) == len(act) or (len(title) >= 2 and any(len(w) > 3 for w in shown))


def title_read(e: dict) -> bool:
    """Whether a look's own picture may have given its title. An album named after its act
    ("Feliciano!") cannot be told from one whose title was not read: it counts as read."""
    from crategoblin.web.spare import _tell, same_record

    return not set(_tell(e.get("title"))) - set(_tell(e.get("artist"))) or same_record(
        e, {"title": _text(e)})


def unspelled(e: dict) -> bool:
    """A look without a name, or with one whose title was not read."""
    return bool(e.get("crop")) and not e.get("moving") and not (
        any(e.get(k) for k in NAMED[2:]) and title_read(e))


def times(e: dict, step: float, most: int) -> list[float]:
    """Other moments of the look, evenly over it."""
    a, b, at = (float(e.get(k, e["t"])) for k in ("t_start", "t_end", "t"))
    ts = [round(a + step * i, 2) for i in range(int((b - a) / step + 1e-6) + 1)]
    ts = [t for t in ts if abs(t - at) >= step * 0.8]
    return ts if len(ts) <= most else [ts[round(i * (len(ts) - 1) / (most - 1))]
                                       for i in range(most)]


def better(e: dict, looks: list[dict], lines: dict, around: set[str | None]) -> dict | None:
    """The first of a look's other frames, nearest its picture, that spells out its record, when
    the look does not have that name yet."""
    from crategoblin.web.spare import _tell

    read, act = set(_tell(_text(e))), set(_tell(e.get("artist")))
    for f in sorted(looks, key=lambda f: abs(f["t"] - float(e["t"]))):
        if not any(f.get(k) for k in NAMED[2:]) or not in_print(f, lines.get(f["crop"], [])):
            continue
        if merge.identity(f) == merge.identity(e):
            return None  # the name is right: it keeps its sharpest picture
        if merge.identity(f) in around:
            continue
        if not any(e.get(k) for k in NAMED[2:]):
            if read & set(_tell(f"{f.get('artist')} {f.get('title')}")):
                return f
        elif act == set(_tell(f.get("artist"))) and not title_read(e):
            return f
    return None


def look(run: Path, video: Path, con, preds: list[dict], cfg: dict, icfg: dict,
         vcfg: dict, transport: vlm.Transport | None = None, read: ocr.OcrFn | None = None,
         frame=None) -> list[dict]:
    """Give each look that does not spell its name the frame that does. Returns those changed."""
    from PIL import Image

    from crategoblin.video import decode

    frame = frame or decode.frame_at
    sub = run / "clearer"
    sub.mkdir(exist_ok=True)
    todo = [(i, t) for i, e in enumerate(preds) if unspelled(e)
            for t in times(e, cfg.get("step_seconds", 0.3), cfg.get("frames", 5))]
    looks = [{"t": t, "of": i, "crop": f"clear_{i:04d}_{t:06.1f}s.jpg"} for i, t in todo]

    def save(f: dict) -> None:
        if not (sub / f["crop"]).exists():
            Image.fromarray(frame(video, f["t"])).save(sub / f["crop"], quality=92)
    with ThreadPoolExecutor(cfg.get("workers", 8)) as ex:
        list(ex.map(save, looks))
    if not looks:
        return []
    (sub / "predictions.json").write_text(json.dumps(looks))
    looks = vlm.identify_run(sub, con, vcfg, ocr.identify_run(sub, con, icfg, read), transport)
    lines = ocr._load_cache(sub / ocr.CACHE_NAME)
    gap, changed = cfg.get("max_gap_seconds", 6.0), []
    names = [(float(e["t"]), merge.identity(e)) for e in preds]
    for i, e in enumerate(preds):
        mine = [f for f in looks if f["of"] == i]
        around = {n for j, (t, n) in enumerate(names)
                  if j != i and n and abs(t - float(e["t"])) <= gap}
        f = better(e, mine, lines, around) if mine else None
        if not f:
            continue
        (sub / f["crop"]).replace(run / f["crop"])
        old = {k: e.get(k) for k in ("crop", *NAMED)}
        kept = {k: e[k] for k in KEEP if k in e}
        e.clear()
        e.update({k: v for k, v in f.items() if k not in ("of", "t")}, **kept, clearer=old)
        changed.append(e)
    return changed
