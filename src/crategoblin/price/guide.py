"""Guided pressing check (Pressing Check stage 2, pmg 2026-12-14 and 2026-12-19): for a record
whose pressing is open and where it matters (a Check pressing row), the checks a collector can
make at the bin, cheapest first, each the one that best splits the sought-after edition from
the rest, from what Discogs records about every pressing of the album (the versions list and
the release details in the dump). Tap or type; no pictures. It stops as soon as no
sought-after pressing remains, or all that remain are it, or nothing visible tells them apart.

A guide is a small tree, built once per album and sought-after edition and cached
(data/guides/MASTER-RELEASE.json):

    {"ask": "catno", "q": "...", "where": "spine or back", "typed": bool,
     "options": [{"label": "MG V-4001-2", "match": ["mgv40012"], "next": NODE}, ...],
     "unsure": NODE}                  # "Can't see it": the next check, this one left out
    {"end": "up" | "common" | "hold", "say": "..."}

The sought-after edition is the row's upside pressing and the pressings that are the same
edition in the data (same label and catalog number, pressed within `same_years` of it).
Only pressings a home-country bin plausibly holds are counted: home-country pressings that
are not promos, test pressings and the like (pressing.long_shot), plus the two editions shown.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from crategoblin.price.pressing import Pressing, _alnum, long_shot

VERSION = 4

# (key, cost, question, where to look). Cheapest first: what is on the jacket front, then the
# back and spine, then the record itself (pull it half out), then the runout (light needed).
CHECKS = {
    "label": (1, "Which label name is on the cover?", "front or back cover"),
    "sound": (1, "Does the cover say Mono or Stereo?", "front cover, top"),
    "catno": (2, "What catalog number is on the spine or back?", "spine or back cover"),
    "country": (2, "Where was it made?", "small print on the back, or the label"),
    "barcode": (2, "Is there a barcode on the back?", "back cover"),
    "disc": (3, "What colour is the label on the record?", "pull the record half out"),
    "vinyl": (3, "What colour is the vinyl?", "pull the record half out"),
    "runout": (5, "What is scratched in the runout, near the centre?", "type a few characters"),
}
COLOURS = ("black", "blue", "red", "green", "yellow", "orange", "purple", "pink", "white",
           "grey", "gray", "silver", "gold", "brown", "tan", "clear", "maroon", "turquoise")
UNKNOWN = None


def _k(s: str) -> str:
    """Letters and digits only, lower case: how typed answers are matched (sheet.js alnum)."""
    return _alnum(s or "").lower()


def disc_label(text: str) -> str | None:
    """'Blue Label', 'Grey Labels', 'orange label / black T' → 'blue' ... ; None if unsaid."""
    m = re.search(r"\b([a-z]+)(?:\s*/\s*[a-z]+)?\s+labels?\b", (text or "").lower())
    if m and m.group(1) in COLOURS:
        return "grey" if m.group(1) == "gray" else m.group(1)
    return None


def vinyl_colour(descriptions: list[str], text: str, year: int | None) -> str | None:
    """The colour of the disc: a colour word in the format text not naming the label; black
    when the data says nothing of a colour and the pressing is older than coloured vinyl's
    return (before 1990); None when unknown."""
    low = re.sub(r"\b[a-z]+(?:\s*/\s*[a-z]+)?\s+labels?\b", " ", (text or "").lower())
    m = re.search(r"\b(" + "|".join(COLOURS) + r")\b", low)  # the first colour said
    if m:
        return "grey" if m.group(1) == "gray" else m.group(1)
    if any(d.lower() in ("coloured", "colored") for d in descriptions):
        return None
    return "black" if year and year < 1990 else None


def facts(q: Pressing, d: dict | None) -> dict:
    """What a collector could check on one pressing, from Discogs: each value, or None when
    Discogs does not say (then any answer keeps it in)."""
    d = d or {}
    fmts = d.get("formats") or []
    descs = [x for f in fmts for x in (f.get("descriptions") or [])]
    text = ", ".join(str(f.get("text") or "") for f in fmts)
    ids = d.get("identifiers") or []
    codes = [str(i.get("value") or "") for i in ids if i.get("type") == "Barcode"
             and _k(str(i.get("value") or "")) not in ("", "none")]
    runout = [str(i.get("value") or "") for i in ids if i.get("type") == "Matrix / Runout"]
    sound = next((s.lower() for s in ("Mono", "Stereo") if s.lower() in
                  [x.strip().lower() for x in (q.fmt or "").split(",")] + [x.lower() for x in descs]),
                 None)
    if codes:
        barcode = "yes"
    elif q.year and q.year < 1975:  # before UPC barcodes were printed on records
        barcode = "no"
    else:
        barcode = None
    return {"label": _k(q.label) or None, "catno": _k(q.catno) or None,
            "sound": sound, "country": q.country or None, "barcode": barcode,
            "disc": disc_label(text), "vinyl": vinyl_colour(descs, text, q.year),
            "runout": [_k(r) for r in runout if len(_k(r)) >= 4] or None}


def same_edition(q: Pressing, up: Pressing, years: int, common_id: str = "") -> bool:
    """`q` is the sought-after edition: it, or a pressing with its label, catalog number and
    country pressed within `years` of it (never the common edition shown beside it)."""
    if q.id == up.id:
        return True
    return (q.id != common_id and _alnum(q.label) == _alnum(up.label) and bool(_alnum(q.catno))
            and _alnum(q.catno) == _alnum(up.catno) and (q.country or "") == (up.country or "")
            and (not q.year or not up.year or q.year <= up.year + years))


def pool(pressings: list[Pressing], up: Pressing, common: Pressing | None,
         cfg: dict) -> list[Pressing]:
    """The pressings this copy could be: what a home-country bin holds, and the two shown."""
    keep = {up.id, common.id if common else ""}
    return [q for q in pressings if q.id in keep or not long_shot(q, cfg)]


def _value(f: dict, key: str):
    v = f.get(key)
    return tuple(v) if isinstance(v, list) else v


def _split(cands: list[dict], key: str) -> dict:
    """Answer → the candidates that answer leaves (unknowns stay in every group)."""
    vals = dict.fromkeys(v for c in cands if (v := _value(c["f"], key)) is not None)
    groups = {}
    for v in vals:
        groups[v] = [c for c in cands if _value(c["f"], key) is None or _value(c["f"], key) == v]
    return groups


def _mixed(cands: list[dict]) -> float:
    ups = [c for c in cands if c["up"]]
    return float(sum(c["w"] for c in cands)) if ups and len(ups) < len(cands) else 0.0


def _gain(cands: list[dict], key: str) -> float:
    groups = _split(cands, key)
    if len(groups) < 2:
        return 0.0
    total = sum(c["w"] for c in cands)
    after = 0.0
    for g in groups.values():
        p = sum(c["w"] for c in g) / max(1.0, sum(sum(c["w"] for c in h) for h in groups.values()))
        after += p * _mixed(g)
    return (_mixed(cands) - after) / max(total, 1.0)


def ends(up_name: str, common_name: str) -> dict:
    """What the guide says at its end, by outcome ({n}: share of copies owned, in %)."""
    return {"up": f"That's the {up_name}.",
            "likely": f"Almost surely the {up_name}: {{n}}% of the copies owned that look like "
                      f"this are it (a later pressing looks the same in Discogs' data).",
            "common": f"Not the {up_name}: priced as the {common_name}.",
            "unlikely": f"Almost surely not the {up_name}: priced as the {common_name}.",
            "hold": f"Nothing you can see tells these apart in Discogs' data: {{n}}% of the "
                    f"copies owned that look like this are the {up_name}. Hold it for a closer look.",
            "none": "No pressing Discogs lists matches that. Priced as the common copies."}


def outcome(share: float | None, sure: float) -> str:
    """up / likely / hold / unlikely / common / none, from the sought-after share."""
    if share is None:
        return "none"
    if share >= 1.0:
        return "up"
    if share <= 0.0:
        return "common"
    if share >= sure:
        return "likely"
    if share <= 1.0 - sure:
        return "unlikely"
    return "hold"


def _end(cands: list[dict], up_name: str, common_name: str, sure: float = 0.9) -> dict:
    share = (sum(c["w"] for c in cands if c["up"]) / sum(c["w"] for c in cands)) if cands else None
    o = outcome(share, sure)
    say = ends(up_name, common_name)[o].replace("{n}", str(round((share or 0) * 100)))
    end = {"up": "up", "likely": "up", "common": "common", "unlikely": "common", "none": "common",
           "hold": "hold"}[o]
    return {"end": end, "say": say, "share": None if share is None else round(share, 3)}


def _label(key: str, v, cands: list[dict]) -> str:
    if key == "catno":
        return next((c["q"].catno for c in cands if c["f"]["catno"] == v), str(v))
    if key == "label":
        return next((c["q"].label for c in cands if c["f"]["label"] == v), str(v))
    if key == "barcode":
        return "Yes, a barcode" if v == "yes" else "No barcode"
    if key == "country":
        return str(v)
    return str(v).capitalize()


def _node(cands: list[dict], asked: frozenset, up_name: str, common_name: str,
          depth: int, cfg: dict) -> dict:
    sure = float(cfg.get("guide_sure_share", 0.9))
    if not _mixed(cands) or depth >= int(cfg.get("guide_depth", 4)):
        return _end(cands, up_name, common_name, sure)
    best, best_score = None, 0.0
    for key, (cost, _q, _where) in CHECKS.items():
        if key in asked:
            continue
        g = _gain(cands, key)
        if g >= float(cfg.get("guide_min_gain", 0.05)) and g / cost > best_score:
            best, best_score = key, g / cost
    if best is None:
        return _end(cands, up_name, common_name, sure)
    cost, q, where = CHECKS[best]
    if best == "runout":  # typed: the page keeps the pressings whose runout has what was typed
        return {"ask": best, "q": q, "where": where, "typed": True,
                "runouts": [{"m": list(c["f"]["runout"] or []), "up": c["up"], "w": c["w"]}
                            for c in cands],
                "sure": sure, "ends": ends(up_name, common_name),
                "unsure": _node(cands, asked | {best}, up_name, common_name, depth + 1, cfg)}
    groups = _split(cands, best)
    ranked = sorted(groups.items(), key=lambda kv: -sum(c["w"] for c in kv[1]))
    shown = ranked[: int(cfg.get("guide_options", 6))]
    options = []
    for v, g in shown:
        opt = {"label": _label(best, v, g),
               "next": _node(g, asked | {best}, up_name, common_name, depth + 1, cfg)}
        if best == "catno":
            opt["match"] = [v]
        options.append(opt)
    rest = [c for v, g in ranked[len(shown):] for c in g]
    node = {"ask": best, "q": q, "where": where, "typed": best == "catno",
            "options": options,
            "unsure": _node(cands, asked | {best}, up_name, common_name, depth + 1, cfg)}
    if rest:
        node["more"] = _end(rest, up_name, common_name, sure)
    return node


def sought(q: Pressing, up: Pressing, common: Pressing | None, years: int, cfg: dict,
           value=None) -> bool:
    """`q` counts as the sought-after edition: the upside pressing itself, or one of the same
    edition (same_edition) whose own sold-based figure (`value`, Discogs' price suggestion)
    is at least `guide_up_share` of the upside's. A twin with no figure does not count: the
    guide never promises a price Discogs does not back (The Diamonds: five US Wing MGW 12114
    entries, only one of them sold-based at $30)."""
    if q.id == up.id:
        return True
    if not same_edition(q, up, years, common.id if common else ""):
        return False
    if value is None or up.sold is None:
        return value is None  # no way to ask: the edition as a whole
    v = value(q)
    return v is not None and v >= float(cfg.get("guide_up_share", 0.5)) * up.sold


def build(pressings: list[Pressing], up: Pressing, common: Pressing | None,
          release: callable, cfg: dict, up_name: str = "", common_name: str = "",
          value=None) -> dict | None:
    """The guide for one album and its sought-after edition; None when no check at the bin can
    tell the sought-after edition from the rest (then the row keeps its two editions).
    `value(q)`: a pressing's sold-based figure (asked only of the sought-after one's twins)."""
    years = int(cfg.get("guide_same_years", 2))
    cands = []
    for q in pool(pressings, up, common, cfg):
        d = release(q.id) or {}
        cands.append({"q": q, "f": facts(q, d), "w": q.have + 1,
                      "up": sought(q, up, common, years, cfg, value)})
    if not any(c["up"] for c in cands):
        return None
    tree = _node(cands, frozenset(), up_name or "sought-after pressing",
                 common_name or "common copies", 0, cfg)
    if "end" in tree:
        return None
    return {"version": VERSION, "up": up.id, "common": common.id if common else "",
            "pressings": len(cands), "same": sum(c["up"] for c in cands), "tree": tree}


RUN_FILE = "guides.json"  # in a run folder: {row key: guide} for its Check pressing rows


def display(e: dict) -> str:
    """An edition's name for the guide: '1974 original (Audio House AHSPL 113L74)', or
    'A&M Records SP-5061' when its name is already part of what tells it apart."""
    name, tell = str(e.get("name") or ""), str(e.get("choice") or "")
    if tell and name and name in tell:
        return tell
    return f"{name} ({tell})" if tell and tell not in name else name or tell


def option_of(r: dict, variant: dict | None) -> dict | None:
    """For the guide on demand: the dearest notable pressing of the album the crate's variants
    found (a promo only when no plain one is dearer than the common copy)."""
    opts = [o for o in (variant or {}).get("options") or []
            if str((variant or {}).get("id")) == str(r.get("id")) and o.get("editions")]
    plain = [o for o in opts if not o.get("kind")]
    return max(plain or opts, key=lambda o: o.get("value") or 0) if opts else None


def long_shot_of(o: dict | None, home: list[str]) -> str:
    """What makes the guide's dearer pressing a long shot in a bin here ('' when it is not):
    'promo', or its country (a foreign pressing)."""
    if not o:
        return ""
    if o.get("kind") == "promo":
        return "promo"
    c = o.get("country") or ""
    return c if c and not any(c == h or c.startswith(h) for h in home) else ""


def editions_of(r: dict, variant: dict | None) -> dict[str, dict]:
    """The two editions a guide tells apart, by role: an open Check pressing row's own; else,
    for the guide on demand, the dearest notable pressing of the album the crate's variants
    found (run/variants.json; a promo only when nothing else is dearer than the common copy)."""
    if r.get("check_pressing") and r.get("editions"):
        return {e.get("role"): e for e in r["editions"]}
    o = option_of(r, variant)
    return {e.get("role"): e for e in o["editions"]} if o else {}


def for_row(r: dict, pressings: list[Pressing], release, cfg: dict, root: Path,
            value=None, variant: dict | None = None) -> dict | None:
    """The guide of one row, from the album's cache when built before: an open Check pressing
    row's, or (with `variant`) the one on demand. A guide with no tree says no check at the
    bin tells the two apart in Discogs' data; None when there is nothing to tell apart."""
    if r.get("kind") != "master" or r.get("check") or r.get("renamed"):
        return None
    eds = editions_of(r, variant)
    if "up" not in eds:
        return None
    up_id = str(eds["up"]["id"])
    open_row = bool(r.get("check_pressing") and r.get("editions"))
    shot = "" if open_row else long_shot_of(option_of(r, variant),
                                            list(cfg.get("home_countries") or ["US"]))
    hit = load(root, r["id"], up_id)
    if hit is not None:
        return {**hit, "shot": shot, "master": str(r["id"])}
    up = next((q for q in pressings if q.id == up_id), None)
    common_id = str((eds.get("common") or {}).get("id") or "")
    common = next((q for q in pressings if q.id == common_id), None)
    if up is None:
        return None
    up.sold = eds["up"].get("sold")
    up_name = display(eds["up"])
    common_name = display(eds["common"]) if "common" in eds else ""
    g = build(pressings, up, common, release, cfg, up_name, common_name, value) or {
        "version": VERSION, "up": up_id, "common": common_id, "tree": None}
    g.update(master=str(r["id"]), up_name=up_name, common_name=common_name,
             up_price=eds["up"].get("sold"), common_price=(eds.get("common") or {}).get("sold"),
             grade=eds["up"].get("grade") or "")
    save(root, r["id"], up_id, g)
    return {**g, "shot": shot, "master": str(r["id"])}


def attach(run: Path, recs: list[dict], on: bool, tells: dict | None = None) -> None:
    """r["guide"]: the guide of each open Check pressing row whose sought-after edition it
    is (run/guides.json), shown in its place; r["guide_any"]: the guide on demand of any
    other row of an album with a dearer pressing, behind a quiet link. `tells`: the owner's
    own tells, by master id (tells_for), shown in both."""
    if not on:
        return
    try:
        got = json.loads((run / RUN_FILE).read_text())
    except (OSError, ValueError):
        return
    for r in recs:
        g = got.get(f"{float(r['t']):.1f}")
        if not g or r.get("check"):
            continue
        # the album shown: the owner's pick (Fix match, an album not a pressing), else the row's
        picked = r.get("renamed") and r.get("fixed_master") and "/sell/list" in (r.get("fixed_url") or "")
        album = str(r.get("fixed_master")) if picked else (
            str(r.get("id")) if r.get("kind") == "master" and not r.get("renamed") else "")
        if not album or str(g.get("master") or album) != album:
            continue
        up_ids = {str(e.get("id")) for e in r.get("editions") or [] if e.get("role") == "up"}
        own = (tells or {}).get(album) or []
        view = {"tree": g.get("tree"), "up": str(g.get("up")), "common": str(g.get("common") or ""),
                "up_name": g.get("up_name") or "", "common_name": g.get("common_name") or "",
                "up_price": g.get("up_price"), "common_price": g.get("common_price"),
                "grade": g.get("grade") or "", "shot": g.get("shot") or "",
                # on demand the common side is the row as priced: its own figure and kind
                "row_price": r.get("value"), "row_source": r.get("source") or "",
                "tells": [t["text"] for t in own]}
        if r.get("check_pressing") and str(g.get("up")) in up_ids:
            if g.get("tree"):
                r["guide"] = view
        elif not r.get("check_pressing"):
            r["guide_any"] = view


TELLS = "tells.json"  # data/guides/tells.json: {master id: [{text, who, at}]}, who = a hash


def _who(owner: str) -> str:
    import hashlib

    return hashlib.sha256(owner.encode()).hexdigest()[:16]


def tells_for(root: Path, owner: str) -> dict[str, list[dict]]:
    """An owner's own tells by master id: what they look at to tell an album's pressings apart."""
    try:
        got = json.loads((root / "data" / "guides" / TELLS).read_text())
    except (OSError, ValueError):
        return {}
    me = _who(owner)
    return {m: [t for t in ts if t.get("who") == me] for m, ts in got.items()
            if any(t.get("who") == me for t in ts)}


def add_tell(root: Path, owner: str, master_id, text: str, at: float) -> list[dict]:
    """Keep one more tell of the owner's for an album (the same text once); theirs, after."""
    f = root / "data" / "guides" / TELLS
    try:
        got = json.loads(f.read_text())
    except (OSError, ValueError):
        got = {}
    text = " ".join(text.split())[:300]
    ts = got.setdefault(str(master_id), [])
    me = _who(owner)
    if text and not any(t.get("who") == me and t["text"] == text for t in ts):
        ts.append({"text": text, "who": me, "at": at})
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(got, indent=1))
    tmp.replace(f)
    return [t for t in ts if t.get("who") == me]


def path(root: Path, master_id, up_id) -> Path:
    return root / "data" / "guides" / f"{master_id}-{up_id}.json"


def load(root: Path, master_id, up_id) -> dict | None:
    try:
        g = json.loads(path(root, master_id, up_id).read_text())
    except (OSError, ValueError):
        return None
    return g if g.get("version") == VERSION and "up_name" in g else None


def save(root: Path, master_id, up_id, g: dict) -> None:
    f = path(root, master_id, up_id)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(g, indent=1))
    tmp.replace(f)


def checks(tree: dict) -> int:
    """The most checks a path through the guide asks."""
    if "end" in tree:
        return 0
    return 1 + max([checks(o["next"]) for o in tree.get("options", [])] + [checks(tree["unsure"])])
