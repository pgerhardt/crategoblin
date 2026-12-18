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
  that shows is on the catalog cover of that album: there is no other title to show;
- "number": such a second look without a name, but with a catalog number to read;
- "nothing" ([untitled] nameless): a plain sleeve, a bare record with a label too small to read, or
  the crate's own wall. Nothing was read, and the model sees neither a printed cover nor a name.

The last, and a second look ("again") without any name, can leave the count of unsure records
([web] nameless_rows): there is nothing on them to say yes or no to. They stay in the list, say
so, and can still be given a name.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path

FILE = "untitled.json"
SEEN = (
    "Look only at the record cover at the very front, the one facing the camera. How much of that "
    'cover can be seen? "strip": only its top edge, the rest is behind or below other records. '
    '"half": about the top half. "most": most or all of it. '
    'JSON only: {"seen": "strip"}, {"seen": "half"} or {"seen": "most"}.')

NAME = (
    "Look only at the record at the very front of this photo, facing the camera. Is any name "
    "printed or written on it: an artist, a title or a song? A store's price sticker does not "
    "count, nor a record company's own name or logo, nor the records behind, above or below it. "
    'JSON only: {"name": "yes"}, {"name": "no"} or {"name": "unclear"}.')

NUMBER = re.compile(r"[A-Z]{1,4}[ -]?\d{3,}|\d{4,}")  # a catalog number: "ST144R"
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
         its_cover: Callable[[Path, dict], bool] = lambda p, r: False,
         tabs: Callable[[str], bool] = lambda text: False) -> dict[str, str]:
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

    def nothing(p: Path, crop: str) -> bool:
        read = [ln["text"] for ln in lines.get(crop, []) if not tabs(ln["text"])
                and len("".join(c for c in ln["text"] if c.isalnum())) > 2]
        # no answer (the model is away) is not a no
        return (not read and ask(p, unnamed.WHAT, "front") in ("plain", "disc", "edges")
                and ask(p, NAME, "name") in ("no", "unclear"))

    for r in covers(recs):
        p, act = run / str(r.get("crop")), set(_tell(r.get("artist")))
        if not p.is_file():
            continue
        if next_to(r, p):  # a number on it may still name it, and the other look may be wrong
            out[r["crop"]] = "number" if not (act or r.get("title")) and any(
                NUMBER.search(ln["text"]) for ln in lines.get(r["crop"], [])) else "again"
        elif not act:
            if cfg.get("nameless") and not r.get("title") and nothing(p, r["crop"]):
                out[r["crop"]] = "nothing"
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


def walls(run: Path, recs: list[dict], on: bool) -> list[dict]:
    """The rows whose picture holds no record, named or not ("wall": the crate's back or the
    shop's wall, the name read off a sign or a strip of covers above it), taken out: no price, no
    "if right" headline, not in Review ([web] wall_rows). pmg, 2026-12-17: crate 8 at 1:30, the
    back of the crate, came up as Ruth Brown, $25 legendary if right."""
    if not on:
        return recs
    left = load(run)
    return [r for r in recs if left.get(r.get("crop") or "") != "wall"]


def annotate(run: Path, recs: list[dict], on: bool) -> list[dict]:
    """r["nameless"] on the rows without any name whose picture has none to read: no question to
    answer. Still a record in the list, unlike a divider."""
    if not on or not any(r.get("kind") == "read" for r in recs):
        return recs
    left = load(run)
    for r in recs:
        why = left.get(r.get("crop") or "")
        if why in ("nothing", "again") and r.get("kind") == "read" and not (
                r.get("title") or r.get("artist") or r.get("divider")):
            r["nameless"], r["check"], r["why"] = why, False, []
    return recs


def line(n: int) -> str:
    return "" if not n else (
        f"{n} cover{'s' if n != 1 else ''} never showed a title we could read")
