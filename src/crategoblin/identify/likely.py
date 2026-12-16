"""Unsure names that are likely right: for Review's six at a time (web/flow.likely).

The name must have been read off the record and found on Discogs (`fits`), and the local model,
given the picture and the name, must say two ways that this is the main record in view. Measured
in docs/six-at-a-time-2026-12-15.md. This never changes a name, a price or what a list
shows: it only decides whether the name may be confirmed together with five others.

run/likely.json: {"<t>": {"kind", "id", "yes"}}; an answer counts only for the match it was about.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from crategoblin.identify import unnamed, vlm

FILE = "likely.json"
MAIN = (
    "This photo shows someone flipping through records in a crate. One cover is the main one being "
    "looked at: the one whose front is shown most fully. Others may stick out behind it or lie in "
    'front of it. Is the main record "{title}" by {artist}? Judge by what is printed or pictured '
    "on that cover itself, or on the note stuck on it, not by print on the records around it. "
    'JSON only: {{"main": "yes"}}, {{"main": "no"}} or {{"main": "cannot tell"}}.')
WHERE = (
    'This photo shows someone flipping through records in a crate. The record "{title}" by {artist} '
    'may be somewhere in it. Where is it? "main": it is the cover shown most fully, the one being '
    'looked at. "behind": only its top or a part sticks out behind or in front of the main cover. '
    '"absent": no record in the photo shows that name or title. '
    'JSON only: {{"where": "main"}}, {{"where": "behind"}} or {{"where": "absent"}}.')


# doubts about the name itself: with one of these a "yes" was right only 2 times in 3
UNREAD = ("no title read", "title not read", "no artist read", "artist not read", "unsure match",
          "name not read", "not found on Discogs")


def fits(r: dict) -> bool:
    """An unsure row whose name was read off the record and matched, more than the act's name."""
    why = " ".join(r.get("why") or [])
    act = set(vlm._fold(str(r.get("artist") or "")).split())
    return bool(r.get("check") and r.get("title") and r.get("kind") in ("master", "release")
                and not any(w in why for w in UNREAD)
                and set(vlm._fold(str(r["title"])).split()) - act)


def _key(r: dict) -> str:
    return f"{float(r['t']):.1f}"


def ask(run: Path, recs: list[dict], cfg: dict, transport: vlm.Transport | None = None) -> dict:
    """Ask about every unsure row whose name fits; writes and returns run/likely.json."""
    todo = [r for r in recs if fits(r) and r.get("crop")
            and (run / str(r["crop"])).is_file()]
    client = vlm.Client({**cfg, "fill_hole": False}, run / "vlm_cache", transport)

    def one(r: dict) -> bool:
        said = {"title": r["title"], "artist": r.get("artist") or "Various"}
        p = run / str(r["crop"])
        return (unnamed._ask(client, p, MAIN.format(**said), "main") == "yes"
                and unnamed._ask(client, p, WHERE.format(**said), "where") == "main")

    try:
        with ThreadPoolExecutor(cfg.get("workers", 8)) as ex:
            yes = list(ex.map(one, todo))
    finally:
        client.save()
    out = {_key(r): {"kind": r.get("kind"), "id": str(r.get("id")), "yes": y}
           for r, y in zip(todo, yes, strict=True)}
    tmp = run / (FILE + ".tmp")
    tmp.write_text(json.dumps(out, indent=0))
    tmp.replace(run / FILE)
    return out


def merge(recs: list[dict], run: Path) -> list[dict]:
    """r["likely"] on the rows the model said yes to, while their match is still the same."""
    try:
        said = json.loads((run / FILE).read_text())
    except (OSError, ValueError):
        return recs
    for r in recs:
        a = said.get(_key(r)) or {}
        if a.get("yes") and fits(r) and (a["kind"], a["id"]) == (r.get("kind"), str(r.get("id"))):
            r["likely"] = True
    return recs
