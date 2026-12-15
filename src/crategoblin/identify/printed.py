"""A catalog number printed on the cover outranks a text match.

Several albums share one title ("Gaîté Parisienne" by the same orchestra has four Discogs
masters). The cover's words cannot tell them apart; its catalog number can. When the number
OCR read is, letter for letter, that of another record with the same title, on the label
the cover names, that record is the one shown. A number on a record with another title is
ignored: it may belong to the sleeve behind. So is one that may be incomplete: cut off at the
edge of the frame, or the beginning of several longer numbers on that label.

Without a number, a title can still be the wrong album's: Discogs files a foreign "The Genius
Of Jankowski" under the album "More Genius Of Jankowski". When another album by the same
artist has the title itself as its own, that album is the one shown.
"""
from __future__ import annotations

import re
from collections import Counter

from rapidfuzz import fuzz

from crategoblin.identify import catalog, vlm

NUMBER = re.compile(r"\b[A-Z]{1,5}[ -]?\d{3,6}\b")
_GENERIC = {"records", "record", "red", "seal", "series", "recordings", "the"}


def numbers(entry: dict) -> list[str]:
    """Catalog numbers in the cover's OCR text, as printed."""
    return list(dict.fromkeys(NUMBER.findall(str(entry.get("ocr_text") or "").upper())))


def cut_off(entry: dict, lines: list[dict] | None, edge: float) -> dict[str, str]:
    """Numbers on a line that touches the edge of the frame -> "start" (only the letters
    before the digits can be missing) or "end" (digits can be)."""
    out: dict[str, str] = {}
    for ln in lines or []:
        if not ln.get("box"):
            continue
        x0, y0, x1, y1 = ln["box"]
        end = y0 <= edge or x1 >= 1 - edge or y1 >= 1 - edge
        for n in NUMBER.findall(str(ln.get("text") or "").upper()):
            if end:
                out[n] = "end"
            elif x0 <= edge:
                out.setdefault(n, "start")
    return out


def _squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", vlm._fold(s))


def _label_words(label: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", vlm._fold(label))
            if w not in _GENERIC and not w.isdigit()]


def _on_label(label: str, text: str) -> bool:
    words = _label_words(label)
    return bool(words) and all(w in text for w in words)


# a title with one of these is another album than the same title without it
_OTHER = {"more", "again", "second", "new", "another", "encore", "best", "greatest"}


def same_title(a: str, b: str, artist: str, min_ratio: float) -> bool:
    """Titles of one album, the artist's name aside ("Offenbach Gaîté Parisienne" / "Gaîté
    Parisienne / Les Patineurs"), and neither says it is a sequel ("More ...", "Vol. 2")."""
    a, b = vlm._fold(a), vlm._fold(b)
    if not a or not b or fuzz.token_set_ratio(a, b) < min_ratio:
        return False
    odd = (set(a.split()) ^ set(b.split())) - set(vlm._fold(artist).split())
    return not odd & _OTHER and not vlm._EDITION.search(" ".join(odd))


def longer_numbers(con, number: str, text: str, start: bool = False) -> int:
    """How many numbers on the label named in `text` begin with this one and go on with more
    digits; with `start`, how many have letters in front of it."""
    want = catalog._plain_catno(number)
    words = " ".join(re.findall(r"[0-9a-z]+", number.lower()))
    query = f'catno : "{re.search(r"[0-9]+$", words).group()}"' if start else f'catno : "{words}" *'
    rows = con.execute(
        "SELECT r.catno, r.label FROM releases_fts JOIN releases r ON r.release_id = "
        "releases_fts.rowid WHERE releases_fts MATCH ? LIMIT 500", (query,)).fetchall()
    on = {catalog._plain_catno(c) for c, lab in rows if _on_label(lab or "", text)}
    like = r"[a-z]+" + re.escape(want) + "$" if start else re.escape(want) + r"\d"
    return sum(1 for c in on if re.match(like, c))


def own_title(con, entry: dict) -> dict | None:
    """The one other album whose own title is the one shown, when the album named is only
    filed with it."""
    if not entry.get("master_id"):
        return None
    mine = con.execute("SELECT title FROM masters WHERE master_id = ?",
                       (int(entry["master_id"]),)).fetchone()
    title = vlm._fold(entry.get("title") or "")
    if not mine or len(title.split()) < 2 or vlm._fold(mine[0] or "") == title:
        return None
    if same_title(mine[0], title, entry.get("artist") or "", 90):
        return None
    rows = con.execute(
        "SELECT m.master_id, m.artist, m.title, m.year FROM masters_fts JOIN masters m ON "
        "m.master_id = masters_fts.rowid WHERE masters_fts MATCH ? LIMIT 500",
        (f'title : "{title}"',)).fetchall()
    artist = vlm._fold(entry.get("artist") or "")
    hits = [r for r in rows if vlm._fold(r[2] or "") == title and r[1]
            and fuzz.token_set_ratio(artist, vlm._fold(r[1])) >= 90]
    if len(hits) != 1:
        return None
    r = hits[0]
    return {"artist": r[1], "title": r[2], "year": r[3], "master_id": str(r[0])}


def numbered(con, entry: dict, title_ratio: float, lines: list[dict] | None = None,
             edge: float = 0.01, longer: int = 2) -> dict | None:
    """The record the printed number names, when it is not the one `entry` was given."""
    title = entry.get("title") or ""
    if not title:
        return None
    text = _squash(entry.get("ocr_text") or "")
    own = (("master", int(entry["master_id"])) if entry.get("master_id") else
           ("release", int(entry["release_id"])) if entry.get("release_id") else None)
    if own is None:
        return None
    found: Counter = Counter()
    cut = cut_off(entry, lines, edge)
    for n in numbers(entry):
        if cut.get(n) == "end" or longer_numbers(con, n, text) >= longer or (
                cut.get(n) == "start" and longer_numbers(con, n, text, start=True)):
            continue  # it may be part of another number
        for c in catalog.by_catno(con, n, limit=50):
            row = con.execute("SELECT master_id, label FROM releases WHERE release_id = ?",
                              (c.id,)).fetchone()
            if not row or not _on_label(row[1] or "", text):
                continue
            if not same_title(title, c.title or "", f"{entry.get('artist')} {c.artist}",
                              title_ratio):
                continue
            found[("master", int(row[0])) if row[0] else ("release", int(c.id))] += 1
            if own == ("release", int(c.id)):
                return None  # the pressing named already carries the number
    if not found or own in found:
        return None
    top = found.most_common(2)
    if len(top) > 1 and top[0][1] == top[1][1]:
        return None  # two records carry the number equally often: it settles nothing
    kind, id_ = top[0][0]
    table, key = ("masters", "master_id") if kind == "master" else ("releases", "release_id")
    row = con.execute(f"SELECT artist, title, year FROM {table} WHERE {key} = ?",
                      (id_,)).fetchone()
    if not row:
        return None
    return {"artist": row[0], "title": row[1], "year": row[2], f"{kind}_id": str(id_)}


def by_label_number(con, entry: dict) -> dict | None:
    """A single named from its act and title alone, when several records share both: the one
    whose catalog number is on the label. "Bop-A-Lena" by Ronnie Self is three Discogs albums;
    the label says 4-41101, one of them. Only records of the same act and song are looked at,
    so a number from elsewhere (the album it is from) has nothing to pick."""
    own = (("master", int(entry["master_id"])) if entry.get("master_id") else
           ("release", int(entry["release_id"])) if entry.get("release_id") else None)
    read = [entry.get("vlm_read") or {}]
    said = [str(read[0].get(k) or "") for k in ("catalog_number", "catalog_number_label")]
    said += re.split(r"[|\s]+", str(entry.get("ocr_text") or ""))
    said += str(entry.get("ocr_text") or "").split("|")
    want = {catalog._plain_catno(s) for s in said}
    want = {w for w in want if sum(ch.isdigit() for ch in w) >= 4}
    title, artist = vlm._fold(entry.get("title") or ""), vlm._fold(entry.get("artist") or "")
    if own is None or not want or not title or not artist:
        return None
    key = "master_id" if own[0] == "master" else "release_id"

    def carries(catno: str | None) -> bool:
        return any(catalog._plain_catno(c) in want for c in [catno or "", *(catno or "").split(",")])

    if any(carries(c) for (c,) in con.execute(
            f"SELECT catno FROM releases WHERE {key} = ?", (own[1],))):
        return None

    def songs(t: str) -> set[str]:
        return {vlm._fold(s) for s in (t or "").split(" / ") if vlm._fold(s)}

    mine = songs(entry.get("title") or "")
    found: dict[tuple[str, int], int] = {}
    for song in mine:
        rows = con.execute(
            "SELECT r.release_id, r.master_id, r.artist, r.title, r.catno FROM releases_fts "
            "JOIN releases r ON r.release_id = releases_fts.rowid WHERE releases_fts MATCH ? "
            "LIMIT 2000", (f'title : "{song}" AND artist : "{artist}"',)).fetchall()
        for rid, mid, _, t, catno in rows:
            if song in songs(t) and carries(catno):
                k = ("master", int(mid)) if mid else ("release", int(rid))
                found[k] = found.get(k, 0) + 1
    if len(found) != 1:
        return None  # the number settles nothing
    kind, i = next(iter(found))
    table, key = ("masters", "master_id") if kind == "master" else ("releases", "release_id")
    row = con.execute(f"SELECT artist, title, year FROM {table} WHERE {key} = ?", (i,)).fetchone()
    return {"artist": row[0], "title": row[1], "year": row[2], f"{kind}_id": str(i)} if row else None


def settle_singles(con, entries: list[dict]) -> int:
    """by_label_number over a stack of 45s; how many moved."""
    moved = 0
    for e in entries:
        new = by_label_number(con, e) if e.get("method") else None
        if new:
            e["catno_overruled"] = f"{e.get('artist')} - {e.get('title')}"
            e.pop("master_id", None)
            e.pop("release_id", None)
            e.update(new)
            moved += 1
    return moved


def labelled(con, entry: dict) -> dict | None:
    """The one other album of the very same title and artist that came out on the label the
    cover names, when the album named never did: the 1958 stage cast of "Flower Drum Song" says
    COLUMBIA MASTERWORKS; the Design Records studio version of it was never on Columbia. Only
    labels of two words or more count: a lone "Columbia" or "Design" turns up in any text."""
    if not entry.get("master_id"):
        return None
    own, text = int(entry["master_id"]), _squash(entry.get("ocr_text") or "")
    title = vlm._fold(entry.get("title") or "")
    if not title or not text:
        return None

    def on_cover(master: int, words: int) -> bool:
        return any(_on_label(lab or "", text) and len(_label_words(lab or "")) >= words
                   for (lab,) in con.execute(
                       "SELECT DISTINCT label FROM releases WHERE master_id = ?", (master,)))

    if on_cover(own, 1):
        return None
    rows = con.execute(
        "SELECT m.master_id, m.artist, m.title, m.year FROM masters_fts JOIN masters m ON "
        "m.master_id = masters_fts.rowid WHERE masters_fts MATCH ? LIMIT 500",
        (f'title : "{title}"',)).fetchall()
    artist = vlm._fold(entry.get("artist") or "")
    hits = [r for r in rows if r[0] != own and vlm._fold(r[2] or "") == title and r[1]
            and fuzz.token_set_ratio(artist, vlm._fold(r[1])) >= 90 and on_cover(r[0], 2)]
    if len(hits) != 1:
        return None
    r = hits[0]
    return {"artist": r[1], "title": r[2], "year": r[3], "master_id": str(r[0])}


def box_set(con, entry: dict) -> dict | None:
    """The one compilation that carries the label's own name and whose whole title is printed on
    a 45's label: a disc from "The RCA Victor Listener's Digest" names its composer and players
    larger than the box it belongs to. A looser match is no use: "4 Hits On Each Record" and
    plain song titles turn up on many labels."""
    read = entry.get("vlm_read") or {}
    label = [w for w in _label_words(str(read.get("label") or "")) if len(w) > 2]
    words = {w for w in vlm._fold(" ".join(str(v or "") for v in (
        entry.get("ocr_text"), read.get("label"), read.get("other_text")))).split() if len(w) > 2}
    if len(label) < 2:
        return None
    rows = con.execute(
        "SELECT m.master_id, m.artist, m.title, m.year FROM masters_fts JOIN masters m ON "
        "m.master_id = masters_fts.rowid WHERE masters_fts MATCH ? LIMIT 500",
        (" AND ".join(f'title : "{w}"' for w in label),)).fetchall()
    hits = []
    for r in rows:
        title = {w for w in vlm._fold(r[2] or "").split() if len(w) > 2 and w not in vlm._FILLER}
        if (vlm._fold(r[1] or "") in vlm._COMPILATION and len(title - set(label) - _GENERIC) >= 2
                and all(any(fuzz.ratio(t, w) >= 88 for w in words) for t in title)):
            hits.append(r)
    if len(hits) != 1 or entry.get("master_id") == str(hits[0][0]):
        return None
    r = hits[0]
    return {"artist": r[1], "title": r[2], "year": r[3], "master_id": str(r[0])}


def box_sets(con, entries: list[dict], max_gap: float = 3.0) -> int:
    """Name the discs of a label's own box set after the box, with the neighbouring views that
    carry the same old name (one of them may show less of the label); how many."""
    def ids(e: dict) -> tuple:
        return e.get("master_id"), e.get("release_id")

    n, old = 0, [ids(e) for e in entries]
    for i, e in enumerate(entries):
        new = box_set(con, e)
        if not new:
            continue
        for o, was in zip(entries, old, strict=True):
            if o is not e and (was != old[i] or not any(was)
                               or abs(float(o["t"]) - float(e["t"])) > max_gap):
                continue
            if o.get("method"):
                o.setdefault("box_overruled", f"{o.get('artist')} - {o.get('title')}")
            o.pop("release_id", None)
            o.update(new, method=o.get("method") or "ocr")
            n += 1
    return n


def settle(con, entries: list[dict], cfg: dict, lines: dict[str, list] | None = None) -> int:
    """Move each entry to the record its printed number names, else to the album whose own
    title it shows; how many moved. `lines`: each crop's OCR lines, for where they are."""
    moved = 0
    for e in entries:
        if not e.get("method"):
            continue
        new = numbered(con, e, cfg.get("printed_title_ratio", 90),
                       (lines or {}).get(e.get("crop") or ""), cfg.get("printed_edge", 0.01),
                       cfg.get("printed_longer", 2))
        why = "catno_overruled"
        if not new:
            new, why = own_title(con, e), "title_overruled"
        if not new and cfg.get("printed_label"):
            new, why = labelled(con, e), "label_overruled"
        if new:
            e[why] = f"{e.get('artist')} - {e.get('title')}"
            e.pop("master_id", None)
            e.pop("release_id", None)
            e.update(new)
            moved += 1
    return moved


def other_company(con, entry: dict) -> bool:
    """A single named by its title alone: no act was read (or the title was read as the act), and
    neither the record company nor the number read is on any pressing of the record. "Hansel &
    Gretel" on Rocking Horse is not Mitch Miller's on Golden."""
    from crategoblin.identify import merge

    read = entry.get("vlm_read") or {}
    label, act = str(read.get("label") or ""), vlm._fold(str(read.get("artist") or ""))
    credit = vlm._fold(entry.get("artist") or "")
    i = entry.get("release_id") or entry.get("master_id")
    if not entry.get("method") or not i or not label or credit in vlm._COMPILATION:
        return False
    if act and fuzz.ratio(act, vlm._fold(str(read.get("title") or ""))) < 90 \
            and fuzz.token_set_ratio(act, credit) >= 70:
        return False
    c = catalog.Candidate("release" if entry.get("release_id") else "master", int(i),
                          entry.get("artist"), entry.get("title"), None, 0.0)
    return not catalog.on_label(con, label, c) and not merge.carries_number(con, entry, (entry,))


def drop_other_company(con, preds: list[dict]) -> int:
    """Take the name off every such single; the paid model may still name it."""
    n = 0
    for p in preds:
        if other_company(con, p):
            p["vlm_rejected"] = f"{p.get('artist')} {p.get('title')}"
            for k in ("artist", "title", "year", "method", "master_id", "release_id"):
                p.pop(k, None)
            n += 1
    return n
