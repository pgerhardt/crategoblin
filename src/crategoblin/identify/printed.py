"""A catalog number printed on the cover outranks a text match.

Several albums share one title ("Gaîté Parisienne" by the same orchestra has four Discogs
masters). The cover's words cannot tell them apart; its catalog number can. When the number
OCR read is, letter for letter, that of another record with the same title, on the label
the cover names, that record is the one shown. A number on a record with another title is
ignored: it may belong to the sleeve behind.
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


def _squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", vlm._fold(s))


def _on_label(label: str, text: str) -> bool:
    words = [w for w in re.findall(r"[a-z0-9]+", vlm._fold(label))
             if w not in _GENERIC and not w.isdigit()]
    return bool(words) and all(w in text for w in words)


def numbered(con, entry: dict, title_ratio: float) -> dict | None:
    """The record the printed number names, when it is not the one `entry` was given."""
    title = vlm._fold(entry.get("title") or "")
    if not title:
        return None
    text = _squash(entry.get("ocr_text") or "")
    own = (("master", int(entry["master_id"])) if entry.get("master_id") else
           ("release", int(entry["release_id"])) if entry.get("release_id") else None)
    if own is None:
        return None
    found: Counter = Counter()
    for n in numbers(entry):
        for c in catalog.by_catno(con, n, limit=50):
            row = con.execute("SELECT master_id, label FROM releases WHERE release_id = ?",
                              (c.id,)).fetchone()
            if not row or not _on_label(row[1] or "", text):
                continue
            if fuzz.token_set_ratio(title, vlm._fold(c.title or "")) < title_ratio:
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


def settle(con, entries: list[dict], cfg: dict) -> int:
    """Move each entry to the record its printed number names; how many moved."""
    moved = 0
    for e in entries:
        if not e.get("method"):
            continue
        new = numbered(con, e, cfg.get("printed_title_ratio", 90))
        if new:
            e["catno_overruled"] = f"{e.get('artist')} - {e.get('title')}"
            e.pop("master_id", None)
            e.pop("release_id", None)
            e.update(new)
            moved += 1
    return moved
