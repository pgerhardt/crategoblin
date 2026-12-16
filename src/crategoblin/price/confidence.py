"""How sure are we that a named record is the record on the cover?

A placeholder score from signals the pipeline already keeps: which stage named it, how
well what was read from the cover fits the chosen catalog entry, whether an artist was
read at all, self-titled picks, and whether another crop of the same record agreed.
Records below [confidence].min go to a short "check these" group instead of ranking
by price, since an odd catalog match is often a rare, pricey one.
"""
from __future__ import annotations

import re

from rapidfuzz import fuzz, utils

COMPILATION = {"various", "various artists", "unknown artist"}


def _fit(a: str, b: str) -> float:
    return fuzz.token_set_ratio(a, b, processor=utils.default_process)


def _read(e: dict) -> dict:
    """What the model that named the record read from the cover (empty for OCR picks)."""
    method = str(e.get("method") or "")
    rd = e.get("claude_read") if method.startswith("claude") else e.get("vlm_read")
    return rd if isinstance(rd, dict) else {}


def _artist_ok(read: dict, artist: str, cfg: dict) -> bool:
    from crategoblin.identify import catalog, vlm

    c = catalog.Candidate("master", 0, artist, "", None, 0.0)
    return vlm.artist_fits(read, c, cfg["min_fit"])


def label_names(e: dict, artist: str, title: str, min_fit: float = 90) -> bool:
    """A 45's label read in full: the artist and one side's title are both in the OCR
    text. A label shows one side, so the "A / B" title as a whole never fits well."""
    text = " ".join(utils.default_process(str(e.get("ocr_text") or "")).split())
    if not text or not artist.strip():
        return False

    def seen(s: str) -> bool:
        s = " ".join(utils.default_process(s).split())
        return len(s) >= 4 and fuzz.partial_ratio(s, text) >= min_fit

    return seen(artist) and any(seen(side) for side in title.split(" / "))


def _plain(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", str(s or ""))
    return utils.default_process("".join(ch for ch in s if not unicodedata.combining(ch)))


_GROUP = {"singers", "chorus", "choir", "band", "trio", "quartet", "brothers", "sisters",
          "various", "artists", "their"}


def artist_unread(e: dict, artist: str, title: str, cfg: dict) -> str:
    """An OCR pick whose artist the cover text never shows (no word of it beyond the
    title's own words), while the catalog has the same title by another artist: the
    artist is a guess between them ("Don Baker" for Hugo Montenegro's "Great Songs From
    Motion Pictures", "The Full Gospel Singers" for Robbie Hiner's "Sings The Old Time
    Gospel"). Returns that other album, or ''."""
    text = _plain(e.get("ocr_text")).replace(" ", "")
    if not text:
        return ""
    own = {w for w in _plain(artist).split() if len(w) >= 3 and w not in FILLER | _GROUP}
    own -= set(_plain(title).split())
    if not own:
        return ""
    name = _plain(artist).split()
    if 2 <= len(name) <= 3 and len(name[-1]) >= 4 and not set(name) & (FILLER | _GROUP) \
            and name[-1] in _plain(title).split() and name[-1] in text:
        return ""  # the title names its singer: June Christy, "The Misty Miss Christy"
    near = float(cfg.get("artist_seen_fit", 80))
    if any(w in text or (len(w) >= 5 and fuzz.partial_ratio(w, text) >= near) for w in own):
        return ""
    a = _plain(artist)
    for c in e.get("candidates") or []:
        if _plain(c.get("artist")) != a and _fit(c.get("title") or "", title) >= cfg.get(
                "same_title_fit", 85):
            return f"{c.get('artist')} - {c.get('title')}"
    return ""


def other_year(e: dict) -> bool:
    """A shop's note that repeats the name read off the cover takes nothing from it
    (identify/handwriting.py: shop_note), but one whose year is not the album's may be about
    another record of the act: "1973 MANASSAS" on Down The Road, not on Manassas (1972)."""
    years = set(re.findall(r"\b(?:19[4-9]\d|20[0-2]\d)\b", str(e.get("ocr_text") or "")))
    return bool(years and e.get("year")) and str(e["year"]) not in years


def confidence(e: dict, sightings: int, cfg: dict) -> tuple[float, list[str]]:
    """Score in [0, 1] and the reasons it was lowered (short, most telling first)."""
    if e.get("print_ok"):  # number and song printed on the label (identify/labelprint.py)
        return 1.0, []
    if e.get("cover_ok"):  # the cover itself matches Discogs' picture (identify/covercheck.py)
        return 1.0, []
    pen = cfg["penalty"]
    artist, title = e.get("artist") or "", e.get("title") or ""
    method = str(e.get("method") or "")
    why: list[str] = []
    conf = 1.0

    def drop(key: str, reason: str) -> None:
        nonlocal conf
        conf -= pen[key]
        why.append(reason)

    if e.get("note_named") and pen.get("note_named") and other_year(e):
        drop("note_named", "the store's note gives another year")
    self_titled = bool(artist) and fuzz.ratio(artist, title, processor=utils.default_process) >= 90
    if method == "ocr":
        score = float(e.get("score") or 0)
        runner = float(e.get("runner_up_score") or 0)
        if score < cfg["ocr_min_score"] and not (
                cfg.get("side_title_ocr") and label_names(e, artist, title)):
            drop("weak_ocr", "weak text match")
        if runner and score - runner < cfg["tie_margin"]:
            drop("tie", "tied match")
        if self_titled:
            drop("self_titled", "name only")
        if len(artist.strip()) <= 2:
            drop("short_artist", "odd artist")
        if cfg["penalty"].get("artist_unread") and artist.lower() not in COMPILATION \
                and artist_unread(e, artist, title, cfg):
            drop("artist_unread", "artist not on the cover")
    else:
        rd = _read(e)
        ra, rt = (rd.get("artist") or "").strip(), (rd.get("title") or "").strip()
        if not rt:
            drop("no_title", "no title read")
        elif _fit(rt, title) < cfg["min_fit"]:
            drop("title_fit", "title differs")
        if not ra:
            if artist.lower() not in COMPILATION:
                drop("no_artist", "no artist read")
        elif artist.lower() not in COMPILATION and _fit(ra, artist) < cfg["min_fit"]:
            drop("artist_fit", "artist differs")
        if self_titled and not (ra and rt):
            drop("self_titled", "name only")
        # Claude's title is the album it picked, not necessarily one it read: when it
        # says it is unsure and the local stages read no title either, the album is a
        # guess among the artist's records (a seascape named by a neighbour's spine)
        local = e.get("vlm_read") if isinstance(e.get("vlm_read"), dict) else {}
        if (method.startswith("claude") and rd.get("confident") is False
                and not (local.get("title") or "").strip()):
            drop("claude_unsure", "title not read")
        # Claude's artist is the one it picked. When Claude itself is unsure, the local
        # model's reading of the cover must back that artist up: "RICHARD" read and "The
        # Richard Hewson Orchestra" picked is no support (the cover says "featuring
        # Richard Roberts")
        elif (method.startswith("claude") and rd.get("confident") is False
                and (local.get("artist") or "").strip()
                and not _artist_ok(local, artist, cfg)):
            drop("claude_unsure", "artist not read")
    if sightings > 1 or e.get("merged_t"):
        conf += cfg["agree_bonus"]
    return max(0.0, min(1.0, conf)), why


# --- a big claim must be named on the cover itself --------------------------------------
# The local OCR is blind to what the vision model imagines. When a record would be a find
# (Check pressing, FLIP, or a price at or above [confidence].big_claim_value) and the OCR
# read text off its frames but no word of the chosen artist or title, the name came from
# the model alone: it goes to "check these". Measured on 7 answer keys: it moved one wrong
# Check pressing ("Ringo" on a Horns Of Plenty cover) and no right sure record.
FILLER = {"the", "and", "of", "a", "in", "to", "his", "her", "orchestra", "with", "for",
          "on", "vol"}


def _words(s: str) -> set[str]:
    return {w for w in utils.default_process(s or "").split() if len(w) >= 3
            and w not in FILLER}


def name_read(artist: str, title: str, ocr: str, cfg: dict) -> bool | None:
    """Whether the OCR text holds a word of the name; None when it read too little to say."""
    letters = sum(ch.isalpha() for ch in ocr or "")
    if letters < int(cfg.get("big_claim_letters", 8)):
        return None
    seen = _words(ocr)
    glued = utils.default_process(ocr).replace(" ", "")
    ratio = float(cfg.get("big_claim_fit", 80))
    for w in _words(f"{artist} {title}"):
        if w in glued or any(fuzz.ratio(w, x) >= ratio for x in seen):
            return True
    return False
