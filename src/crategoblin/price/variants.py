"""Notable pressings of each sure album in a crate: run/variants.json (`cg variants RUN`).

For every master the crate names: the pressings that pass the opportunity test
(pressing.opportunity: a price gap backed by sales or several listings, and collectors who
want it) set against the common copy, each with its country and kind (an ordinary pressing,
or a Promo, Test Pressing, Misprint ...), and the pressings the video itself points to (a
catalog number or label read off it). Nothing is decided here: whether a foreign pressing
raises Check pressing is each person's setting, so the pages decide (web/variants.py).

Kept beside ranked.json, so a row the owner answered is judged afresh like any other.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable
from pathlib import Path

from rapidfuzz import fuzz

from crategoblin.price import pressing as P
from crategoblin.price.discogs import DiscogsError

FILE = "variants.json"
SAME = 2.0  # seconds: another look at the same record
# promo wording printed on a label or cover
PROMO_WORDS = re.compile(
    r"\b(promotion(al)? (cop(y|ies)|record|use|only)|not for sale|promo( copy| only)?|"
    r"(dj|d\.j\.|disc jockey) copy|audition( copy| record)?|demonstration|"
    r"for radio station use)\b", re.IGNORECASE)


def promo_words(text: str) -> str:
    """The promo wording read on the record, or ''."""
    m = PROMO_WORDS.search(text or "")
    return m.group(0).lower() if m else ""


def kind_of(fmt: str, kinds: dict[str, list[str]]) -> str:
    """'promo', 'misprint' ... for a Discogs format list, by [variants.kinds]; '' for an
    ordinary pressing."""
    have = {f.strip().lower() for f in re.split(r"[,/]", fmt or "")}
    return next((k for k, words in kinds.items() if have & {w.lower() for w in words}), "")


def note(details: sqlite3.Connection | None, rid: str) -> str:
    """What Discogs says about a pressing in its own words (the format's free text)."""
    if details is None:
        return ""
    row = details.execute("select formats from details where release_id = ?",
                          (int(rid),)).fetchone()
    for f in json.loads(row[0] or "[]") if row else []:
        said = (f.get("text") or "").strip()
        # "Rockaway Pressing" says who pressed it, nothing to look for
        if said and not re.search(r"\bpressing\b", said, re.IGNORECASE):
            return said
    return ""


def measure(client, r: dict, reads: list[dict], text: str, cfg: dict, trust: dict,
            kinds: dict[str, list[str]], details=None, reader: Callable | None = None) -> dict:
    """One record's entry: {"id", "settled", "how", "promo_words", "options"}."""
    from crategoblin.price.rank import _versions

    out = {"id": str(r["id"]), "settled": [], "how": "", "promo_words": promo_words(text),
           "options": []}
    try:
        pressings = P.vinyl(_versions(client, r["id"]), cfg.get("formats"))
    except DiscogsError:
        return out
    if len(pressings) < 2:
        return out
    by_have = sorted(pressings, key=lambda q: (-q.have, q.id))
    plain = [q for q in by_have if not kind_of(q.fmt, kinds)] or by_have
    common_ids = set(r.get("common_ids") or []) or {
        q.id for q in plain[:int(cfg.get("common_pressings", 3))]}
    sc = P.scarce_original(plain, cfg)
    if sc:
        common_ids.discard(sc[0].id)
    common = next((q for q in plain if q.id in common_ids), None)
    home = cfg.get("home_countries") or []
    groups = ([q for q in plain if not q.country or q.country in home],
              [q for q in plain if q.country and q.country not in home],
              [q for q in by_have if kind_of(q.fmt, kinds)])
    cands = {q.id: q for g in groups for q in P.candidates(g, common_ids, cfg)}
    if sc:
        cands[sc[0].id] = sc[0]

    def against(q):
        return sc[1] if sc and q.id == sc[0].id else common

    found, how = P.identify(pressings, reads, text, cfg)
    value = r.get("value_own") if r.get("value") is None else r["value"]
    for q in cands.values():
        c = against(q)
        if not P.could_be(q, c, cfg) or not P.worth(client, q, trust, cfg):
            continue
        for x in (q, c):
            if x is not None and x.ask is None and x.for_sale is None:
                P.price(client, x, trust)
                P.sold(client, x, cfg)
        if not P.opportunity(q, c, value, cfg):
            continue
        out["options"].append({
            "id": q.id, "country": q.country, "kind": kind_of(q.fmt, kinds),
            "value": P.ref(q), "year": q.year, "listed": q.for_sale,
            "note": note(details, q.id), "fmt": q.fmt,
            "common_id": c.id if c else "", "editions": P.editions(q, c, cfg),
            "tells": P.tells(None, P.Verdict(upside=q, common=c))})
    if out["options"] and not found and reader is not None:
        got = reader(r)
        if got:
            out["promo_words"] = out["promo_words"] or promo_words(
                " ".join(str(x) for x in got.values()))
            text = " ".join([text, *(str(x) for x in got.values())])
            found, how = P.identify(pressings, [*reads, got], text, cfg)
    out["options"].sort(key=lambda o: -(o["value"] or 0))
    out["settled"], out["how"] = [q.id for q in found], how
    home_or_open = [q for q in pressings if not q.country or q.country in home]
    out["stated"] = [{"id": q.id, "kind": k, "note": n, "label": f"{q.label} {q.catno}".strip()}
                     for q in home_or_open if (k := kind_of(q.fmt, kinds)) and (
                         n := note(details, q.id))]
    out["kinds"] = {q.id: k for q in pressings if (k := kind_of(q.fmt, kinds))}
    return out


def picture(client, r: dict, cfg: dict) -> dict:
    """The album's picture disc on Discogs, the home country's most owned one first:
    {"id", "country", "label"}, or {} when it lists none."""
    from crategoblin.price.rank import _versions

    try:
        all_ = P.vinyl(_versions(client, r["id"]), cfg.get("formats"))
    except DiscogsError:
        return {}
    home = cfg.get("home_countries") or []
    got = sorted((q for q in all_ if "picture disc" in (q.fmt or "").lower()),
                 key=lambda q: (q.country not in home, -q.have, q.id))
    return {"id": got[0].id, "country": got[0].country,
            "label": f"{got[0].label} {got[0].catno}".strip()} if got else {}


def _key(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def number(r: dict, preds: list[dict]) -> dict:
    """The catalog number to show for an album whose shown one no pressing of it carries
    ("6" for Capitol F4165, read off a tilted sleeve). {"catno": the number another look at
    the same record read in full, or "", "catno_read": what was read when it is worth
    showing}; {} when the shown one is fine. Shown only: no match or price rests on it."""
    nums = r.get("version_catnos") or []
    shown = _key(r.get("catno"))
    if r.get("kind") != "master" or not shown or not nums:
        return {}

    def fits(read: str) -> str:
        k = _key(read)
        if sum(c.isdigit() for c in k) < 3:
            return ""
        return next((n for n in nums if _key(n) == k), "") or next(
            (n for n in nums if len(k) >= 4 and (_key(n).endswith(k) or k.endswith(_key(n))
                                                 and len(_key(n)) >= 4)), "")

    if fits(r["catno"]) or any(_key(n) == shown for n in nums):
        return {}
    title, found = (r.get("title") or "").lower(), ""
    for e in preds:
        v = e.get("vlm_read") or {}
        if abs(float(e["t"]) - float(r["t"])) <= SAME and fuzz.ratio(
                str(v.get("title") or "").lower(), title) >= 85:
            found = found or fits(str(v.get("catalog_number") or ""))
    said = str(r["catno"]) if not found and sum(c.isdigit() for c in shown) >= 3 else ""
    return {"catno": found, "catno_read": said}


def run(client, recs: list[dict], preds: list[dict], cfg: dict, trust: dict,
        kinds: dict[str, list[str]], details=None, reader=None,
        discs: set[str] = frozenset()) -> dict[str, dict]:
    """{"12.3": entry} for a run's sure albums. `discs`: the pictures that show a picture disc
    (identify/picdisc.py)."""
    from crategoblin.price import rank

    read = {(p.kind, str(p.id)): p for p in rank.records(preds)}
    out = {}
    for r in recs:
        if r.get("kind") not in ("master", "release") or r.get("check"):
            continue
        p = read.get((r["kind"], str(r["id"])))
        if r["kind"] == "release":  # its pressing is the match itself
            out[f"{float(r['t']):.1f}"] = {"id": str(r["id"]),
                                           "promo_words": promo_words(p.text if p else "")}
            continue
        out[f"{float(r['t']):.1f}"] = measure(
            client, r, list(p.reads) if p else [], p.text if p else "", cfg, trust, kinds,
            details, reader)
        out[f"{float(r['t']):.1f}"].update(number(r, preds))
        if r.get("crop") in discs and (got := picture(client, r, cfg)):
            out[f"{float(r['t']):.1f}"]["picture"] = got
    return out


def load(run_dir: Path) -> dict[str, dict]:
    try:
        return json.loads((run_dir / FILE).read_text())
    except (OSError, ValueError):
        return {}
