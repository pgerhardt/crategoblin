"""Facts about one copy in one crate, said by the owner or seen in the film: a disc found
out of its sleeve, a disc in another record's jacket. One quiet line on the record's sheet.

What [[copy_facts.rulings]] in config.toml lists (job, t, label, text), and an act's name
written on the cover by hand (identify/handwriting.py: "Check inside"). Nothing else is
detected, there is no badge and no grading, and prices do not move. Keyed by the crate and
the time, not the release: another copy of the same record is not marked.
"""
from __future__ import annotations

import json
from pathlib import Path


def load(cfg: dict, root: Path) -> dict:
    """The config's rulings, and those in [copy_facts] private: facts with a person's name in
    them (an owner's sticker) stay in the data folder, out of git."""
    c = dict(cfg.get("copy_facts") or {})
    f = root / c["private"] if c.get("private") else None
    try:
        mine = json.loads(f.read_text()) if f and f.is_file() else []
    except (OSError, ValueError):
        mine = []
    return {**c, "rulings": [*(c.get("rulings") or []), *mine]}


def annotate(job_id: str, recs: list[dict], cfg: dict | None, earlier: str = "") -> list[dict]:
    """`earlier`: the upload this one repeats, when the owner had its rulings carried over."""
    facts: dict[str, list[str]] = {}
    for x in (cfg or {}).get("rulings") or []:
        if str(x.get("job")) in {job_id, earlier} - {""} and x.get("label") and x.get("text"):
            facts.setdefault(f"{float(x['t']):.1f}", []).append(f"{x['label']}: {x['text']}")
    for r in recs:
        wrote = str(r.get("handwriting") or "")  # identify/handwriting.py
        if wrote and wrote.lower() not in str(r.get("artist") or "").lower():
            r["copy_fact"] = f"Check inside: handwriting says {wrote}"
        x = facts.get(f"{float(r.get('t') or 0):.1f}")
        if x:
            r["copy_fact"] = ". ".join(x)
    return recs
