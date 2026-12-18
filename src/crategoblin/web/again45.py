"""A 45 seen twice: the unsure row beside a sure one is that record (2026-12-18, the 45s second
looks of docs/notes-2026-12-17.md: ABBA at 0:02 beside Take A Chance On Me at 0:06, The Who at
1:02 in the very still New Seekers was named from, Quarterflash's Sleeping Beauty at 2:50).

An unsure row of a 45 crate leaves the list, as a second look at the sure row beside it, when
- it was kept from an earlier reading ("named before; the re-read did not find it") and the
  sure row was named from the same moment (within SAME seconds), or
- its name, or its guess ("may say: ..."), has the sure row's title within `seconds`.
A row anyone answered stays ([web] again45_rows).
"""
from __future__ import annotations

import re

KEPT = "named before; the re-read did not find it"
GUESS = "may say: "
SAME = 0.5
SKIP = {"the", "and", "of", "in", "with", "his", "her", "orchestra", "band", "on", "to", "for",
        "part", "me", "you", "my", "it", "is", "a"}


def words(s: str | None) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (s or "").lower().replace("’", "'"))) - SKIP


def said(r: dict) -> set[str]:
    guess = next((w[len(GUESS):] for w in r.get("why") or [] if w.startswith(GUESS)), "")
    title = r.get("title") or guess.split(" – ")[-1]
    return words(re.sub(r"\([^)]*\)", "", title)) or words(title)


def looks(recs: list[dict], seconds: float, answered: set[str]) -> set[str]:
    """The crops of the unsure rows that are second looks."""
    sure = [q for q in recs if not q.get("check") and q.get("title")]
    out = set()
    for r in recs:
        t, crop = float(r.get("t") or 0), r.get("crop") or ""
        if not r.get("check") or f"{t:.1f}" in answered or not crop:
            continue
        mine = said(r)
        for q in sure:
            d = abs(float(q["t"]) - t)
            theirs = words(re.sub(r"\([^)]*\)", "", q["title"].split(" / ")[0]))
            if (KEPT in (r.get("why") or []) and d <= SAME) or (
                    d <= seconds and mine and theirs
                    and len(mine & theirs) >= min(2, len(mine), len(theirs))):
                out.add(crop)
                break
    return out


def drop(recs: list[dict], on: bool, seconds: float, answered: set[str]) -> list[dict]:
    if not on:
        return recs
    gone = looks(recs, seconds, answered)
    return [r for r in recs if (r.get("crop") or "") not in gone or not r.get("check")]
