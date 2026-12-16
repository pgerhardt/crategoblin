"""A blank bin divider at the front of a picture is no record: "Divider: Misc".

Flipping past the last record of a section leaves its divider facing the camera: a plain black
card with the section on its tab. Nobody can name it, so it was listed as a record without a name.
A picture is called a divider only when

- it got no name (a model may have read the top edge of the next record: "The Pee Chees"),
- a plain, dark, colourless card fills most of its width, in the middle of the picture,
- nothing is printed on that card but a tab, and
- that tab, on this picture or on one within a second that shows the same card, is a known
  section's ([bins] sections).

A black cover has none of the last. The row stays in the list, at the end, and can still be given
a name. Measured in docs/dividers-2026-12-16.md; [bins] divider_* in config.toml.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from crategoblin.identify import bins, ocr, unnamed

FILE = "dividers.json"


def card(picture: Path, cfg: dict) -> tuple[float, float, float, float] | None:
    """(left, top, right, bottom) of a plain dark card across the middle of a picture, as shares
    of it; None without one."""
    import cv2
    import numpy as np

    im = cv2.imread(str(picture))
    if im is None:
        return None
    h, w = im.shape[:2]
    im = cv2.resize(im, (360, max(1, int(360 * h / w))), interpolation=cv2.INTER_AREA)
    high = im.shape[0]
    grey = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    edge = np.hypot(cv2.Sobel(grey, cv2.CV_32F, 1, 0), cv2.Sobel(grey, cv2.CV_32F, 0, 1))
    top, low = im.max(2).astype(int), im.min(2).astype(int)
    plain = ((top < cfg.get("divider_dark", 75)) & (top - low < 25) & (edge < 40)).astype(np.uint8)
    plain = cv2.morphologyEx(plain, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(plain, connectivity=4)
    if n < 2:
        return None
    k = 1 + int(np.argmax(st[1:, 4]))
    x, y, bw, bh, area = (int(v) for v in st[k])
    from_top, to_top = cfg.get("divider_top", [0.25, 0.65])
    if bw < cfg.get("divider_width", 0.6) * 360 or bh < cfg.get("divider_height", 0.15) * high \
            or not from_top <= y / high <= to_top or area < cfg.get("divider_full", 0.7) * bw * bh \
            or float(grey[lab == k].std()) > cfg.get("divider_even", 14):
        return None
    return x / 360, y / high, (x + bw) / 360, (y + bh) / high


def tab(text: str, cfg: dict, cut: bool = False) -> str:
    """The section on a tab, also one half out of the picture ("ndtrack"); `cut`: the text runs
    into the picture's edge, and two letters will do ("R.B / 8")."""
    if name := bins.section(text, cfg):
        return name
    flat = re.sub(r"[^A-Z]", "", text.upper())
    if len(flat) < (2 if cut else 3):
        return ""
    out = [s for s in cfg.get("sections") or [] if (want := re.sub(r"[^A-Z]", "", s.upper()))
           and len(flat) < len(want) and (want.startswith(flat) or want.endswith(flat)
                                          or len(flat) >= 6 and flat in want)]
    return out[0] if len(out) == 1 else ""


def look(picture: Path, lines: list[dict], cfg: dict) -> tuple[bool, str]:
    """(a plain card is at the front, the section its tab names)."""
    c = card(picture, cfg)
    if c is None:
        return False, ""
    left, top, right, bottom = c
    on = [x for x in lines if top - 0.02 <= (x["box"][1] + x["box"][3]) / 2 <= bottom
          and left <= (x["box"][0] + x["box"][2]) / 2 <= right]
    # the tab stands at the card's top edge; any print further down is a cover's
    if any(x["box"][1] > top + 0.06 for x in on):
        return False, ""
    names = [tab(x["text"], cfg, x["box"][0] <= 0.02 or x["box"][2] >= 0.98)
             for x in sorted(on, key=lambda x: -x["box"][1])]
    return all(names), names[0] if names else ""  # the lowest: the others stand behind


def find(run: Path, entries: list[dict], lines: dict[str, list[dict]], cfg: dict
         ) -> dict[str, str]:
    """crop -> section, for the pictures that show a divider and no record."""
    seen = {}
    for p in sorted(run.glob("crop_*.jpg")):  # also the views that repeat another
        if at := re.search(r"_(\d+\.\d)s\.jpg$", p.name):
            yes, name = look(p, lines.get(p.name) or [], cfg)
            if yes:
                seen[p.name] = (float(at[1]), name)
    out = {}
    for e in entries:
        c = e.get("crop")
        if c not in seen or unnamed.is_named(e):
            continue
        t, name = seen[c]
        near = [(abs(u - t), n) for u, n in seen.values()
                if n and abs(u - t) <= cfg.get("divider_seconds", 1.0)]
        if name or near:
            out[c] = name or min(near)[1]
    return out


def write(run: Path, cfg: dict) -> dict[str, str]:
    """RUN/dividers.json, from the pictures and the text already read."""
    from crategoblin.identify import covercheck

    if not (cfg.get("enabled") and cfg.get("sections")):
        return {}
    lines: dict[str, list[dict]] = {}
    for f in (run / ocr.CACHE_NAME, *sorted((run.parent / "live").glob(f"b[0-9]*/{ocr.CACHE_NAME}"))):
        if f.exists():
            lines.update(ocr._load_cache(f))
    out = find(run, list(covercheck.predictions(run).values()), lines, cfg)
    tmp = run / f"{FILE}.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(out))
    tmp.replace(run / FILE)
    return out


def annotate(run: Path, recs: list[dict], on: bool) -> list[dict]:
    """r["divider"] = "Misc" on the rows without any name that are a divider: no question to
    answer, and not counted as a record."""
    if not on or not any(r.get("kind") == "read" for r in recs):
        return recs
    try:
        found = json.loads((run / FILE).read_text())
    except (OSError, ValueError):
        return recs
    for r in recs:
        if r.get("crop") in found and r.get("kind") == "read" and not (
                r.get("title") or r.get("artist")):
            r["divider"] = found[r["crop"]]
            r["check"], r["why"] = False, []  # no "maybe" off the next record's top edge
    return recs
