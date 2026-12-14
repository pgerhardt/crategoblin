"""For you (early version): Good listen, lifted by how well a record fits the listener's
own Discogs collection and want list.

A taste profile counts the artists, labels, styles, genres and decades of the records a
person owns or wants (read-only). A record's For you score is its Good listen score plus a
lift for each overlap, strongest for the same artist, then label, style, genre and decade:

    for_you = good_listen + sum(weight[k] * min(1, count[k] / full))

times (1 - the share of the records being ranked that carry it, from common_min
records up): a label or decade half the bins share lifts half as much. count[k] is how many of the person's records share that artist (label, best style,
...) and `full` is the count at which an overlap gives its whole weight. Weights are
[for_you] tunables in config.toml. A record the person already owns is not a pick; it is
marked "You own this" instead. With a small collection most records get no lift at all,
so For you then reads mostly like Good listen.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

KINDS = ("artist", "label", "style", "genre", "decade")
DEFAULTS = {"artist": 0.6, "label": 0.3, "style": 0.25, "genre": 0.1, "decade": 0.1,
            "full": 3, "common_min": 30}
_NUM = re.compile(r"\s*\(\d+\)$")      # Discogs' "Mantovani (2)" disambiguation
_ANON = {"various", "unknown artist", "no artist"}


def norm(name: str) -> str:
    return re.sub(r"\s+", " ", _NUM.sub("", str(name or "")).strip().lower())


def decade(year) -> str:
    try:
        y = int(year)
    except (TypeError, ValueError):
        return ""
    return f"{y // 10 * 10}s" if y > 1900 else ""


@dataclass
class Taste:
    """What a record is, for matching: names normalized."""
    artists: set[str] = field(default_factory=set)
    labels: set[str] = field(default_factory=set)
    styles: set[str] = field(default_factory=set)
    genres: set[str] = field(default_factory=set)
    decade: str = ""


def taste_of(info: dict) -> Taste:
    """From a Discogs release (or a collection entry's basic_information)."""
    return Taste(
        artists={a for a in (norm(x.get("name")) for x in info.get("artists") or [])
                 if a and a not in _ANON},
        labels={lb for lb in (norm(x.get("name")) for x in info.get("labels") or [])
                if lb and lb not in ("not on label", "")},
        styles={norm(s) for s in info.get("styles") or [] if s},
        genres={norm(g) for g in info.get("genres") or [] if g},
        decade=decade(info.get("year")))


@dataclass
class Profile:
    counts: dict[str, Counter] = field(default_factory=lambda: {k: Counter() for k in KINDS})
    names: dict[tuple[str, str], str] = field(default_factory=dict)  # (kind, norm) -> shown
    own_masters: set[str] = field(default_factory=set)
    own_releases: set[str] = field(default_factory=set)
    records: int = 0

    @classmethod
    def build(cls, owned: list[dict], wants: list[dict] | None = None) -> Profile:
        """From collection and want-list entries as Discogs lists them."""
        p = cls()
        for e, mine in [(e, True) for e in owned] + [(e, False) for e in wants or []]:
            b = e.get("basic_information") or {}
            if mine:
                if b.get("master_id"):
                    p.own_masters.add(str(b["master_id"]))
                p.own_releases.add(str(e.get("id") or b.get("id") or ""))
            t = taste_of(b)
            p.records += 1
            for kind, vals in (("artist", t.artists), ("label", t.labels),
                               ("style", t.styles), ("genre", t.genres),
                               ("decade", {t.decade} - {""})):
                for v in vals:
                    p.counts[kind][v] += 1
            for x in b.get("artists") or []:
                p.names.setdefault(("artist", norm(x.get("name"))), _NUM.sub("", x["name"]))
            for x in b.get("labels") or []:
                p.names.setdefault(("label", norm(x.get("name"))), _NUM.sub("", x["name"]))
            for s in b.get("styles") or []:
                p.names.setdefault(("style", norm(s)), s)
            for g in b.get("genres") or []:
                p.names.setdefault(("genre", norm(g)), g)
        return p

    def owns(self, r: dict) -> bool:
        kind, rid = r.get("kind"), str(r.get("id"))
        master = rid if kind == "master" else str(r.get("master_of") or "")
        if r.get("renamed"):  # the owner named it: their entry, not the app's
            kind, rid, master = "release", str(r.get("fixed_release") or ""), str(
                r.get("fixed_master") or "")
        return (kind == "release" and rid in self.own_releases or
                bool(master) and master in self.own_masters or
                any(str(x) in self.own_releases for x in r.get("pressing_ids") or []))


def _artist_hits(t: Taste, record_artist: str, prof: Profile) -> tuple[int, str]:
    """The best-known artist of the record among the person's records: (count, name)."""
    best = (0, "")
    names = set(t.artists)
    if not names:  # no release details: whole-word match of a known artist in the name
        text = f" {norm(record_artist)} "
        names = {a for a in prof.counts["artist"] if a and f" {a} " in text}
    for a in names:
        n = prof.counts["artist"].get(a, 0)
        if n > best[0]:
            best = (n, prof.names.get(("artist", a), a))
    return best


def score(r: dict, t: Taste, prof: Profile, cfg: dict | None = None,
          common: dict[tuple[str, str], float] | None = None) -> tuple[float | None, str]:
    """(For you score, reason in a few words); (None, '') when it is no pick."""
    if r.get("good_listen") is None or r.get("check") or prof.owns(r):
        return None, ""
    w = {**DEFAULTS, **(cfg or {})}
    full = max(1.0, float(w["full"]))
    parts = []
    n, name = _artist_hits(t, r.get("artist") or "", prof)
    if n:
        parts.append((float(w["artist"]) * min(1.0, n / full), "artist", n, name))
    for kind, vals in (("label", t.labels), ("style", t.styles), ("genre", t.genres),
                       ("decade", {t.decade} - {""})):
        hits = [(prof.counts[kind].get(v, 0), v) for v in vals]
        n, v = max(hits, default=(0, ""))
        if n:
            # a label, style or decade most records in the bins share says little
            plain = 1.0 - (common or {}).get((kind, v), 0.0)
            parts.append((float(w[kind]) * min(1.0, n / full) * plain, kind, n,
                          prof.names.get((kind, v), v)))
    parts = [p for p in parts if p[0] > 0]
    lift = sum(p[0] for p in parts)
    return round(float(r["good_listen"]) + lift, 3), reason(max(parts, default=None))


def reason(part) -> str:
    if not part:
        return ""
    _, kind, n, name = part
    if kind == "artist":
        return f"Your records: {n} by {name}"
    if kind == "label":
        return f"Your records: {n} on {name}"
    if kind in ("style", "genre"):
        return f"Your records: {n} {name}"
    return f"Your records: {n} from the {name}"


def annotate(recs: list[dict], prof: Profile | None, info, cfg: dict | None = None
             ) -> list[dict]:
    """Set r["for_you"] / r["for_you_why"] and r["own_this"] on each record.
    `info(r)` gives the record's Discogs release details ({} when unknown)."""
    if prof is None:
        for r in recs:
            r.pop("for_you", None)
            r.pop("for_you_why", None)
        return recs
    tastes = [taste_of(info(r) or {}) for r in recs]
    common = commonness(tastes, int((cfg or {}).get("common_min", DEFAULTS["common_min"])))
    for r, t in zip(recs, tastes):
        if prof.owns(r):
            r["own_this"] = True
        r["for_you"], r["for_you_why"] = score(r, t, prof, cfg, common)
    return recs


def commonness(tastes: list[Taste], at_least: int) -> dict[tuple[str, str], float]:
    """Share of these records (with details) carrying each label, style, genre and
    decade; empty below `at_least` records (too few to say what is common)."""
    known = [t for t in tastes if t.labels or t.styles or t.genres or t.decade]
    if len(known) < max(1, at_least):
        return {}
    c: Counter = Counter()
    for t in known:
        for kind, vals in (("label", t.labels), ("style", t.styles), ("genre", t.genres),
                           ("decade", {t.decade} - {""})):
            c.update((kind, v) for v in vals)
    return {k: n / len(known) for k, n in c.items()}
