"""Gems: records that are good but never got popular, the reverse of Essentials.

pmg: "it surfaces good songs that never became popular or obscure cuts that are really
good ... the essence of what crate digging culture is all about". A gem is scored apart
from price and never sends an alert. Conservative on purpose: a few strong gems beat many
weak ones, and a record that is merely unpopular is not a gem.

Each gem gets one type, the strongest that fits (names in web/words.py, thresholds in
[gems] in config.toml):

- benitoite, loved but rare: rated high by the few who own it, few own it.
- tourmaline, odd mix: a rare pairing of genres or styles (both common on their own,
  seldom together on vinyl), and well rated.
- ruby, sampled: the gathered text says it was sampled (Discogs notes and the Wikipedia
  text the stories gather). Nothing is guessed; WhoSampled is never asked.
- opal, rediscovered: reissued only long after the original, and wanted well beyond its
  haves.
- garnet, hidden talent (a star on an obscure record): a famous name credited out of
  sight, as writer or under another name: the owner's rulings ([[gems.rulings]]: Peter &
  Gordon "Woman", written by Paul McCartney as "A. Smith"), and, when [gems.stars] auto is
  on, the rule in price/stars.py. A significance gem: it holds at any price. Its second line
  says who the star is (web/who.py, checked against Wikipedia and Discogs; none if unchecked).
- diamond, in the rough: well rated, wanted, few own it, by an artist with few records
  in the catalog, and no chart mention in the gathered Wikipedia text.

Everything comes from data already on the box: the cached Discogs release, the catalog
(release years per master), and a side table of genre and style counts built once from
the releases dump (`cg gems-build`, data/discogs/gems_tags.json). No network.
"""
from __future__ import annotations

import gzip
import json
import math
import re
import sqlite3
from collections import Counter
from collections.abc import Iterable, Iterator
from itertools import combinations
from pathlib import Path

FILE = "gems.json"
# hidden_talent: a star behind another name or not credited; star: one credited openly on
# somebody else's record (docs/hidden-stars.md)
SIGNALS = ("hidden_talent", "star", "sampled", "loved_rare", "odd_mix", "rediscovered", "rough")  # strongest first
SAMPLED = re.compile(r"\b(sampled|samples? (of|from) this|was sampled|interpolat\w+)\b", re.IGNORECASE)
CHART = re.compile(r"\b(billboard|hot 100|chart(ed|s)?|top (ten|10|40|forty)|number one|"
                   r"no\. ?1|peaked|hit single|gold record|platinum)\b", re.IGNORECASE)


# ---- the side table from the dump ------------------------------------------------------

def tags_of(genres: Iterable[str], styles: Iterable[str]) -> list[str]:
    """One list of tags: genres as 'g:Jazz', styles as 's:Disco' (a style and a genre can
    share a name: Latin, Pop ...)."""
    return sorted({f"g:{g}" for g in genres if g} | {f"s:{s}" for s in styles if s})


def parse(path: Path) -> Iterator[tuple[str, list[str], bool]]:
    """(group key, tags, notes say it was sampled) for each vinyl release of the dump;
    the key is the master (each album counts once) or the release when it has none."""
    from crategoblin.identify.catalog import _int, _records, _text

    for r in _records(path, "release"):
        if not any(f.get("name") == "Vinyl" for f in r.iterfind("formats/format")):
            continue
        mid = _int(_text(r, "master_id"))
        key = f"m{mid}" if mid else f"r{r.get('id')}"
        tags = tags_of([(g.text or "").strip() for g in r.iterfind("genres/genre")],
                       [(s.text or "").strip() for s in r.iterfind("styles/style")])
        notes = r.findtext("notes") or ""
        yield key, tags, bool(notes and SAMPLED.search(notes))


def build(dump: Path, out: Path, rows: Iterable[tuple] | None = None, log=print) -> dict:
    """Count each tag and each pair of tags once per album (master, or a lone release),
    and keep the albums whose notes mention a sample. Written as JSON to `out`."""
    seen: dict[str, tuple[str, ...]] = {}
    sampled: set[str] = set()
    n = 0
    for key, tags, smp in rows if rows is not None else parse(dump):
        n += 1
        if smp:
            sampled.add(key)
        if tags and key not in seen:  # the first pressing seen stands for the album
            seen[key] = tuple(tags)
        if n % 1_000_000 == 0:
            log(f"gems: {n:,} vinyl releases, {len(seen):,} albums")
    one: Counter = Counter()
    two: Counter = Counter()
    for tags in seen.values():
        one.update(tags)
        two.update("|".join(p) for p in combinations(tags, 2))
    data = {"albums": len(seen), "tags": dict(one), "pairs": dict(two),
            "sampled": sorted(sampled)}
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".building")
    with gzip.open(tmp, "wt") if out.suffix == ".gz" else tmp.open("w") as fh:
        json.dump(data, fh)
    tmp.replace(out)
    log(f"gems: {n:,} vinyl releases, {len(seen):,} albums, {len(two):,} pairs, "
        f"{len(sampled):,} with a sample note -> {out}")
    return data


def load_tags(path: Path) -> dict:
    try:
        with gzip.open(path, "rt") if path.suffix == ".gz" else path.open() as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return {"albums": 0, "tags": {}, "pairs": {}, "sampled": []}
    d["sampled"] = set(d.get("sampled") or [])
    return d


# ---- scoring ---------------------------------------------------------------------------

def rated(rating: float, votes: int, cfg: dict) -> float:
    """Vote-weighted rating: few votes pull toward the prior."""
    m, prior = float(cfg.get("m", 5)), float(cfg.get("prior", 3.6))
    return (votes * rating + m * prior) / (votes + m) if votes >= 0 else prior


def odd_pair(tags: list[str], table: dict, cfg: dict) -> tuple[str, str] | None:
    """The record's rarest pairing of two tags that are each common on their own:
    the pair seen together far less than chance would have it. None if none is odd."""
    albums = max(1, int(table.get("albums") or 0))
    one, two = table.get("tags") or {}, table.get("pairs") or {}
    common = int(cfg.get("odd_tag_min", 3000))
    best, low = None, None
    for a, b in combinations(sorted(tags), 2):
        na, nb = one.get(a, 0), one.get(b, 0)
        if na < common or nb < common:
            continue
        if a[2:] == b[2:]:
            continue  # 'g:Latin' with 's:Latin' is one thing said twice
        nab = two.get(f"{a}|{b}", 0)
        if nab > int(cfg.get("odd_pair_max", 400)):
            continue
        lift = (nab + 1) * albums / (na * nb)  # observed over expected
        if lift <= float(cfg.get("odd_lift_max", 0.2)) and (low is None or lift < low):
            best, low = (a[2:], b[2:]), lift
    return best


def reissue_gap(con: sqlite3.Connection | None, master_id) -> tuple[int | None, int | None]:
    """(first year, years until the next pressing) for a master, from the catalog."""
    if con is None or not master_id:
        return None, None
    try:
        years = sorted({y for (y,) in con.execute(
            "select year from releases where master_id = ? and year > 1800",
            (int(master_id),))})
    except (sqlite3.Error, TypeError, ValueError):
        return None, None
    if not years:
        return None, None
    return years[0], (years[1] - years[0]) if len(years) > 1 else None


def classify(f: dict, cfg: dict) -> dict[str, str] | None:
    """The gem signals a record has, {signal: one-line reason} (strongest first), or None
    when it is no gem.

    f: rating, votes, want, have, tags (tags_of), odd (odd_pair or None), sampled (bool),
    sample_src (where it was said), artist_masters, first_year, gap (years to the next
    pressing), wiki (gathered Wikipedia text or None), compilation (bool)."""
    if f.get("compilation"):
        return None
    votes, have, want = int(f.get("votes") or 0), int(f.get("have") or 0), int(f.get("want") or 0)
    r = rated(float(f.get("rating") or 0), votes, cfg)
    stars = f"Rated {float(f.get('rating') or 0):.1f} by {votes} owner{'s' if votes != 1 else ''}"
    owned = f"{have:,} have it"
    ratio = (want + 1) / (have + 1)
    found: dict[str, str] = {}
    good = r >= float(cfg.get("good", 3.9))
    if f.get("sampled") and good:
        found["sampled"] = f"Sampled ({f.get('sample_src') or 'notes'}) · {stars}"
    # loved and rare: few have it, or more collectors want it than have it
    if (votes >= int(cfg.get("loved_votes", 8)) and r >= float(cfg.get("loved", 4.3))
            and (have <= int(cfg.get("loved_have", 400))
                 or ratio >= float(cfg.get("loved_demand", 1.0)))):
        found["loved_rare"] = f"{stars} · {owned}"
    if f.get("odd") and good and votes >= int(cfg.get("odd_votes", 5)) and \
            have <= int(cfg.get("odd_have", 1500)):
        a, b = f["odd"]
        found["odd_mix"] = f"{a} meets {b} · {stars}"
    first, gap = f.get("first_year"), f.get("gap")
    if (gap is not None and gap >= int(cfg.get("reissue_gap", 15)) and good
            and ratio >= float(cfg.get("reissue_ratio", 1.5))
            and want >= int(cfg.get("reissue_want", 50))):
        found["rediscovered"] = f"{first} original, next pressed {first + gap} · {want:,} want, {owned}"
    wiki = f.get("wiki")
    charted = bool(wiki and CHART.search(wiki))
    if (not charted and votes >= int(cfg.get("rough_votes", 5)) and r >= float(cfg.get("rough", 4.0))
            and have <= int(cfg.get("rough_have", 250)) and ratio >= float(cfg.get("rough_ratio", 1.0))
            and int(f.get("artist_masters") or 0) <= int(cfg.get("rough_artist_max", 8))):
        found["rough"] = f"{stars} · {want:,} want, {owned} · never charted"
    return found or None


def gem_type(signals: dict, types: list[dict]) -> str:
    """The record's gem type: the first of `types` ([[gems.types]] in config.toml:
    key, name, colour, signal) whose signal it has; '' for a plain gem."""
    for t in types or []:
        if t.get("signal") in signals:
            return str(t.get("key") or "")
    return ""


def strength(f: dict, cfg: dict) -> float:
    """How strong a gem is, to order a Gems list: the rating, lifted by the share of
    collectors who want it over those who have it."""
    r = rated(float(f.get("rating") or 0), int(f.get("votes") or 0), cfg)
    want, have = int(f.get("want") or 0), int(f.get("have") or 0)
    return round(r + 0.3 * math.log10((want + 1) / (have + 1)) + 0.2 * math.log10(1 + want), 3)


def wiki_text(story_dir: Path, kind: str, rid) -> str | None:
    """The Wikipedia text the stories gathered for a record (the pages its story used,
    read from the stories' own cache), or None when it has no story or no page."""
    import hashlib

    try:
        d = json.loads((story_dir / f"{kind}-{rid}.json").read_text())
    except (OSError, ValueError):
        return None
    out = []
    for title in d.get("wiki") or []:
        params = {"action": "query", "prop": "extracts", "explaintext": 1, "redirects": 1,
                  "titles": title}
        key = hashlib.sha1(json.dumps(params, sort_keys=True).encode()).hexdigest()
        try:
            pages = json.loads((story_dir / "wiki" / f"{key}.json").read_text()
                               ).get("query", {}).get("pages") or []
        except (OSError, ValueError):
            continue
        out.append((pages[0].get("extract") if pages else "") or "")
    return " ".join(out) or None


def merge(recs: list[dict], run_dir: Path) -> list[dict]:
    """Add each record's gem fields from run/gems.json (in place)."""
    f = run_dir / FILE
    try:
        k = json.loads(f.read_text()) if f.exists() else {}
    except (OSError, ValueError):
        k = {}
    for r in recs:
        x = k.get(f"{r.get('kind')}-{r.get('id')}") or {}
        if x.get("gem"):
            for name in ("gem", "gem_type", "gem_why", "gem_score", "gem_signals", "gem_who"):
                r[name] = x.get(name)
    return recs


def ruled(r: dict, cfg: dict) -> dict[str, str]:
    """The owner's gem rulings for a sure record ([[gems.rulings]]: kind, id, signal, why),
    {signal: reason}. An unsure name never counts."""
    if r.get("check") or not r.get("id"):
        return {}
    return {str(x["signal"]): str(x["why"]) for x in cfg.get("rulings") or []
            if (str(x.get("kind")), str(x.get("id"))) == (str(r.get("kind")), str(r.get("id")))
            and x.get("signal") and x.get("why")}


def people(r: dict, cfg: dict) -> list[tuple[int, str]]:
    """(Discogs artist id, name) of the stars the owner's rulings name on this record."""
    return [(int(p["id"]), str(p["name"])) for x in cfg.get("rulings") or []
            if (str(x.get("kind")), str(x.get("id"))) == (str(r.get("kind")), str(r.get("id")))
            for p in x.get("people") or []]


def own_lines(r: dict, cfg: dict) -> dict[int, str]:
    """{artist id: the who-is line the owner saw when ruling} (people[].line), used as given."""
    return {int(p["id"]): str(p["line"]) for x in cfg.get("rulings") or []
            if (str(x.get("kind")), str(x.get("id"))) == (str(r.get("kind")), str(r.get("id")))
            for p in x.get("people") or [] if p.get("line")}


def who_lines(stars: list[tuple[int, str]], who) -> list[str]:
    """"Dr. John: Singer and pianist, known for ..." for each star with a checked line."""
    said = [(name, who(i, name)) for i, name in stars] if who else []
    return [f"{name}: {line}" for name, line in said if line]


def for_run(recs: list[dict], release, con, cfg: dict, tags: dict, story_dir: Path,
            artist_masters, who=None, stars=None) -> dict:
    """Gem fields for a run's sure records: {kind-id: {gem, gem_why, gem_score}}.
    `release(rid)` returns the cached Discogs release (or raises); `artist_masters(name)`
    counts the artist's masters in the catalog; `who(id, name)` gives the checked line about
    a star; `stars(release)` finds hidden stars in its credits (None: the rule is off)."""
    from crategoblin.price.keeper import facts as kfacts

    out: dict[str, dict] = {}
    for r in recs:
        if r.get("check") or not r.get("id"):
            continue
        own = own_lines(r, cfg)

        def said(i, name, own=own):
            return own.get(i) or (who(i, name) if who else "")
        rid = r["id"] if r["kind"] == "release" else (r.get("common_ids") or [None])[0]
        try:
            rel = release(rid) if rid else None
        except Exception:  # noqa: BLE001  (not cached, or refused)
            rel = None
        if rel is None:  # nothing to judge it by: only the owner's ruling
            got = ruled(r, cfg)
            if got:
                top = next(k for k in SIGNALS if k in got)
                out[f"{r['kind']}-{r['id']}"] = {
                    "gem": True, "gem_type": gem_type(got, cfg.get("types") or []),
                    "gem_why": got[top], "gem_score": 0.0, "gem_signals": got,
                    "gem_who": who_lines(people(r, cfg), said)}
            continue
        k = kfacts(rel, None, 0)
        mid = r["id"] if r["kind"] == "master" else rel.get("master_id")
        first, gap = reissue_gap(con, mid)
        t = tags_of(rel.get("genres") or [], rel.get("styles") or [])
        key = f"m{mid}" if mid else f"r{rid}"
        notes = rel.get("notes") or ""
        wiki = wiki_text(story_dir, r["kind"], r["id"])
        src = ("Discogs notes" if SAMPLED.search(notes) or key in tags.get("sampled", ())
               else "Wikipedia" if wiki and SAMPLED.search(wiki) else None)
        f = {"rating": k["rating"], "votes": k["votes"], "want": r.get("want") or 0,
             "have": r.get("have") or 0, "tags": t, "odd": odd_pair(t, tags, cfg),
             "sampled": bool(src), "sample_src": src, "compilation": k["compilation"],
             "artist_masters": artist_masters(r.get("artist") or ""),
             "first_year": first, "gap": gap, "wiki": wiki}
        got = {**ruled(r, cfg), **(classify(f, cfg) or {})}
        names = people(r, cfg) if {"hidden_talent", "star"} & set(got) else []
        if stars and "hidden_talent" not in got and (hits := stars(rel)):
            from crategoblin.price import stars as rule

            got["hidden_talent"] = rule.why(hits)
            names = [(h["id"], h["name"]) for h in hits if h["track"] == hits[0]["track"]]
        if got:
            top = next(k for k in SIGNALS if k in got)
            out[f"{r['kind']}-{r['id']}"] = {
                "gem": True, "gem_type": gem_type(got, cfg.get("types") or []),
                "gem_why": got[top], "gem_score": strength(f, cfg),
                "gem_signals": got, "gem_who": who_lines(names, said),
                # the raw facts behind it, for the gem types still being designed
                "gem_facts": {"rating": f["rating"], "votes": f["votes"], "want": f["want"],
                              "have": f["have"], "tags": t, "odd": f["odd"],
                              "sample_src": src, "artist_masters": f["artist_masters"],
                              "first_year": first, "gap": gap,
                              "wiki_charted": bool(wiki and CHART.search(wiki))}}
    return out


def write(run_dir: Path, data: dict) -> None:
    out = run_dir / FILE
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(out)
