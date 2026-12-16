"""Notable pressings on the pages: foreign ones in Check pressing, and Shiny / Misprint /
Promo as facts (docs/notable-pressings.md). Reads what `cg variants` measured for the run
(price/variants.py) and applies this person's settings, so a switch acts at once and a row
the owner answered long ago is judged like any other.

pmg, 2026-12-15: foreign pressings "surface it by default and make it a setting one can turn
off"; a variant "if its easily identifiable and valuable yes, if its confirmed as not the
misprint dont flag it, if its ambigious make it visible that its possible".
"""
from __future__ import annotations

import json
from pathlib import Path

from crategoblin.price import pressing as P
from crategoblin.price.variants import FILE, kind_of
from crategoblin.web.upside import HOLD, LEGACY
from crategoblin.web.words import W

# the notable kinds, in the order a record names them; one more here (and in words.py) is
# one more alert switch and one more line, nothing else
NOTABLE = ("shiny", "misprint", "promo")
FLAG, POSSIBLE = "flag", "possible"
# what an open pressing check writes on a row
OPEN = ("check_pressing", "editions", "value_upside", "upside_if", "upside_id", "upside_year",
        "upside_listed")


def names(home: str, cfg: dict) -> list[str]:
    """What Discogs calls the home country's pressings ("US", also "USA & Canada")."""
    return [home, *((cfg.get("also") or {}).get(home) or [])]


def foreign(recs: list[dict], data: dict[str, dict], rkey, on: bool, home: str, cfg: dict,
            answers: dict[str, str] | None = None, job: str = "") -> list[dict]:
    """Check pressing from what was measured: pressings of the home country, and with the
    switch on a foreign one the video supports (its country or catalog number read). A
    foreign pressing with nothing behind it, or a rare variant (pressing.rare_variant), is a
    long shot: on the sheet with its price, never the headline or the place in the list. A pressing the video or the owner ruled out never counts, and
    a flag nothing backs any more goes. An answered pressing is left as it was answered."""
    if not data:
        return recs
    here = names(home, cfg)
    out_by = {(str(x.get("job")), f"{float(x.get('t') or 0):.1f}"): {str(i) for i in x["releases"]}
              for x in cfg.get("ruled_out") or []}
    for r in recs:
        e = data.get(rkey(r))
        if (not e or "options" not in e or r.get("kind") != "master" or r.get("check")
                or str(r.get("id")) != e["id"] or r.get("renamed") or r.get("fixed_url")
                or r.get("pressing_ids")):
            continue
        got = (answers or {}).get(rkey(r))
        ids = {str(x.get("id")) for x in r.get("editions") or []}
        if got and (got == HOLD or got in LEGACY or got in ids):
            continue
        gone = out_by.get((job, rkey(r)), set())
        settled = set(e.get("settled") or [])
        opts = [o for o in e["options"] if not o["kind"] and o["id"] not in gone
                and (not settled or o["id"] in settled)]
        away = [o for o in opts if o["country"] and o["country"] not in here]
        unlikely = [o for o in opts if _unlikely(o, o in away, settled, r, cfg)]
        pool = [o for o in opts if o not in unlikely and (o not in away or on)]
        shots = [s for s in r.get("long_shots") or []]
        r["check_pressing"] = False
        for k in OPEN[1:]:
            r.pop(k, None)
        for o in opts:
            if o in pool or (o in away and not on and _shot(o) in shots):
                continue
            # with its price, in place of the bare name the ranking wrote
            said = _shot(o) if o in away and not on else P.shot(
                {"year": o.get("year"), **o["editions"][0]}, o["country"], o.get("note") or "")
            shots = [s for s in shots if s != _shot(o) and s != said] + [said]
        if not pool:
            r["long_shots"] = shots
            r.pop("tells", None)
            continue
        o = max(pool, key=lambda o: o["value"] or 0)
        eds = [dict(x) for x in o["editions"]]
        P.told_apart(eds)
        if o in away:  # say where it is from, on the price, the choices and the answer
            r["foreign"] = o["country"]
            for x in eds:
                if x.get("country"):
                    x["name"] = f"{x['country']} pressing"
                    if x.get("choice"):
                        x["choice"] = f"{x['country']}: {x['choice']}"
        r.update(check_pressing=True, editions=eds, value_upside=o["value"],
                 upside_if=f"if {eds[0]['name']}", upside_id=o["id"], upside_year=o["year"],
                 upside_listed=o["listed"], tells=o["tells"], long_shots=shots)
    return recs


def numbers(recs: list[dict], data: dict[str, dict], rkey) -> list[dict]:
    """A catalog number no pressing of the album carries is not shown as the record's own:
    the one another look read in full, else what was read, said to be only that."""
    for r in recs:
        e = data.get(rkey(r)) or {}
        if "catno" in e and e.get("id") == str(r.get("id")) and not r.get("fixed_url") \
                and not r.get("renamed"):
            r["catno"], r["catno_read"] = e["catno"], e.get("catno_read") or ""
    return recs


def _unlikely(o: dict, away: bool, settled: set, r: dict, cfg: dict) -> bool:
    up, *rest = o["editions"]
    common = rest[0] if rest else {}
    if settled and str(common.get("id")) not in settled:
        return False  # the number or label read is this one's and not the common copy's
    if away:
        return not P.country_seen(o["country"], r.get("text") or "")
    return P.rare_variant(up.get("have"), common.get("have"), up.get("year"),
                          common.get("year"), cfg) or not P.told_apart([dict(up), dict(common)]
                                                                       if common else [])


def _shot(o: dict) -> str:
    e = o["editions"][0]
    return " ".join(str(x) for x in (o.get("year"), e.get("label"), o["country"], e.get("catno"))
                    if x)


class Notable:
    """r["variants"]: [{"kind", "state", "why"}] for Shiny, Misprint and Promo."""

    def __init__(self, misprints, shiny, cfg: dict | None = None):
        self.misprints, self.shiny, self.cfg = misprints, shiny, cfg or {}
        self.kinds = self.cfg.get("kinds") or {}

    def named(self, r: dict) -> str:
        """The release the owner named for this copy."""
        from crategoblin.web.misprint import RELEASE

        m = RELEASE.search(str(r.get("fixed_url") or ""))
        return m.group(1) if m else ""

    def own(self, r: dict) -> list[str]:
        """The releases this copy is known to be one of; [] when the pressing is open."""
        one = self.named(r)
        return [one] if one else [str(i) for i in r.get("pressing_ids") or []]

    def states(self, r: dict, e: dict) -> list[dict]:
        if r.get("check") or r.get("wrong_only") or (r.get("renamed") and not r.get("fixed_url")):
            return []
        own = self.own(r)
        e = e if e.get("id") == str(r.get("id")) and not r.get("fixed_url") else {}
        out = []
        for kind in NOTABLE:
            state, why = getattr(self, f"_{kind}")(r, e, own)
            if state:
                out.append({"kind": kind, "state": state, "why": why, "name": W[kind],
                            "label": W[kind] if state == FLAG else f"{W['possible']} {W[kind]}",
                            # the pressing the claim is about, when it is not the record's own
                            "ref": self._ref(e, kind) if "look for: " in why else ""})
        disc = e.get("picture") if self.cfg.get("picture_disc") else None
        if disc and (not own or str(disc["id"]) in own):
            state = FLAG if own else POSSIBLE
            where = " ".join(x for x in (disc.get("country"), disc.get("label")) if x)
            out.append({"kind": "picture", "state": state, "name": W["picture"],
                        "why": f"{W['picture_why']} ({where})", "ref": str(disc["id"]),
                        "label": W["picture"] if state == FLAG
                        else f"{W['possible']} {W['picture']}"})
        return out

    def _shiny(self, r, e, own):
        if own:
            got = self.shiny.of_releases(own)
            return (FLAG, got) if got else ("", "")
        hints = r.get("shiny") or []
        if not hints and r.get("kind") == "release":  # the app's match, not a checked pressing
            hints = [x] if (x := self.shiny.of_releases([str(r.get("id"))])) else []
        return (POSSIBLE, "; ".join(hints)) if hints else ("", "")

    def _misprint(self, r, e, own):
        why = self.misprints.why(r)
        if why:  # an unchecked single-release match may still be the corrected printing
            return (FLAG if own else POSSIBLE), why
        return ("", "") if own else self._open(e, "misprint", stated=True)

    def _promo(self, r, e, own):
        if e.get("promo_words"):
            return FLAG, f"the video shows “{e['promo_words']}”"
        # a catalog number never tells a promo from the shop copy: both carry it, and
        # Discogs often lists only the promo (five shop copies matched one, 2026-12-15)
        words = self.misprints.formats(self.named(r)) if self.named(r) else ""
        if kind_of(words, self.kinds) == "promo":
            return FLAG, f"Discogs lists this pressing as: {words}"
        if own:
            return "", ""
        return self._open(e, "promo")

    @staticmethod
    def _ref(e: dict, kind: str) -> str:
        """The release _open speaks of: the first option of this kind, else one Discogs states."""
        settled = set(e.get("settled") or [])
        return next((str(x["id"]) for k in ("options", "stated") for x in e.get(k) or []
                     if x.get("kind") == kind and x.get("id") and (not settled or x["id"] in settled)), "")

    def _open(self, e: dict, kind: str, stated: bool = False) -> tuple[str, str]:
        """The pressing is open: 'flag' when the video points at this kind alone and it is
        worth it, 'possible' when it may be one; '' when the video rules it out, or nobody
        would pay more for it and Discogs does not say how to tell."""
        settled = set(e.get("settled") or [])
        opts = [o for o in e.get("options") or [] if o["kind"] == kind
                and (not settled or o["id"] in settled)]
        if opts:
            o = opts[0]
            kinds = e.get("kinds") or {}
            sure = settled and all(kinds.get(i) == kind for i in settled)
            look = o.get("note") or W[f"look_{kind}"]
            ed = o["editions"][0]
            from crategoblin.price.rank import money

            price = (f"{money(ed['sold'])} suggested in {ed.get('grade') or 'VG'}"
                     if ed.get("sold") is not None else f"{money(ed.get('ask'))} asking")
            where = f"{o['country']} copies, " if o.get("country") else "copies, "
            return FLAG if sure else POSSIBLE, f"{where}{price}; look for: {look}"
        if stated:
            for x in e.get("stated") or []:
                if x["kind"] == kind and (not settled or x["id"] in settled):
                    return POSSIBLE, f"{x['label']}; look for: {x['note']}"
        return "", ""

    def annotate(self, recs: list[dict], data: dict[str, dict], rkey) -> list[dict]:
        for r in recs:
            got = self.states(r, data.get(rkey(r)) or {})
            r["variants"] = got
            r["variant"] = next((s for s in (FLAG, POSSIBLE) if any(
                x["state"] == s for x in got)), "")
        return recs


class Runs:
    """run/variants.json of each crate, read once until it changes."""

    def __init__(self):
        self._memo: dict[Path, tuple[float, dict]] = {}

    def of(self, run: Path) -> dict[str, dict]:
        f = run / FILE
        try:
            at = f.stat().st_mtime
            if (hit := self._memo.get(f)) and hit[0] == at:
                return hit[1]
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            return {}
        self._memo[f] = (at, d)
        return d
