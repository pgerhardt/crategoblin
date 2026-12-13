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
"""
from __future__ import annotations

import re

from crategoblin.price.discogs import Client, DiscogsError

SIDE = re.compile(r"\bside\s*[:#-]?\s*([1-9]|[a-h])\b", re.IGNORECASE)
DISC = re.compile(r"\b(?:record|disc|disk)\s*(?:no\.?\s*|#\s*)?([1-9])(?:\s*of\s*([1-9]))?\b",
                  re.IGNORECASE)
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


def disc_of(side: str, sides: list[str], discs: int) -> int | None:
    """1-based disc of a side read off a label: "C" or "3" is disc 2 of a 2-LP set (two
    sides a disc), "2B" is disc 2. None when it cannot be told."""
    side = side.upper()
    m = re.match(r"^(\d{1,2})([A-Z])$", side)
    if m:
        return int(m.group(1)) if 1 <= int(m.group(1)) <= discs else None
    if side.isdigit():
        n = int(side)
        return (n + 1) // 2 if 1 <= n <= 2 * discs else None
    if len(side) == 1 and side.isalpha():
        letters = [s for s in sides if len(s) == 1] or [chr(65 + i) for i in range(2 * discs)]
        if side in letters:
            return letters.index(side) // 2 + 1
    return None


def seen(text: str, reads: list[dict], catno: str = "") -> dict:
    """What a label says about its place in a set: {"sides": [...], "discs": [...],
    "of": n} (empty lists when it says nothing)."""
    blob = " ".join([text or ""] + [" ".join(str(r.get(k) or "") for k in
                                              ("title", "other_text", "catalog_number"))
                                    for r in reads or []])
    sides = list(dict.fromkeys(s.upper() for s in SIDE.findall(blob)))
    discs, of = [], 0
    for d, n in DISC.findall(blob):
        discs.append(int(d))
        of = max(of, int(n or 0))
    m = SUFFIX.search((catno or "").strip())
    if m:
        sides.append(m.group(1).upper())
    return {"sides": list(dict.fromkeys(sides)), "discs": list(dict.fromkeys(discs)), "of": of}


def hint(s: dict) -> bool:
    """The label alone says "one disc of several": a side past B or 2 ("Side 3", "Side C"),
    a second disc, or "of 2"."""
    return (any(x in "CDEFGH" or (x.isdigit() and int(x) >= 3) for x in s["sides"])
            or any(d >= 2 for d in s["discs"]) or s["of"] >= 2)


def mark(client: Client, p, pressings: int = 3) -> None:
    """Fill p.set (Discogs) and p.set_seen (the label) for one priced record. A release is
    a set when Discogs says it has 2+ vinyl discs. A master is one when most of its common
    pressings (the ones its price came from, up to `pressings`) are: a single-LP album
    whose most-owned pressing happens to be a 2-LP reissue is not flagged."""
    p.set_seen = seen(p.text, p.reads, p.catno)
    ids = [p.id] if p.kind == "release" else list(p.common_ids[:pressings])
    found = []
    for rid in ids:
        try:
            found.append(info(client.release(rid)))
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
    for kind, where, job, r in rows:
        for k in ("set_badge", "set_line", "set_missing", "set_rows", "set_hint"):
            r.pop(k, None)
        s = r.get("set") or {}
        if s.get("discs", 0) >= 2:
            groups.setdefault((r.get("kind"), str(r.get("id"))), []).append((kind, where, job, r))
        elif hint(r.get("set_seen") or {"sides": [], "discs": [], "of": 0}):
            r["set_hint"] = True
            r["set_badge"] = "SET?"
            r["set_line"] = ("The label says this is one disc of a set ("
                             + label_words(r["set_seen"]) + "); Discogs lists this record "
                             "alone: check for its other discs.")
    for members in groups.values():
        s = members[0][3]["set"]
        n = int(s["discs"])
        got: set[int] = set()
        for _, _, _, r in members:
            ss = r.get("set_seen") or {}
            got |= {d for d in ss.get("discs", []) if 1 <= d <= n}
            got |= {d for d in (disc_of(x, s.get("sides") or [], n) for x in ss.get("sides", []))
                    if d}
        sleeved = all(kind != "45" for kind, _, _, _ in members)
        for _, _, _, r in members:
            r["set_rows"] = [{"where": w, "t": x.get("t"), "job": j,
                              "open": f"{x.get('kind')}-{x.get('id')}",
                              "sides": label_words(x.get("set_seen"))}
                             for _, w, j, x in members if x is not r]
            what = f"{n}-disc {'box set' if s.get('box') else 'set'}"
            if sleeved:  # an LP set in a gatefold or box: its discs cannot be seen
                r["set_badge"] = f"{n}-DISC SET"
                r["set_line"] = (f"{what}; price is for the complete set. Check all {n} "
                                 "discs are inside.")
                r["set_missing"] = False
                continue
            missing = [d for d in range(1, n + 1) if d not in got]
            if got and not missing:
                r["set_badge"] = f"SET · ALL {n}"
                r["set_line"] = (f"{what}; all {n} discs seen in this visit. Price is for "
                                 "the complete set.")
                r["set_missing"] = False
            else:
                have = len(got) or 1
                r["set_badge"] = f"SET · {have} OF {n}"
                seen_words = (", ".join(f"disc {d}" for d in sorted(got)) or
                              "one disc (which one could not be read)")
                not_seen = (", ".join(f"disc {d}" for d in missing) if got
                            else f"the other {n - 1}")
                r["set_line"] = (f"{what}; seen: {seen_words}; not seen: {not_seen}. Price "
                                 "is for the complete set, not this disc alone.")
                r["set_missing"] = True
            r["flip"] = False if r.get("set_missing") else r.get("flip")


def label_words(s: dict | None) -> str:
    s = s or {}
    parts = [f"side {x}" for x in s.get("sides", [])] + [f"disc {d}" for d in s.get("discs", [])]
    if s.get("of"):
        parts.append(f"of {s['of']}")
    return ", ".join(parts) or "nothing read"
