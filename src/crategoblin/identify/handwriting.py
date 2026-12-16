"""Names written on a cover by hand. A shop's or owner's marker may say what is inside the
jacket, never what the jacket is (pmg, 2026-12-15: "i would default to whats actually on the
album cover"; Helen Reddy, Long Hard Climb with "Conway Twitty Loretta Lynn" across it,
IMG_5922 0:08 and IMG_5954 0:15).

The local model says what is written by hand on each crop. It also reports printed script,
signatures and prices, so its answer counts only when the words hold the name of an act the
catalog knows well ([identify] handwriting_min_records). Then a name that came from that
writing is taken back, the printed title alone is tried, and the record's sheet says "Check
inside". Measured on the keyed LP videos: docs/notes-2026-12-14.md.

A shop's sticky note is another matter: it says what the record is. At Basement Books
(2026-12-15) some 80 names were taken back because the note beside the title repeated them;
such a name now stays, as one to check (shop_note).
"""
from __future__ import annotations

import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from rapidfuzz import fuzz

from crategoblin.identify import catalog, ocr, vlm

SHOP = re.compile(r"\$\s?\d|\b(?:19[4-9]\d|20[0-2]\d)\b|\b(?:VG|NM|EX)\b", re.IGNORECASE)

PROMPT = ("Look at the one record cover at the front. Has a person WRITTEN on it by hand with a "
          "marker or pen (not printed artwork, not a script typeface, not a price sticker)? Answer "
          'JSON only: {"handwriting": true or false, "text": "the handwritten words, or empty"}.')


IGNORE = ('\nSomebody wrote "{}" on this cover by hand with a marker. That is not the performer or '
          "title: leave it out and compare only what is printed.")


PRINTED = ('Somebody wrote "{}" on this record cover by hand with a marker. Ignore that writing. What '
           "is PRINTED on the front cover of the record? Answer JSON only: "
           '{{"artist": "printed performer, or empty", "title": "printed title, or empty"}}.')


def only_act(title: str, cands: list[catalog.Candidate], written: str) -> catalog.Candidate | None:
    """The record of exactly this title (three telling words or more, none of them handwritten)
    when the catalog knows it by one act only."""
    if len(_telling(title) - _telling(written)) < 3:
        return None
    same = [c for c in cands
            if fuzz.ratio(catalog.normalize(title), catalog.normalize(c.title or "")) >= 95]
    acts = {catalog.normalize(c.artist or "") for c in same}
    return same[0] if len(acts) == 1 else None


def acts_in(con: sqlite3.Connection, text: str, min_records: int) -> list[str]:
    """Names in `text` of two words or more that are an act's whole name in the catalog, on at
    least `min_records` albums, as the catalog spells them."""
    words, out, i = catalog.normalize(text).split()[:12], [], 0
    while i < len(words):
        for k in (5, 4, 3, 2):
            name = " ".join(words[i:i + k])
            if len(words) - i < k or len(_telling(name)) < 2:  # "the beat" is nobody's name
                continue
            rows = [a for (a,) in con.execute(
                "SELECT m.artist FROM masters_fts f JOIN masters m ON m.master_id = f.rowid "
                "WHERE masters_fts MATCH ? LIMIT 3000", (f'artist : "{name}"',))
                if catalog.normalize(a) == name]
            if len(rows) >= min_records:
                out.append(max(set(rows), key=rows.count))
                i += k - 1
                break
        i += 1
    return out


def _telling(text: str | None) -> set[str]:
    return {w for w in catalog.normalize(text or "").split() if w not in vlm._FILLER}


def _is(act: str, artist: str | None) -> bool:
    """The artist read or named is the handwritten act, or one of its people."""
    a, b = set(catalog.normalize(act).split()), set(catalog.normalize(artist or "").split())
    return len(b & a) >= 2 and len(b & a) >= 0.6 * min(len(a), len(b))


def mark(run_dir: Path, con: sqlite3.Connection, entries: list[dict], cfg: dict,
         min_records: int, transport: vlm.Transport | None = None) -> int:
    """Set e["handwriting"] (the act's name) where a cover carries one, take back a name
    that came from it, and try the printed title alone. Returns how many were marked."""
    # a small picture for every cover (0.15 s each), a large one where that saw a known name
    first = vlm.Client({**cfg, "image_long_side": 768}, run_dir / "vlm_cache", transport)
    close = vlm.Client({**cfg, "image_long_side": 1280}, run_dir / "vlm_cache", transport)
    asker = vlm.Client(cfg, run_dir / "vlm_cache", transport)
    todo = [e for e in entries if e.get("crop") and (run_dir / e["crop"]).exists()]

    def ask(client: vlm.Client, e: dict) -> str:
        d = vlm.parse_json(client.ask(run_dir / e["crop"], PROMPT))
        return str(d.get("text") or "") if d.get("handwriting") is True else ""

    with ThreadPoolExecutor(int(2 * cfg.get("workers", 8))) as ex:
        texts = list(ex.map(lambda e: ask(first, e), todo))
    first.save()
    n = 0
    for e, text in zip(todo, texts, strict=True):
        if not text or not acts_in(con, text, min_records):
            continue
        text = ask(close, e)
        acts = acts_in(con, text, min_records)
        if not acts:
            continue
        n += 1
        e["handwriting"] = " / ".join(acts)
        e["handwriting_text"] = text
        take_back(e)
        read = e.get("vlm_read") or {}
        title = str(read.get("title") or "")
        unnamed = not e.get("method") and any(_is(a, read.get("artist")) for a in acts)
        if unnamed:  # read again, closer and told about the marker
            title = str(vlm.parse_json(close.ask(run_dir / e["crop"], PRINTED.format(text)))
                        .get("title") or title)
        if unnamed and len(catalog.normalize(title).split()) >= 2:
            # the title read is printed, the artist read is not: the title alone
            d = {**read, "artist": "", "title": title, "label": "", "other_text": ""}
            cands = vlm.candidates_for(con, d, [], cfg)
            one = only_act(title, cands, text)
            if one:  # the marker hides who it is, but nobody else made an album of that title
                e["handwriting_title"] = title
                ocr.name_entry(e, one, "vlm")
            elif cands:
                i = vlm.pick(asker.ask(run_dir / e["crop"], vlm.verify_prompt(cands, cfg)
                                       + IGNORE.format(text)), len(cands))
                if i is not None:
                    ocr.name_entry(e, cands[i], "vlm")
            take_back(e)
    close.save()
    asker.save()
    return n


def shop_note(e: dict) -> bool:
    """The writing describes this very record, as a shop's sticky note does ('1973 MIKE
    OLDFIELD "TUBULAR BELLS" VG $6'): it gives the record's title, or, for an album named
    after its act, a price, a grade or the year beside the act."""
    text = str(e.get("handwriting_text") or "")
    title = _telling(e.get("title")) - _telling(e.get("artist"))
    if title:
        return len(title & _telling(text)) >= 0.6 * len(title)
    return bool(SHOP.search(text))


def take_back(e: dict) -> None:
    """Drop a name that is the handwritten act's, unless the cover itself gives it: its text
    (OCR) named it, or the record's title is read there apart from the writing (the model
    calls some printed script handwriting: "The Best Of Hank Thompson")."""
    acts = [a for a in str(e.get("handwriting") or "").split(" / ") if a]
    if e.get("method") in (None, "ocr") or not any(_is(a, e.get("artist")) for a in acts):
        return
    title = _telling(e.get("title")) - _telling(e.get("handwriting_text")) - _telling(
        e.get("artist"))
    read = _telling(f"{e.get('ocr_text') or ''} {(e.get('vlm_read') or {}).get('title') or ''}")
    if title and len(title & read) >= 0.6 * len(title):
        return
    if shop_note(e):  # not what is inside the jacket: the name stays, for a check, since
        e["note_named"] = True  # it may have come from the note alone (price/confidence.py)
        for k in ("handwriting", "handwriting_text"):
            e.pop(k, None)
        return
    e["handwriting_named"] = f"{e.get('artist')} - {e.get('title')}"
    for k in ("artist", "title", "year", "method", "master_id", "release_id"):
        e.pop(k, None)
