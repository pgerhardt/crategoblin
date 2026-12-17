"""Covers that went by without a title the app could read, told once when the crate is over.

While filming a hint would come too late: a name takes 8 seconds (median) and most of these were
in view for under 3 (docs/clearer-2026-12-16.md). So the closed crate says "3 covers never showed
a title we could read", and the line opens their pictures. [web] untitled_line turns it on.

`cg untitled` looks at those pictures once, after pricing, and leaves out (run/untitled.json):
- "wall": no record there, and the act's name was read off what stands above the crate;
- "again": a second look at a record the list has. The act's whole name is in another act's title
  (Ruben And The Jets, "Cruising With Ruben & The Jets"), or the same act's sure record is the same
  by the model and the two pictures line up. The model alone says yes to another Stones album too.
  Or a record with a title within seconds of it is the same, asked both ways round (the Kinks'
  Sleepwalker read as "Les Walker" a second later);
- "self": the name is the act's and most of the cover can be seen, or the strip
  that shows is on the catalog cover of that album: there is no other title to show.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

FILE = "untitled.json"
SEEN = (
    "Look only at the record cover at the very front, the one facing the camera. How much of that "
    'cover can be seen? "strip": only its top edge, the rest is behind or below other records. '
    '"half": about the top half. "most": most or all of it. '
    'JSON only: {"seen": "strip"}, {"seen": "half"} or {"seen": "most"}.')

NO_TITLE = {"no title read", "title not read", "name only", "seen, not named"}


def covers(recs: list[dict], ruled: set[str] = frozenset(), near: float = 5.0,
           skip: dict[str, str] | None = None) -> list[dict]:
    """The rows of a crate, in its order, whose picture gave no title. Not a divider, nor one
    the owner said something about, nor one the app read a title for and could not find; a
    second look at an act's record within `near` seconds of a sure row of that act is that
    record, and two such looks in a row are one cover."""
    sure = [r for r in recs if not r.get("check") and r.get("artist")]
    out: list[dict] = []
    last: list[dict] = []  # also one that is left out: a second look at it is none either
    for r in sorted(recs, key=lambda r: float(r["t"])):
        why, act, t = r.get("why") or [], r.get("artist") or "", float(r["t"])
        if (not r.get("check") or r.get("divider") or not NO_TITLE & set(why)
                or f"{t:.1f}" in ruled or any(w.startswith("may say: ") for w in why)):
            continue
        if act and any(q["artist"] == act and abs(float(q["t"]) - t) <= near
                       for q in (*sure, *last) if q.get("artist")):
            continue
        last = [r]
        if r.get("crop") not in (skip or {}):
            out.append(r)
    return out


def load(run: Path) -> dict[str, str]:
    try:
        return json.loads((run / FILE).read_text())
    except (OSError, ValueError):
        return {}


def look(run: Path, recs: list[dict], lines: dict[str, list[dict]], client, cfg: dict,
         its_cover: Callable[[Path, dict], bool] = lambda p, r: False) -> dict[str, str]:
    """{crop: why it is left out} for the crate's covers without a title, kept in run/untitled.json."""
    import tempfile

    from crategoblin.identify import ruled, unnamed
    from crategoblin.web.spare import _among, _tell

    sure = [r for r in recs if not r.get("check") and r.get("artist") and r.get("crop")]
    out: dict[str, str] = {}

    def ask(p: Path, prompt: str, key: str):
        return unnamed._ask(client, p, prompt, key)

    def wall(p: Path, act: set[str], crop: str) -> bool:
        at = [ln["box"] for ln in lines.get(crop, []) if ln.get("box")
              and any(_among(w, set(_tell(ln["text"])), 80) for w in act)]
        return (bool(at) and all(b[3] <= cfg.get("above", 0.3) for b in at)
                and ask(p, unnamed.EMPTY, "front") == "empty"
                and ask(p, unnamed.WHAT, "front") == "edges"
                and ask(p, unnamed.BLANK, "blank") is False)

    def same(a: Path, b: Path) -> bool:
        with tempfile.TemporaryDirectory() as tmp:
            return ask(unnamed._beside(a, b, Path(tmp) / "both.jpg"), unnamed.SAME, "same") is True

    titled = [r for r in recs if r.get("title") and r.get("crop") and not r.get("divider")
              and not NO_TITLE & set(r.get("why") or [])]

    def next_to(r: dict, p: Path) -> bool:
        return any(q is not r and abs(float(q["t"]) - float(r["t"])) <= cfg.get("near", 6.0)
                   and (o := run / q["crop"]).exists() and same(p, o) and same(o, p)
                   for q in titled)

    def again(r: dict, p: Path, act: set[str]) -> bool:
        for q in sure:
            if set(_tell(q["artist"])) != act:
                if len(act) > 1 and act <= set(_tell(q.get("title"))):
                    return True
                continue
            o = run / q["crop"]
            if o.exists() and max(ruled.agreement(p, o) or 0, ruled.agreement(o, p) or 0
                                  ) >= cfg.get("lines_up", 0.7) and same(p, o):
                return True
        return False

    for r in covers(recs):
        p, act = run / str(r.get("crop")), set(_tell(r.get("artist")))
        if not p.is_file():
            continue
        if next_to(r, p):
            out[r["crop"]] = "again"
        elif not act:
            continue
        elif wall(p, act, r["crop"]):
            out[r["crop"]] = "wall"
        elif again(r, p, act):
            out[r["crop"]] = "again"
        elif set(_tell(r.get("title"))) == act and (
                ask(p, SEEN, "seen") == "most" or its_cover(p, r)):
            out[r["crop"]] = "self"
    tmp = run / (FILE + ".tmp")
    tmp.write_text(json.dumps(out, indent=1))
    tmp.replace(run / FILE)
    return out


def line(n: int) -> str:
    return "" if not n else (
        f"{n} cover{'s' if n != 1 else ''} never showed a title we could read")
