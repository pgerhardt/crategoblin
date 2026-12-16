"""The shop's bin dividers: the section a whole crate was filmed in ("Rock G-M").

A divider's tab sticks out above the records, in the same few words on picture after picture.
The tab nearest the camera names the section, and a crate is called after it when most of its
pictures show the same one. A crate across several sections gets no name: which record stood
in which was right on only 31 of 36 pictures (docs/bins-2026-12-15.md). A place name only,
never used to name a record.
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from pathlib import Path

from rapidfuzz import fuzz

from crategoblin.identify import ocr

FILE = "bins.json"


def section(text: str, cfg: dict) -> str:
    """"ROCK G-M" -> "Rock G-M", "CLACCICAL" -> "Classical"; '' for anything else."""
    text = re.sub(r"\s+", " ", text.strip(" .,:;|")).upper()
    m = re.fullmatch(r"(.+?)[ .]*([A-Z]) ?[-–—] ?([A-Z])", text)
    word, span = (m[1], f" {m[2]}-{m[3]}") if m and m[2] < m[3] else (text, "")
    flat = re.sub(r"[^A-Z0-9]", "", word)
    near = [(100.0 if flat == want else fuzz.ratio(flat, want) if len(want) >= 8 else 0.0, name)
            for name in cfg.get("sections") or []
            if (want := re.sub(r"[^A-Z0-9]", "", name.upper()))]
    best = max(near, default=(0.0, ""))  # the closest: "Christian" is one slip from "Christmas"
    return best[1] + span if best[0] >= cfg.get("ratio", 75) else ""


def nearest(lines: list[dict], cfg: dict) -> str:
    """The section on the lowest tab of one picture; text further down is on the cover."""
    tabs = [(ln["box"][1], s) for ln in lines if ln["box"][1] <= cfg.get("lowest", 0.5)
            and ln.get("conf", 1.0) >= cfg.get("min_conf", 0.6) and (s := section(ln["text"], cfg))]
    return max(tabs)[1] if tabs else ""


def crate(pictures: list[list[dict]], cfg: dict) -> str:
    """The section most pictures of a crate show, '' without one."""
    said = Counter(filter(None, (nearest(p, cfg) for p in pictures)))
    if not said:
        return ""
    # "Rock" with its letters cut off and the misread "Rock G-N" are this crate's "Rock G-M"
    top = max(said, key=lambda s: (said[s], len(s), s))
    word = top.split(" ")[0]
    n = sum(k for s, k in said.items() if s.split(" ")[0] == word)
    if said[top] < cfg.get("same_share", 0.6) * n or n < cfg.get("crate_share", 0.6) * len(pictures) \
            or n < cfg.get("min_pictures", 4):
        return ""
    return top


def write(run: Path, cfg: dict) -> str:
    """RUN/bins.json from the text already read (a live crate's is kept per batch)."""
    caches = [run / ocr.CACHE_NAME, *sorted((run.parent / "live").glob(f"b*/{ocr.CACHE_NAME}"))]
    read: dict[str, list] = {}
    for f in reversed(caches):
        try:
            read.update(json.loads(f.read_text()))
        except (OSError, ValueError):
            continue
    name = crate(list(read.values()), cfg) if cfg.get("enabled") else ""
    tmp = run / f"{FILE}.{os.getpid()}.tmp"
    tmp.write_text(json.dumps({"crate": name}))
    tmp.replace(run / FILE)
    return name


def load(run: Path) -> str:
    try:
        return str(json.loads((run / FILE).read_text()).get("crate") or "")
    except (OSError, ValueError, AttributeError):
        return ""
