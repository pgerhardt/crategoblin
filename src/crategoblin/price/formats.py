"""Which vinyl a record counts as, so naming and pricing stay on the kind in the crate.

Discogs describes a vinyl release with words like 'LP, Album, Stereo' or '7", 45 RPM,
Single'. `kind` turns those into one of: 'LP' (an album: marked LP, or a 12"/10" marked
Album or Compilation, or with no size and not called a single or EP), '7"', '10"',
'12"' (singles, EPs and maxis of that size) or 'other' (a single of no stated size). [formats] allowed in config.toml says which kinds are named and priced: LP by
default; a 45s mode adds '7"'. CD, cassette, 8-track, reel, file and flexi are never
vinyl, so they are never allowed.
"""
from __future__ import annotations

import re

ALBUM = {"LP", "Album", "Compilation", "Comp"}
SHORT = {"Single", "EP", "Maxi-Single", "Mini-Album"}  # with no size given: not an LP
SIZES = ('7"', '10"', '12"')
DEFAULT = {"allowed": ["LP"], "skip": ["Test Pressing"]}


def words(desc: str | list[str] | None) -> set[str]:
    """The descriptions as a set, a count dropped ('2xLP' and '2×LP' are 'LP')."""
    ws = desc if isinstance(desc, list) else (desc or "").split(",")
    return {re.sub(r"^\d+\s*[x×]\s*", "", w.strip()) for w in ws if w.strip()}


def kind(desc: str | list[str] | None) -> str:
    w = words(desc)
    if "LP" in w:
        return "LP"
    size = next((s for s in SIZES if s in w), "")
    if w & ALBUM and size != '7"':
        return "LP"
    if size:
        return size
    return "other" if w & SHORT else "LP"  # no size and not a single: an album of the LP era


def ok(desc, cfg: dict | None = None) -> bool:
    """A vinyl release's descriptions are of an allowed kind (and not a skipped one)."""
    cfg = cfg or DEFAULT
    if words(desc) & set(cfg.get("skip", DEFAULT["skip"])):
        return False
    return kind(desc) in set(cfg.get("allowed", DEFAULT["allowed"]))


def version_ok(ver: dict, cfg: dict | None = None) -> bool:
    """One entry of a master's versions list (Discogs API): vinyl, of an allowed kind."""
    majors = ver.get("major_formats")
    if majors is not None and "Vinyl" not in majors:
        return False
    fmt = ver.get("format") or ""
    if majors is None and not any(s in fmt for s in ("LP", "Vinyl", *SIZES)):
        return False
    return ok(fmt, cfg)


def for_versions(versions: list[dict], cfg: dict | None = None) -> dict | None:
    """The table to judge a master's versions by: [formats] itself, or, when none of them is
    of an allowed kind, the same with the kinds of `else` (a 12-inch single in an LP crate)."""
    other = (cfg or {}).get("else")
    if not other or any(version_ok(v, {**cfg, "skip": []}) for v in versions):
        return cfg
    return {**cfg, "allowed": list(other)}


def release_ok(rel: dict, cfg: dict | None = None) -> bool:
    """A full release (Discogs API): has a vinyl format of an allowed kind."""
    fs = [f for f in rel.get("formats") or [] if f.get("name") == "Vinyl"]
    if (cfg or {}).get("else"):
        cfg = {**cfg, "allowed": [*cfg.get("allowed", []), *cfg["else"]]}
    return any(ok(f.get("descriptions") or [], cfg) for f in fs)
