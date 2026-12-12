"""How sure are we that a named record is the record on the cover?

A placeholder score from signals the pipeline already keeps: which stage named it, how
well what was read from the cover fits the chosen catalog entry, whether an artist was
read at all, self-titled picks, and whether another crop of the same record agreed.
Records below [confidence].min go to a short "check these" group instead of ranking
by price, since an odd catalog match is often a rare, pricey one.
"""
from __future__ import annotations

from rapidfuzz import fuzz, utils

COMPILATION = {"various", "various artists", "unknown artist"}


def _fit(a: str, b: str) -> float:
    return fuzz.token_set_ratio(a, b, processor=utils.default_process)


def _read(e: dict) -> dict:
    """What the model that named the record read from the cover (empty for OCR picks)."""
    method = str(e.get("method") or "")
    rd = e.get("claude_read") if method.startswith("claude") else e.get("vlm_read")
    return rd if isinstance(rd, dict) else {}


def confidence(e: dict, sightings: int, cfg: dict) -> tuple[float, list[str]]:
    """Score in [0, 1] and the reasons it was lowered."""
    pen = cfg["penalty"]
    artist, title = e.get("artist") or "", e.get("title") or ""
    method = str(e.get("method") or "")
    why: list[str] = []
    conf = 1.0

    def drop(key: str, reason: str) -> None:
        nonlocal conf
        conf -= pen[key]
        why.append(reason)

    self_titled = bool(artist) and fuzz.ratio(artist, title, processor=utils.default_process) >= 90
    if method == "ocr":
        score = float(e.get("score") or 0)
        runner = float(e.get("runner_up_score") or 0)
        if score < cfg["ocr_min_score"]:
            drop("weak_ocr", f"weak text match ({score:.0f})")
        if runner and score - runner < cfg["tie_margin"]:
            drop("tie", "another catalog entry fits as well")
        if self_titled:
            drop("self_titled", "self-titled match from cover text alone")
        if len(artist.strip()) <= 2:
            drop("short_artist", "artist name too short to trust")
    else:
        rd = _read(e)
        ra, rt = (rd.get("artist") or "").strip(), (rd.get("title") or "").strip()
        if not rt:
            drop("no_title", "no title read")
        elif _fit(rt, title) < cfg["min_fit"]:
            drop("title_fit", "title read differs")
        if not ra:
            if artist.lower() not in COMPILATION:
                drop("no_artist", "no artist read")
        elif artist.lower() not in COMPILATION and _fit(ra, artist) < cfg["min_fit"]:
            drop("artist_fit", "artist read differs")
        if self_titled and not (ra and rt):
            drop("self_titled", "self-titled match without both names read")
    if sightings > 1 or e.get("merged_t"):
        conf += cfg["agree_bonus"]
    return max(0.0, min(1.0, conf)), why
