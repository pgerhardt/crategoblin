"""Sets: records sold as more than one disc (a 2-LP album, a box of 45s, an EP box).

pmg, 2026-12-13: a 45 "labeled side 3" was one disc of a set, and a two-disc LP bought
without its other disc is no find. So a record that belongs to a set says so, prominently,
and the visit says which of its discs were seen.

Pipeline side (rank step, one cached release request per sure record, as listen.py):
- info(release): the Discogs release's vinyl count (formats qty), box set or not, and its
  sides in tracklist order ("A", "B", "C", "D", or "1A".."2B" for a box of 45s).
- seen(text, reads): sides and discs read off the label ("Side 3", "Side C", "Record 2",
  "Disc 2 of 3", a catalog number ending "-C").
Web side (annotate): across a visit's crates, which discs of each set were seen.
A multi-disc LP in a gatefold or box cannot show its discs on video: it is never called
incomplete, only "check both discs are inside".

Which disc carries which side (pmg's Tzipine "Tango" discs, 2026-12-15): sets of 45s were
numbered for a record changer, which plays the top sides of the whole stack first. So disc 1
of 2 has sides 1 and 4, disc 2 has 2 and 3; of 3 discs, 1 and 6, 2 and 5, 3 and 4.
Never "two sides in a row per disc" for a 45.
"""
from __future__ import annotations

import re

from crategoblin.price.discogs import Client, DiscogsError
from crategoblin.price.discogs import details as discogs_details

SIDE = re.compile(r"\bside[\s:#-]+([1-9]|[a-h])\b", re.IGNORECASE)  # "Side 3", "SIDE: C"
GLUED = re.compile(r"\bside([1-9]|[a-h])\b", re.IGNORECASE)  # "SIDE7": often an OCR run-on
# Capitol EP boxes print "PART 3" and an "F3-182" catalog number for side 3 of album EBF-182
PART = re.compile(r"\bpart\s*[:#-]?\s*([1-9])\b", re.IGNORECASE)
PREFIX = re.compile(r"\bF-?([1-9])-\d{2,4}\b")
MAX_LABEL_SIDE = 8  # a label-only "SET?" needs a side no higher than this
DISC = re.compile(r"\b(?:record|disc|disk)\s*(?:no\.?\s*|#\s*)?([1-9])(?:\s*of\s*([1-9]))?\b",
                  re.IGNORECASE)
# "2-182" and "(F3-182)" on one label: disc 2 and side 3 of Capitol set 182
DISC_NO = re.compile(r"(?<![\w-])([1-9])-(\d{3,4})\b")
SIDE_NO = re.compile(r"\bF-?([1-9])-(\d{3,4})\b")
SUFFIX = re.compile(r"[\s-]([C-Hc-h])$")
POSITION = re.compile(r"^(?:(\d{1,2})[-.\s]?)?([A-Z])(?:\d+(?:\.\d+)?)?$")


def info(rel: dict) -> dict | None:
    """{"discs": n, "box": bool, "sides": [...]} for a release of 2+ vinyl discs, else None.
    Sides are the tracklist's side letters in order, with the disc number in front when
    Discogs numbers discs ("1A", "2B")."""
    formats = rel.get("formats") or []
    discs = sum(int(f.get("qty") or 1) for f in formats if f.get("name") == "Vinyl")
    box = any(f.get("name") == "Box Set" or "Box Set" in (f.get("descriptions") or [])
              for f in formats)
    if discs < 2:
        return None
    sides: list[str] = []
    for t in rel.get("tracklist") or []:
        m = POSITION.match(str(t.get("position") or "").strip().upper())
        if m and (t.get("type_") or "track") == "track":
            s = (m.group(1) or "") + m.group(2)
            if s not in sides:
                sides.append(s)
    return {"discs": discs, "box": box, "sides": sides}


def coupled(text: str) -> dict | None:
    """{"number": "182", "disc": 2, "side": 3, "of": 2} for a label that prints both its
    disc and its side of one set number. With changer numbering the two sides of a disc
    add up to 2 x discs + 1, so a back side also tells how many discs there are; a front
    side (same number as its disc) does not: "of" is 0."""
    sides = {n: int(s) for s, n in SIDE_NO.findall(text or "")}
    for d, n in DISC_NO.findall(text or ""):
        disc, side = int(d), sides.get(n)
        if side is None:
            continue
        if side == disc:
            return {"number": n, "disc": disc, "side": side, "of": 0}
        of, odd = divmod(side + disc - 1, 2)
        if side > disc and not odd and disc <= of:
            return {"number": n, "disc": disc, "side": side, "of": of}
    return None


def disc_of(side: str, sides: list[str], discs: int, changer: bool = False) -> int | None:
    """1-based disc of a side read off a label: "C" or "3" is disc 2 of a 2-LP set (two
    sides a disc), "2B" is disc 2. `changer`: numbered for a record changer (45s), where
    side 4 of 2 discs is the back of disc 1. None when it cannot be told."""
    side = side.upper()
    m = re.match(r"^(\d{1,2})([A-Z])$", side)
    if m:
        return int(m.group(1)) if 1 <= int(m.group(1)) <= discs else None
    if side.isdigit():
        n = int(side)
        if not 1 <= n <= 2 * discs:
            return None
        return min(n, 2 * discs + 1 - n) if changer else (n + 1) // 2
    if len(side) == 1 and side.isalpha():
        letters = [s for s in sides if len(s) == 1] or [chr(65 + i) for i in range(2 * discs)]
        if side in letters:
            return letters.index(side) // 2 + 1
    return None


def seen(text: str, reads: list[dict], catno: str = "", title: str = "") -> dict:
    """What a label says about its place in a set: {"sides": [...], "discs": [...],
    "of": n, "glued": [...], "parts": [...], "prefix": [...]} (empty when it says nothing).

    "sides" are clear side marks ("Side 3", a catalog number ending "-C"). The weaker
    marks are kept apart, for sides_read to weigh: "glued" ("SIDE7" as one OCR token),
    "parts" ("PART 3", but never a "Part 3" that is in the record's or the read's song
    title) and "prefix" (the 3 of a Capitol-style "F3-182")."""
    blob = " ".join([text or "", catno or ""]
                    + [" ".join(str(r.get(k) or "") for k in
                                ("title", "other_text", "catalog_number"))
                       for r in reads or []])
    titles = " ".join([title or ""] + [str(r.get("title") or "") for r in reads or []])
    in_titles = set(PART.findall(titles))
    sides = list(dict.fromkeys(s.upper() for s in SIDE.findall(blob)))
    weak = {"glued": [s.upper() for s in GLUED.findall(blob)],
            "parts": [n for n in PART.findall(blob) if n not in in_titles],
            "prefix": PREFIX.findall(blob)}
    discs, of = [], 0
    for d, n in DISC.findall(blob):
        discs.append(int(d))
        of = max(of, int(n or 0))
    m = SUFFIX.search((catno or "").strip())
    if m:
        sides.append(m.group(1).upper())
    return {"sides": list(dict.fromkeys(sides)), "discs": list(dict.fromkeys(discs)), "of": of,
            **{k: list(dict.fromkeys(v)) for k, v in weak.items()}}


def sides_read(s: dict | None, discs: int = 0) -> list[str]:
    """The sides a label shows, as far as they can be trusted.

    For a record Discogs lists as a set of `discs` (> 0), every mark counts, weak ones too,
    if its number is a side the set has (no higher than 2 x discs). For a record Discogs
    lists alone (discs 0), only clear marks count: a separated "Side n" no higher than
    MAX_LABEL_SIDE, a side letter, or a "PART n" that the catalog prefix agrees with."""
    s = s or {}
    if discs:
        marks = [*s.get("sides", []), *s.get("glued", []), *s.get("parts", []),
                 *s.get("prefix", [])]
        top = 2 * discs
    else:
        marks = [*s.get("sides", []),
                 *(n for n in s.get("parts", []) if n in s.get("prefix", []))]
        top = MAX_LABEL_SIDE
    return list(dict.fromkeys(x for x in marks if not x.isdigit() or 1 <= int(x) <= top))


def hint(s: dict) -> bool:
    """The label alone says "one disc of several": a side past B or 2 ("Side 3", "Side C"),
    a second disc, or "of 2"."""
    return (any(x in "CDEFGH" or (x.isdigit() and int(x) >= 3) for x in sides_read(s))
            or any(d >= 2 for d in s.get("discs", [])) or s.get("of", 0) >= 2)


def mark(client: Client, p, pressings: int = 3) -> None:
    """Fill p.set (Discogs) and p.set_seen (the label) for one priced record. A release is
    a set when Discogs says it has 2+ vinyl discs. A master is one when most of its common
    pressings (the ones its price came from, up to `pressings`) are: a single-LP album
    whose most-owned pressing happens to be a 2-LP reissue is not flagged."""
    p.set_seen = seen(p.text, p.reads, p.catno, p.title)
    ids = [p.id] if p.kind == "release" else list(p.common_ids[:pressings])
    found = []
    for rid in ids:
        try:
            found.append(info(discogs_details(client, rid)))
        except DiscogsError:
            continue
    multi = [f for f in found if f]
    if multi and 2 * len(multi) > len(found):
        p.set = min(multi, key=lambda f: f["discs"])  # the fewest discs any of them has


def set_pass(client: Client, out: list, log, pressings: int = 3) -> None:
    """Mark every sure record (cached release requests: one per release, up to
    `pressings` per master; pricing and Good listen read most of them already)."""
    for p in out:
        if not p.check:
            mark(client, p, pressings)
    log(f"sets: {sum(bool(p.set) for p in out)} of {len(out)} records are multi-disc "
        f"({client.requests} requests)")


# ---- the visit: which discs of each set were seen ---------------------------------------

def annotate(rows: list[tuple[str, str, str, dict]]) -> None:
    """rows: (job kind, crate label, job id, record) for every record of a visit (or one
    crate). Sets each set record's set_badge, set_line, set_missing and set_rows (its
    companions: the same set seen elsewhere in the visit), in place."""
    groups: dict[tuple, list[tuple[str, str, str, dict]]] = {}
    printed: dict[str, list[tuple[str, str, dict, dict]]] = {}  # by the label's own numbers
    for kind, where, job, r in rows:
        for k in ("set_badge", "set_line", "set_missing", "set_rows", "set_hint", "set_sides",
                  "set_label", "set_state"):
            r.pop(k, None)
        s = r.get("set") or {}
        if s.get("discs", 0) >= 2:
            groups.setdefault((r.get("kind"), str(r.get("id"))), []).append((kind, where, job, r))
        elif kind == "45" and (c := coupled(r.get("text") or "")):
            printed.setdefault(c["number"], []).append((where, job, r, c))
        elif hint(r.get("set_seen") or {"sides": [], "discs": [], "of": 0}):
            r["set_hint"] = True
            r["set_badge"] = "SET?"
            r["set_sides"] = sides_read(r["set_seen"])
            r["set_line"] = ("Part of a set: the label says ("
                             + label_words(r["set_seen"]) + "), Discogs lists this record "
                             "alone. Check for its other discs.")
    for number, discs in printed.items():
        _printed(number, discs)
    for members in groups.values():
        s = members[0][3]["set"]
        n = int(s["discs"])
        got: set[int] = set()
        own: list[list[int]] = []
        for kind, _, _, r in members:
            ss = r.get("set_seen") or {}
            r["set_sides"] = sides_read(ss, n)
            mine = {d for d in ss.get("discs", []) if 1 <= d <= n}
            mine |= {d for d in (disc_of(x, s.get("sides") or [], n, kind == "45")
                                 for x in r["set_sides"]) if d}
            own.append(sorted(mine))
            got |= mine
        sleeved = all(kind != "45" for kind, _, _, _ in members)
        for (_, _, _, r), mine in zip(members, own):
            r["set_rows"] = [{"where": w, "t": x.get("t"), "job": j,
                              "open": f"{x.get('kind')}-{x.get('id')}",
                              "sides": label_words(x.get("set_seen"), n)}
                             for _, w, j, x in members if x is not r]
            if sleeved:  # an LP set in a gatefold or box: its discs cannot be seen
                r["set_badge"] = f"{n}-DISC SET"
                r["set_line"] = (f"{n}-disc {'box set' if s.get('box') else 'set'}; price is for "
                                 f"the complete set. Check all {n} discs are inside.")
                r["set_missing"] = False
                continue
            _state(r, mine[0] if len(mine) == 1 else 0, n, got)
            r["set_line"] += (" Price is for the complete set"
                              + (", not this disc alone." if r["set_missing"] else "."))


def owned(rows: list[tuple[str, str, str, dict]]) -> list[str]:
    """For each of a person's own records: "Set complete: you have both discs" when every disc
    of its set is among them, from whatever visits, "Set incomplete: missing disc 1" when not,
    and "" when it is no set. An LP set in one sleeve is never
    called complete: its discs cannot be seen."""
    mine = [(k, w, j, dict(r)) for k, w, j, r in rows]
    annotate(mine)
    out = []
    for *_, r in mine:
        n = int(r["set_badge"].split()[-1]) if r.get("set_state") == "complete" else 0
        lost = (r.get("set_line") or "").partition("Missing: ")[2].partition(".")[0] if (
            r.get("set_state") == "incomplete") else ""
        out.append(f"Set complete: you have {'both' if n == 2 else f'all {n}'} discs" if n else
                   f"Set incomplete: missing {lost}" if lost else "")
    return out


def _state(r: dict, disc: int, n: int, got: set[int]) -> None:
    """The set words of one disc: "Disc 2 of 2 · set complete: both discs seen in this
    visit." or "Disc 2 of 3 · set incomplete. Missing: disc 1, disc 3." The box or folder is
    never mentioned: nothing in the app can tell whether it was filmed."""
    head = f"Disc {disc} of {n}" if disc and n else "Part of a set" + (
        f" of {n} discs" if n else f" (disc {disc})" if disc else "")
    missing = [d for d in range(1, n + 1) if d not in got]
    if n and not missing:
        r["set_badge"], r["set_missing"], r["set_state"] = f"SET · ALL {n}", False, "complete"
        r["set_line"] = (f"{head} · set complete: {'both' if n == 2 else f'all {n}'} discs seen "
                         "in this visit.")
        return
    r["set_missing"], r["flip"] = True, False
    if not n:  # how many there are is not known: neither complete nor incomplete
        r["set_badge"], r["set_line"] = "SET?", f"{head}. How many discs it has is not known."
        return
    r["set_badge"], r["set_state"] = f"SET · {len(got) or 1} OF {n}", "incomplete"
    lost = ", ".join(f"disc {d}" for d in missing) if got else (
        f"the other {n - 1}" if n > 2 else "the other disc")
    r["set_line"] = f"{head} · set incomplete. Missing: {lost}."


def _printed(number: str, discs: list[tuple[str, str, dict, dict]]) -> None:
    """Discs whose labels print their own disc and side number of one set, whatever Discogs
    lists them as. The facts are the disc's, so a corrected name keeps them ("set_label")."""
    n = max(c["of"] for _, _, _, c in discs)
    got = {c["disc"] for _, _, _, c in discs}
    for _, _, r, c in discs:
        r["set_label"], r["set_sides"] = True, [str(c["side"])]
        r["set_rows"] = [{"where": w, "t": x.get("t"), "job": j,
                          "open": f"{x.get('kind')}-{x.get('id')}",
                          "sides": f"disc {o['disc']}, side {o['side']}"}
                         for w, j, x, o in discs if o["disc"] != c["disc"]]
        _state(r, c["disc"], n, got)


def label_words(s: dict | None, discs: int = 0) -> str:
    s = s or {}
    parts = ([f"side {x}" for x in sides_read(s, discs)]
             + [f"disc {d}" for d in s.get("discs", [])])
    if s.get("of"):
        parts.append(f"of {s['of']}")
    return ", ".join(parts) or "nothing read"
