"""The pressing check: is the copy in the crate the common one, or a dearer pressing?

A master is priced as a common copy (rank.common_price), which keeps a $1 reissue from
showing as $20. The risk the other way is a $50 original priced as a $1 reissue. So for
each album this looks at its vinyl pressings that collectors want more than most (want
per owner, from the versions list already fetched) and at their asking prices. When a
pressing that passes the price-trust rule asks `min_upside` or more above the common
price, the record goes to a "Check pressing" group with both prices and the one or two
things that tell the pressings apart at the bin.

The video can settle it: the catalog number, label and mono/stereo banner read from the
record's frames (OCR, the model's crop reading, and a read of the full-size still by the
local model) are matched against the pressings. Only positive evidence counts: a
banner that was not read proves nothing.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from crategoblin.price import formats
from crategoblin.price.discogs import Client, DiscogsError

# A read of a record's edition print: what the still showed. {"catalog_number", "label",
# "mono_or_stereo", ...}; {} when nothing could be read.
Reader = Callable[[object], dict]


@dataclass
class Pressing:
    id: str
    label: str
    catno: str
    year: int | None
    country: str
    fmt: str                      # "LP, Album, Mono"
    have: int
    want: int
    ask: float | None = None
    for_sale: int | None = None
    trusted: bool = False
    sold: float | None = None          # Discogs' sold-based suggestion at [pressing] sold_grade


@dataclass
class Verdict:
    """What the pressing check found for one album."""
    upside: Pressing | None = None       # the dearer pressing that triggers a check
    common: Pressing | None = None       # the common pressing the price came from
    identified: list[Pressing] = field(default_factory=list)  # pressings the video matched
    how: str = ""                        # "catalog number WGM-8113", ...
    tells: list[str] = field(default_factory=list)


def _money(d) -> float | None:
    if isinstance(d, dict):
        d = d.get("value")
    return float(d) if isinstance(d, (int, float)) else None


def _year(s) -> int | None:
    m = re.match(r"(\d{4})", str(s or ""))
    return int(m.group(1)) if m and m.group(1) != "0000" else None


def vinyl(versions: list[dict], fcfg: dict | None = None) -> list[Pressing]:
    from crategoblin.price.rank import _community, _vinyl

    out = []
    for v in versions:
        if not _vinyl(v, fcfg):
            continue
        have, want = _community(v)
        label = re.sub(r"\s*\(\d+\)$", "", v.get("label") or "")  # Discogs' "Splash (4)"
        catno = (v.get("catno") or "").split(",")[0].strip()       # the first of several
        out.append(Pressing(str(v.get("id")), label, catno,
                            _year(v.get("released")), v.get("country") or "",
                            v.get("format") or "", have, want))
    return out


def candidates(pressings: list[Pressing], common_ids: set[str], cfg: dict) -> list[Pressing]:
    """Pressings worth pricing as a possible upside: wanted by collectors more than most
    (wants per owner at least `want_ratio`, and `min_want` wants), the most wanted first;
    the earliest pressing (often the original) when it is wanted at all. Pressings from
    after `ignore_after` (modern audiophile reissues: sealed, heavy, and rare in a thrift
    bin) are left out."""
    late = cfg.get("ignore_after")
    rest = [p for p in pressings if p.id not in common_ids
            and not (late and p.year and p.year > late)]
    wanted = [p for p in rest if p.want >= cfg["min_want"]
              and p.want / (p.have + 1) >= cfg["want_ratio"]]
    wanted.sort(key=lambda p: (-p.want, p.id))
    dated = [p for p in rest if p.year and p.want >= cfg["min_want"]]
    if dated:
        first = min(dated, key=lambda p: (p.year, p.id))
        if first not in wanted:
            wanted.append(first)
    return wanted[: int(cfg["candidates"])]


def scarce_original(pressings: list[Pressing], cfg: dict) -> tuple[Pressing, Pressing] | None:
    """(original, reissue) when the album's earliest pressing is scarce next to a reissue
    pressed `reissue_gap` or more years later that more people own: the original has
    at most `scarce_have_ratio` of the reissue's owners, or wants at least
    `scarce_want_ratio` times its owners (and `scarce_min_want` wants). Such an original is a
    possible upside, never one of the "common" copies the price comes from, however few
    pressings the album has."""
    gap = cfg.get("reissue_gap")
    dated = [q for q in pressings if q.year]
    if not gap or len(dated) < 2:
        return None
    orig = min(dated, key=lambda q: (q.year, q.id))
    later = [q for q in dated if q.year >= orig.year + int(gap)]
    if not later:
        return None
    re_ = max(later, key=lambda q: (q.have, q.id))
    few = orig.have <= float(cfg.get("scarce_have_ratio", 0.6)) * re_.have
    loved = orig.want >= float(cfg.get("scarce_want_ratio", 2.0)) * max(orig.have, 1)
    if orig.want >= int(cfg.get("scarce_min_want", 25)) and (few or loved):
        return orig, re_
    return None


def price(client: Client, p: Pressing, trust: dict) -> None:
    try:
        st = client.marketplace_stats(p.id)
    except DiscogsError:
        return
    p.ask, p.for_sale = _money(st.get("lowest_price")), int(st.get("num_for_sale") or 0)
    # the price-trust rule (rank.price_trust): not one hopeful listing of a pressing
    # hardly anyone owns
    p.trusted = p.ask is not None and not (p.have < trust["min_have"]
                                           and p.for_sale <= trust["max_listings"])


# ---- reading the video ---------------------------------------------------------------

def _alnum(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def catno_match(read: str, catno: str, min_ratio: float) -> bool:
    """A catalog number read off the cover against a pressing's: the same digits, and
    letters close enough for a misread (WDM-8113 for WGM-8113)."""
    a, b = _alnum(read), _alnum(catno)
    if len(b) < 4 or not re.search(r"\d", b):
        return False
    if a == b or b in a:
        return True
    da, db = re.sub(r"\D", "", a), re.sub(r"\D", "", b)
    return len(db) >= 3 and da == db and fuzz.ratio(a, b) >= min_ratio


def label_match(read: str, label: str, min_ratio: float) -> bool:
    if not read or not label:
        return False
    a, b = re.sub(r"\s+", " ", read.lower()), re.sub(r"\s+", " ", label.lower())
    a = re.sub(r"\b(records?|series|recording)\b", "", a).strip()
    b = re.sub(r"\b(records?|series|recording)\b", "", b).strip()
    return bool(a) and bool(b) and fuzz.token_set_ratio(a, b) >= min_ratio and (
        len(a.split()) >= len(b.split()) or fuzz.ratio(a, b) >= min_ratio)


def _sound(text: str) -> str:
    t = text.lower()
    if re.search(r"\bstereo(phonic)?\b", t) and not re.search(r"\bmono(phonic)?\b", t):
        return "stereo"
    if re.search(r"\bmono(phonic)?\b", t) and "stereo" not in t:
        return "mono"
    return ""


def identify(pressings: list[Pressing], reads: list[dict], text: str, cfg: dict
             ) -> tuple[list[Pressing], str]:
    """The pressings the video positively points to, and how; ([], "") when it doesn't.
    A catalog number settles it; failing that a label name narrows to that label's
    pressings; a mono or stereo banner narrows further. Only what was read counts."""
    r = cfg.get("catno_ratio", 80)
    cats = [x.get("catalog_number") or "" for x in reads] + re.findall(
        r"\b[A-Z]{1,5}[ -]?\d{3,6}\b", text.upper())
    for c in [c for c in cats if c]:
        hit = [p for p in pressings if catno_match(c, p.catno, r)]
        if hit:
            hit = sorted(hit, key=lambda p: (-p.have, p.id))
            return _narrow(hit, reads, text), f"catalog number {hit[0].catno}"
    labels = [x.get("label") or "" for x in reads]
    for lab in [lab for lab in labels if lab]:
        hit = [p for p in pressings if label_match(lab, p.label, cfg.get("label_ratio", 85))]
        if hit and len(hit) < len(pressings):
            return _narrow(hit, reads, text), f"label {lab.strip()}"
    return [], ""


def _narrow(hit: list[Pressing], reads: list[dict], text: str) -> list[Pressing]:
    # a catalog number several labels share (an oldies reissue keeps the original's
    # number): the label named on the record settles which
    low = text.lower()
    named = [p for p in hit if _label_in(p.label, low)]
    if named and len(named) < len(hit):
        hit = named
    sound = next((s for s in (_sound(x.get("mono_or_stereo") or "") for x in reads) if s),
                 "") or _sound(text)
    if sound:
        same = [p for p in hit if sound in p.fmt.lower()]
        return same or hit
    return hit


def _label_in(label: str, text: str) -> bool:
    """A pressing's label printed in the record's text ("Goldies 45" in "goldies | ...")."""
    name = re.sub(r"\b(records?|45|recording|series|inc|co)\b|[^a-z0-9 ]", " ", label.lower())
    name = re.sub(r"\s+", " ", name).strip()
    return len(name) >= 3 and re.search(rf"\b{re.escape(name)}\b", text) is not None


def likeliest(found: list[Pressing], text: str, cfg: dict) -> list[Pressing]:
    """Pressings that share a number, the one to link first: the most owned, a promo or test
    pressing only after the plain ones unless the record says so. (Faron Young, Capitol F3898:
    the promo tied the stock copy at 25 owners and was linked; pmg, 2026-12-15.)"""
    says = any(w in (text or "").lower() for w in _PROMO)
    return sorted(found, key=lambda q: (bool(special(q, cfg)) and not says, -q.have, q.id))


def pin(client: Client, p, pressings: list[Pressing], cfg: dict, trust: dict) -> object:
    """No dearer pressing to rule out, but the video may still name the pressing: then it
    is priced and linked as that pressing (a master stays a master when nothing was read)."""
    if not cfg.get("identify_always", True) or p.pressing:
        return p
    found, how = identify(pressings, list(p.reads), p.text, cfg)
    cap = int(cfg.get("identified_max", 4))
    if not found or (len(found) > cap and not how.startswith("catalog number")):
        return p
    found = likeliest(found, p.text, cfg)[:cap]
    for q in found:
        price(client, q, trust)
    asks = [q for q in found if q.ask is not None]
    if asks:
        p.value = min(q.ask for q in asks)
        p.value_low = p.value
        p.value_high = max(q.ask for q in asks)
        p.price_have = sum(q.have for q in asks)
        p.price_for_sale = sum(q.for_sale or 0 for q in asks)
        p.price_want = sum(q.want for q in asks)
        p.source = f"lowest asking price, pressing identified from {how}"
    p.pressing = f"pressing identified from {how}"
    p.pressing_ids = [str(q.id) for q in found]
    if not asks:
        vars(p).update(other_price(vars(p)))
    return p


OTHER = "none of this pressing for sale"


def other_price(r: dict) -> dict:
    """What to change on a record whose pressing is identified but whose price came from
    other pressings (none of its own is for sale): no price, and the other's said as what
    it is. {} when the price is its own. (Faron Young, Capitol F3898: the one $50 copy was
    the UK pressing.)"""
    mine = {str(i) for i in r.get("pressing_ids") or []}
    from_ = {str(i) for i in r.get("common_ids") or []}
    if (r.get("value") is None or not mine or not from_ or mine & from_
            or not str(r.get("pressing") or "").startswith("pressing identified")
            or "most-owned pressing" not in str(r.get("source") or "")):
        return {}
    n = r.get("price_for_sale") or 0
    return {"value": None, "value_low": None, "value_high": None, "tier": "", "flip": False,
            "price_for_sale": 0, "for_sale": 0,
            "source": f"{OTHER}; {n} of another pressing from ${r['value']:,.2f}"}


# ---- telling them apart ---------------------------------------------------------------

def _describe(client: Client | None, p: Pressing) -> str:
    """'Westminster XWN 18428, 1957 US, mono, red label' for one pressing."""
    bits = [f"{p.label} {p.catno}".strip()]
    when = " ".join(str(x) for x in (p.year, p.country) if x)
    if when:
        bits.append(when)
    fmt = p.fmt.lower()
    sound = "mono" if "mono" in fmt else "stereo" if "stereo" in fmt else ""
    notes = []
    if client is not None:
        try:
            rel = client.release(p.id)
        except DiscogsError:
            rel = {}
        for f in rel.get("formats") or []:
            ds = [d.lower() for d in f.get("descriptions") or []]
            if not sound:
                sound = "mono" if "mono" in ds else "stereo" if "stereo" in ds else ""
            if f.get("text"):
                notes.append(f["text"])
    if sound:
        bits.append(sound)
    bits += notes[:1]
    return ", ".join(b for b in bits if b)


def tells(client: Client | None, v: Verdict) -> list[str]:
    """One or two lines to check at the bin: the dearer pressing, and the copy in hand
    (what the video showed) or else the common one. Cover and label first."""
    out = []
    if v.upside:
        out.append(f"{'Original' if _is_first(v) else 'Dearer'}: {_describe(client, v.upside)}")
    if v.identified:
        out.append(f"Yours looks like: {_describe(client, v.identified[0])}")
    elif v.common:
        out.append(f"Common: {_describe(client, v.common)}")
    return out


def _is_first(v: Verdict) -> bool:
    return bool(v.upside and v.upside.year and v.common and
                (v.common.year is None or v.upside.year < v.common.year))


def if_words(v: Verdict, pressings: list[Pressing]) -> str:
    """'if 1957 original', 'if 1969 stereo', 'if Westminster pressing'."""
    u, c = v.upside, v.common
    # the first pressing in that country is its original (a US original may follow a
    # Canadian one)
    first = min((p.year for p in pressings if p.year and p.country == u.country),
                default=None)
    fmt = u.fmt.lower()
    sound = " mono" if "mono" in fmt else " stereo" if "stereo" in fmt else ""
    if c and u.country and c.country and u.country != c.country:
        return f"if {u.year or ''} {u.country}{sound}".replace("  ", " ")
    if u.year and u.year == first and (not c or not c.year or u.year < c.year):
        return f"if {u.year}{sound} original"
    if u.year:
        return f"if {u.year}{sound} {u.label}".replace("  ", " ")
    return f"if {u.label or 'other'} pressing"


# ---- the pass ------------------------------------------------------------------------

EDITION_PROMPT = (
    "The record cover facing the camera (the one in front, not the ones behind it): copy "
    "exactly the small print on it that identifies the edition. Reply as JSON: "
    '{"catalog_number": "...", "label": "...", "mono_or_stereo": "mono|stereo|", '
    '"other": "..."} Use "" for anything you cannot read. Do not guess.')


def still_reader(run, video, vcfg: dict, half: float = 0.5) -> Reader:
    """Read a record's edition print off its full-size still with the local model.
    Anything going wrong (no video, model not running) reads as nothing."""
    from pathlib import Path

    from crategoblin.identify import vlm
    client = vlm.Client({**vcfg, "image_long_side": vcfg.get("still_long_side", 1280)},
                        Path(run) / "vlm_cache")
    if not vcfg.get("base_url"):
        return lambda p: {}

    def read(p) -> dict:
        from crategoblin.web import still
        if not p.crop or video is None:
            return {}
        try:
            path = still.make(Path(video), Path(run), p.crop,
                              Path(run) / "stills" / p.crop, half,
                              max_change=float(vcfg.get("still_max_change", 12.0)))
            if path is None:
                return {}
            d = vlm.parse_json(client.ask(path, EDITION_PROMPT))
            client.save()
            return d if isinstance(d, dict) else {}
        except Exception:  # noqa: BLE001 - no reading is no evidence, never a failure
            return {}

    return read


def check(client: Client, p, cfg: dict, trust: dict, reader: Reader | None,
          refine: Callable[[object], object]) -> object:
    """The pressing check for one master record (see the module docstring). `refine`
    looks a rough record up in full and returns it. Returns the record (maybe new)."""
    from crategoblin.price.rank import _versions

    try:
        versions = _versions(client, p.id)
    except DiscogsError:
        return p
    pressings = vinyl(versions, formats.for_versions(versions, cfg.get("formats")))
    if len(pressings) < 2:
        return p
    if any(x["note"] == "Sealed" and x["sure"] for x in p.store_notes):
        cfg = {**cfg, "sold_grade": cfg.get("sealed_grade", cfg.get("sold_grade", "VG"))}
    mine, says = noted(pressings, p.store_notes, cfg, lambda q: named_plant(client, q))
    if mine:
        if p.rough:
            p = refine(p)
        v = Verdict(upside=None, common=None)
        v.identified, v.how = mine, f"the store's note ({says})"
        return settled(client, p, v, trust)
    n = int(cfg.get("common_pressings", 3))
    common_ids = set(p.common_ids) or {q.id for q in sorted(
        pressings, key=lambda q: (-q.have, q.id))[:n]}
    # a scarce original is an upside, not a common copy, even when the album has so few
    # pressings that the most-owned few are all of them
    sc = scarce_original(pressings, cfg)
    if sc:
        common_ids.discard(sc[0].id)
    cands = candidates(pressings, common_ids, cfg)
    if sc and sc[0].id not in {q.id for q in cands}:
        cands.append(sc[0])
    # a promo, test pressing or misprint, or a pressing from abroad, is a long shot in a
    # home-country bin: listed under More, never the reason to investigate on its own
    # unless the video says so (pmg on Woman, 2026-12-14: "$47 or $6" was a UK promo)
    shots = [q for q in cands if long_shot(q, cfg) and not long_shot_seen(q, p.text, p.reads)]
    if shots:
        p.long_shots = [f"{_name(q, None, True)} {q.country} {q.catno}".strip()
                        + (f" ({special(q, cfg)})" if special(q, cfg) else "")
                        for q in shots]
        cands = [q for q in cands if q not in shots]
        if sc and sc[0] in shots:
            sc = None
        if not cands and p.rough:  # looked up in full as before, long shots or not
            p = refine(p)
    if not cands:
        return pin(client, p, pressings, cfg, trust)
    if p.rough:
        p = refine(p)
        common_ids = set(p.common_ids) or common_ids
    if p.value is None:
        return p
    common = next((q for q in sorted(pressings, key=lambda q: (-q.have, q.id))
                   if q.id in common_ids), None)

    def against(q: Pressing) -> Pressing | None:
        return sc[1] if sc and q.id == sc[0].id else common

    # only an edition whose wants could pass the demand test is priced (with what it is
    # set against): the rest can never be an opportunity whatever they cost
    maybe = [q for q in cands if could_be(q, against(q), cfg) and worth(client, q, trust, cfg)]
    # (the common copies as before: a scarce original's own reissue is set against
    # unpriced, as it always was)
    todo = {q.id: q for q in [*maybe, *([common] if common and maybe else [])]}
    for q in todo.values():
        if q.ask is None and q.for_sale is None:
            price(client, q, trust)
        sold(client, q, cfg)

    high = [q for q in maybe if opportunity(q, against(q), p.value, cfg)]
    rare = [q for q in high if (c := against(q)) and rare_variant(
        q.have, c.have, q.year, c.year, cfg)]
    if rare:
        p.long_shots = [*(p.long_shots or []), *(shot(q.__dict__, q.country) for q in rare)]
        high = [q for q in high if q not in rare]
    if not high:
        return pin(client, p, pressings, cfg, trust)
    up = max(high, key=lambda q: (ref(q) or 0, q.want))
    common = against(up)
    v = Verdict(upside=up, common=common)
    reads = list(p.reads)
    text = p.text
    found, how = identify(pressings, reads, text, cfg)
    if not found and reader is not None:
        r = reader(p)
        if r:
            reads.append(r)
            text = " ".join([text, *(str(x) for x in r.values())])
            found, how = identify(pressings, reads, text, cfg)
    cap = int(cfg.get("identified_max", 4))
    if len(found) > cap and not how.startswith("catalog number"):
        found, how = [], ""  # a label that fits this many pressings settles nothing
    if found:
        # a catalog number can be shared by several pressings (repressings, other
        # countries): price the most-owned of them
        v.identified, v.how = likeliest(found, text, cfg)[:cap], how
        return settled(client, p, v, trust)
    p.check_pressing = True
    p.value_upside = ref(up)  # what it ranks by: the sought-after edition's sold-based value
    mark_upside(p, up, common)
    gap = int(cfg.get("reissue_gap") or 15)
    if common and common.year and up.year and common.year >= up.year + gap:
        same = common.ask is not None and p.value is not None and abs(common.ask - p.value) < 0.01
        p.reissue_note = f"{common.year} reissue" if same else "price of the common copies"
    p.editions = editions(up, common, cfg)
    p.upside_if = f"if {p.editions[0]['name']}"
    p.tells = tells(client, v)
    return p


def settled(client: Client, p, v: Verdict, trust: dict):
    """The record priced as the pressings it was identified as (v.identified)."""
    for q in v.identified:
        if q.ask is None:
            price(client, q, trust)
    asks = [q for q in v.identified if q.ask is not None]
    if asks:
        cheap = min(asks, key=lambda q: q.ask)
        p.value, p.price_have = cheap.ask, sum(q.have for q in asks)
        p.price_for_sale = sum(q.for_sale or 0 for q in asks)
        p.price_want = sum(q.want for q in asks)
        p.value_high = max(q.ask for q in asks)
        p.source = f"lowest asking price, pressing identified from {v.how}"
    p.pressing = f"pressing identified from {v.how}"
    p.pressing_ids = [str(q.id) for q in v.identified]
    if not asks:
        vars(p).update(other_price(vars(p)))
    p.tells = tells(client, v)
    return p


def named_plant(client, q: Pressing) -> str:
    """The pressing plant in a release's own words ("Pinckneyville Pressing, Gatefold")."""
    local = getattr(client, "local", None)
    d = (local.release(q.id) if local is not None else None) or {}
    said = " , ".join(str(f.get("text") or "") for f in d.get("formats") or [])
    m = re.search(r"([A-Za-z][A-Za-z .]+?)\s+press(?:ing)?\b", said, re.IGNORECASE)
    if m:  # "Pinckneyville Pressing", "Europadisk Press"
        return m[1].strip()
    return next((str(c.get("name") or "") for c in d.get("companies") or []
                 if c.get("entity_type_name") == "Pressed By"), "")


def noted(pressings: list[Pressing], notes: list[dict], cfg: dict,
          plant: Callable[[Pressing], str] = lambda q: "") -> tuple[list[Pressing], str]:
    """The pressings a shop's sure note points to (identify/storenote.py): "UK import" the
    UK ones, "Promo" the promos of the home country (a US copy stamped promo is not the Japanese
    edition that Discogs calls one; only an import note makes it that), "Pinckneyville pressing" the ones Discogs says were pressed
    there (which also makes the note sure); none when the album has no such pressing."""
    left, says = pressings, []
    for x in notes:
        if x.get("plant"):
            home = cfg.get("home_countries") or []
            hit = [q for q in left if (not home or q.country in home) and fuzz.ratio(
                _alnum(plant(q)), _alnum(x["plant"])) >= int(cfg.get("plant_ratio", 85))]
            if hit:
                x.update(note=f"{plant(hit[0])} pressing", sure=True)
                left, says = hit, [*says, x["note"]]
            continue
        if not x["sure"]:
            continue
        if x.get("country"):
            hit = [q for q in left if x["country"] in (q.country or "")]
        elif x["note"] == "Promo":
            home = [] if any(n.get("country") and n["sure"] for n in notes) else (
                cfg.get("home_countries") or [])
            hit = [q for q in left if special(q, {"long_shot_formats": ["Promo", "White Label"]})
                   and (not home or any(h in (q.country or "") for h in home))]
        else:
            continue
        if not hit:
            return [], ""
        left, says = hit, [*says, x["note"]]
    if not says:
        return [], ""
    return (sorted(left, key=lambda q: (-q.have, q.id))[:int(cfg.get("identified_max", 4))],
            ", ".join(says))


# ---- opportunity ----------------------------------------------------------------------

def sold(client, q: Pressing, cfg: dict) -> None:
    """q.sold: Discogs' sold-based price suggestion at the configured grade (None when
    there is none, or the endpoint refuses)."""
    from crategoblin.price import suggest

    g = suggest.for_client(client, cfg.get("suggestions") or {}).get(q.id)
    q.sold = (g or {}).get(cfg.get("sold_grade", "VG"))


def worth(client, q: Pressing, trust: dict, cfg: dict) -> bool:
    """Whether `q` itself brings the least gap opportunity() asks for, so the pair is worth
    the rest of its requests: below it, no price of the common copy could make it one. Asks
    for the sold-based figure first, and for the listings only when there is none."""
    if q.sold is None:
        sold(client, q, cfg)
    if q.sold is None and q.ask is None and q.for_sale is None:
        price(client, q, trust)
    return (ref(q) or 0) >= float(cfg.get("sold_gap_min", cfg.get("min_upside", 15)))


def ref(q: Pressing) -> float | None:
    """An edition's price for comparing: sold-based, else its asking price."""
    return q.sold if q.sold is not None else q.ask


def opportunity(up: Pressing, common: Pressing | None, common_value: float | None,
                cfg: dict) -> bool:
    """Is `up` worth a look next to the common copies? A price gap backed by sales (or by
    several asking listings when there is no sold-based figure: never one listing), and
    collectors wanting it: wants per copy for sale, or more wants than the common
    edition. Scarcity alone, or one dear listing, is not enough."""
    base = common.sold if common and common.sold is not None else common_value
    if up.sold is not None:
        price_ = up.sold
    elif up.ask is not None and (up.for_sale or 0) >= int(cfg.get("ask_min_listings", 3)):
        price_ = up.ask
    else:
        return False
    if base is None or up.want < int(cfg.get("min_want", 5)):
        return False
    gap_ok = (price_ - base >= float(cfg.get("sold_gap_min", cfg.get("min_upside", 15)))
              and price_ >= float(cfg.get("sold_ratio_min", 2.0)) * max(base, 1.0))
    demand = up.want / max(up.for_sale or 0, 1) >= float(cfg.get("demand_min", 10))
    want_gap = up.want - (common.want if common else 0) >= int(cfg.get("want_gap_min", 25))
    return gap_ok and (demand or want_gap)


def special(q: Pressing, cfg: dict) -> str:
    """The kind of copy a pressing is, when it is not a plain release: 'Promo', 'Test
    Pressing', 'Misprint' ... from its Discogs format ([pressing] long_shot_formats)."""
    fmt = [f.strip().lower() for f in (q.fmt or "").split(",")]
    return next((k for k in cfg.get("long_shot_formats", []) if k.lower() in fmt), "")


def long_shot(q: Pressing, cfg: dict) -> bool:
    """A pressing unlikely in a home-country bin: from another country, or a promo, test
    pressing, acetate or misprint. Off with no [pressing] home_countries."""
    home = cfg.get("home_countries") or []
    if not home:
        return False
    return bool(special(q, cfg)) or (bool(q.country) and q.country not in home)


_SAYS = {"UK": ("england", "great britain", "gt. britain", "made in uk", "u.k."),
         "Canada": ("canada",), "Germany": ("germany",), "Japan": ("japan",)}
_PROMO = ("promo", "promotional", "not for sale", "audition", "dj copy", "test pressing",
          "white label", "demonstration")


def country_seen(country: str, text: str) -> bool:
    """The text read off the record says it was made in `country`. England and the like need
    "made in" or "printed in": US labels of British acts say "Recorded in England"."""
    low = (text or "").lower()
    if not country:
        return False
    if country == "UK":
        return bool(re.search(r"\b(made|printed|manufactured|pressed) (and \w+ )?in (the )?"
                              r"(england|great britain|gt\.? britain|u\.?k\b)", low))
    return any(re.search(rf"\b{re.escape(w)}\b", low)
               for w in (country.lower(), *_SAYS.get(country, ())))


def rare_variant(have: int | None, common_have: int | None, year: int | None,
                 common_year: int | None, cfg: dict) -> bool:
    """A pressing so much scarcer than the common copy ([pressing] rare_share of its owners:
    brown vinyl, a half-speed master, an audiophile disc) that the copy in the bin is hardly
    ever it: a long shot, not a reason to head the list (Captain Fantastic, 2026-12-15). Not
    an original next to a much later reissue: the label tells those apart."""
    if have is None or not common_have:
        return False
    if year and common_year and common_year >= year + int(cfg.get("reissue_gap") or 15):
        return False
    return have < float(cfg.get("rare_share", 0)) * common_have


def shot(e: dict, country: str, note: str = "") -> str:
    """A long shot on one line: which pressing, its price, what to look for."""
    from crategoblin.price.rank import money

    s = " ".join(str(x) for x in (e.get("year"), e.get("label"), country, e.get("catno")) if x)
    if e.get("sold") is not None:
        s += f": {money(e['sold'])} sold-based"
    elif e.get("ask") is not None:
        s += f": {money(e['ask'])} asking"
    return s + (f" ({note})" if note else "")


def told_apart(eds: list[dict]) -> bool:
    """Give two editions of one name what differs between them (catalog number, country);
    False when the data shows no difference, so nobody could say which it is."""
    if len(eds) < 2 or eds[0]["name"] != eds[1]["name"]:
        return True
    a, b = eds[0], eds[1]
    for k in ("catno", "country"):
        if a.get(k) and b.get(k) and _alnum(a[k]) != _alnum(b[k]):
            for e in (a, b):
                e["name"] = f"{e['name']} {e[k]}"
            return True
    return False


def long_shot_seen(q: Pressing, text: str, reads: list[dict]) -> bool:
    """The video gives a long shot a reason: its catalog number or label read with it (the
    identify step settles those), its country or a promo mark in the text read."""
    low = " ".join([text or "", *(str(v) for r in reads for v in r.values())]).lower()
    if country_seen(q.country, low):
        return True
    return bool(special(q, {"long_shot_formats": ["Promo", "Test Pressing", "White Label"]})
                ) and any(w in low for w in _PROMO)


def could_be(up: Pressing, common: Pressing | None, cfg: dict) -> bool:
    """Whether `up` can pass opportunity()'s demand test at any price: the test needs
    `min_want` wants, and either wants per copy for sale (so at least `demand_min` wants)
    or `want_gap_min` more wants than the common edition. From the versions list alone."""
    if up.want < int(cfg.get("min_want", 5)):
        return False
    return (up.want >= float(cfg.get("demand_min", 10))
            or up.want - (common.want if common else 0) >= int(cfg.get("want_gap_min", 25)))


def _name(q: Pressing, other: Pressing | None, up: bool) -> str:
    """'1974 original', '2014 reissue', else 'year label'."""
    if q.year and other and other.year:
        if up and q.year < other.year:
            return f"{q.year} original"
        if not up and q.year > other.year:
            return f"{q.year} reissue"
    return " ".join(str(x) for x in (q.year, q.label) if x) or "other pressing"


def choice(q: Pressing, other: Pressing | None) -> str:
    """What to look for on the copy, from what differs between the two in the data:
    label and catalog number, else the catalog number, else year/country/sound; '' when
    the data shows no difference."""
    if other is None or _alnum(q.label) != _alnum(other.label):
        return f"{q.label} {q.catno}".strip()
    if q.catno and _alnum(q.catno) != _alnum(other.catno):
        return q.catno
    mine = [str(q.year or ""), q.country, _sound(q.fmt)]
    if mine == [str(other.year or ""), other.country, _sound(other.fmt)]:
        return ""
    return " ".join(b for b in mine if b)


def editions(up: Pressing, common: Pressing | None, cfg: dict) -> list[dict]:
    """The two editions of a Check pressing row, with equal weight: the sought-after one
    and the common one (name, label, catalog number, sold-based at the grade, asking,
    for sale, want, and the choice that confirms it)."""
    out = []
    for q, other, role in ((up, common, "up"), (common, up, "common")):
        if q is None:
            continue
        out.append({"id": q.id, "role": role, "name": _name(q, other, role == "up"),
                    "label": q.label, "catno": q.catno, "year": q.year, "country": q.country,
                    "sold": q.sold, "grade": cfg.get("sold_grade", "VG"), "ask": q.ask,
                    "for_sale": q.for_sale, "want": q.want, "have": q.have,
                    "choice": choice(q, other)})
    told_apart(out)
    return out


def mark_upside(p, up: Pressing, common: Pressing | None) -> None:
    """Which pressing the upside is (and the common one): for the row's second price, a
    ruling on the record ("It's the original"), and its link."""
    p.upside_id, p.upside_year, p.upside_listed = up.id, up.year, up.for_sale
    p.common_id = common.id if common else ""
