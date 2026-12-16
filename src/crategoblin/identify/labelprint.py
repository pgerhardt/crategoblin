"""A 45 nothing else named: its number and one of its songs, both printed on the label.

The catalog files a label's "C-29B" as C-29, "45-R297" as 45-R297-49 and "2-756" as EAP 2-756, and
a children's record or a hits EP under "Unknown Artist" or "Various", so the number lookup found
nothing, or found the record and dropped it for want of the act. Here the act is not asked for.
A release fits when the printed number stands whole inside its catalog number, one of its songs
([catalog] sides_db) is printed too, and so is the company, the act or a second song. Without a
number, a long song title (`title_words`) and the company fit when one record alone has both. Fits
that are different records settle nothing. Measured in docs/unnamed-45s-2026-12-16.md.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from itertools import pairwise
from pathlib import Path

from rapidfuzz import fuzz

from crategoblin.identify.catalog import Candidate, normalize

FILE = "labelprint.json"
_NUMBER = re.compile(r"[A-Za-z0-9]+(?:[-. ]{1,3}[A-Za-z0-9]+)*")
_SIDE = re.compile(r"^(.*\d)[\s-]*[A-Da-d]$")
_FILLER = {"records", "record", "recording", "recordings", "company", "corp", "inc", "the", "and",
           "music", "corporation"}


def lines(e: dict) -> list[str]:
    """What the readers took off the label, a line at a time."""
    v = e.get("vlm_read") or {}
    out = [s.strip() for s in str(e.get("ocr_text") or "").split("|")]
    out += [str(v.get(k) or "") for k in ("catalog_number", "catalog_number_label", "label",
                                           "title")]
    return [s for s in out if s]


def numbers(read: list[str]) -> list[list[str]]:
    """The catalog numbers printed, each as its parts: as read, then without the side letter."""
    out: dict[tuple, None] = {}
    for s in read:
        for m in _NUMBER.findall(s):
            for t in (m, *(_SIDE.match(m).groups() if _SIDE.match(m) else ())):
                parts = [p.lower() for p in re.findall(r"[A-Za-z0-9]+", t)]
                if sum(c.isdigit() for p in parts for c in p) >= 2 and len("".join(parts)) >= 3:
                    out[tuple(parts)] = None
    return [list(p) for p in out]


def songs(tracks: str, title: str) -> list[str]:
    parts = re.split(r"\s+/+\s+", f"{tracks or ''} / {title or ''}")
    return list(dict.fromkeys(n for p in parts if len(n := normalize(re.sub(r"\(.*?\)", " ", p))) >= 6))


def said(song: str, read: list[str], cut: int) -> bool:
    """The song is printed: on one line, or over two that follow each other."""
    return any(fuzz.ratio(song, s) >= cut or (len(song) >= 10 and len(s) > len(song)
               and fuzz.partial_ratio(song, s) >= cut + 5) for s in read)


def company(label: str, read: list[str]) -> bool:
    words = [w for w in normalize(label).split() if len(w) >= 3 and w not in _FILLER]
    have = {w for s in read for w in s.split()}
    return bool(words) and all(any(fuzz.ratio(w, h) >= 85 for h in have) for w in words[:2])


def _fit(sides, row: tuple, two: list[str], flat: list[str], cut: int) -> tuple[list[str], int, bool]:
    """(its songs that are printed, how many of company and act are, the company)"""
    rid, _, artist, title, _, label, *_ = row
    got = sides.execute("SELECT tracks FROM sides WHERE release_id = ?", (rid,)).fetchone()
    hit: list[str] = []
    for x in songs(got[0] if got else "", title):  # a song and the title that names it: once
        if said(x, two, cut) and not any(fuzz.token_set_ratio(x, y) >= 85 for y in hit):
            hit.append(x)
    act, comp = normalize(artist or ""), company(label or "", flat)
    return hit, comp + (len(act) >= 6 and said(act, two, cut)), comp


def find(con, sides, e: dict, cfg: dict) -> tuple[Candidate, dict] | None:
    """(the record, what agreed) or None. `sides`: the 7-inch song table (sides.py)."""
    raw = lines(e)
    flat = [n for s in raw if (n := normalize(s))]
    two = flat + [f"{a} {b}" for a, b in pairwise(flat)]
    cut, home = int(cfg.get("song", 90)), cfg.get("home", "US")
    allowed = getattr(con, "allowed", None)
    cols = ("SELECT r.release_id, r.master_id, r.artist, r.title, r.year, r.label, r.catno, "
            "r.country, r.fmt FROM ")
    fits: dict = defaultdict(list)

    def add(row: tuple, number: int) -> None:
        rid, mid, artist, title, year, _, catno, country, fmt = row
        if allowed is not None and fmt not in allowed:
            return
        hit, others, comp = _fit(sides, row, two, flat, cut)
        if hit and ((others or len(hit) > 1) if number else comp):
            fits[mid or f"r{rid}"].append((
                len(hit) + others, country == home, number, -rid,
                Candidate("release", rid, artist, title, year, 0.0, 100.0),
                {"number": catno if number else "", "songs": hit, "master": mid}))

    for parts in numbers(raw):
        for row in con.execute(cols + "releases_fts f JOIN releases r ON r.release_id = f.rowid "
                               "WHERE releases_fts MATCH ? LIMIT 400",
                               ('catno : "' + " ".join(parts) + '"',)).fetchall():
            add(row, len("".join(parts)))
    title = normalize(str((e.get("vlm_read") or {}).get("title") or ""))
    words, have = title.split(), {w for s in lines({**e, "vlm_read": {}}) for w in normalize(s).split()}
    if not fits and len(words) >= int(cfg.get("title_words", 5)) and all(
            any(fuzz.ratio(w, h) >= 85 for h in have) for w in words):
        ids = [r[0] for r in sides.execute(
            "SELECT rowid FROM sides_fts WHERE sides_fts MATCH ? LIMIT 400", (f'"{title}"',))]
        for rid in ids:
            row = con.execute(cols + "releases r WHERE r.release_id = ?", (rid,)).fetchone()
            if row and row[7] == home:
                add(row, 0)
        if len(fits) > 1:
            return None
    best = sorted((max(v, key=lambda x: x[:4]) for v in fits.values()),
                  key=lambda x: x[:3], reverse=True)
    if not best or len(best) > 1 and best[0][0] == best[1][0]:
        return None  # nothing, or two records fit as well
    return best[0][4], best[0][5]


def settle(run: Path, con, sides, cfg: dict) -> list[dict]:
    """The predictions the label's print settles, ready to be priced again, for the unnamed and
    unsure rows the owner has not ruled on. Writes run/labelprint.json: what was found for each."""
    from crategoblin.identify import covercheck as cc

    recs, preds, said, out = json.loads((run / "ranked.json").read_text()), cc.predictions(run), {}, []
    for r in cc.doubted(recs, cc.ruled(run)):
        e = preds.get(r["crop"])
        if e is None or r.get("print_ok"):
            continue
        hit = find(con, sides, e, cfg)
        said[cc._rkey(r)] = hit and {"id": hit[0].id, **hit[1]}
        if hit is None:
            continue
        c, why = hit
        e = {**e, "artist": c.artist, "title": c.title, "master_id": None, "release_id": c.id,
             "print_ok": why["number"] or why["songs"][0], "t": r["t"], "row": cc._rkey(r)}
        if not why["number"] and why["master"]:  # the song alone: which pressing is not known
            name = cc.own_name(con, why["master"]) or (c.artist, c.title)
            e.update(artist=name[0], title=name[1], master_id=why["master"], release_id=None)
        e.pop("unnamed", None)
        out.append(e)
    cc.save(run / FILE, said)
    return out
