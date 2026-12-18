"""Price the records a run named and rank them, most promising first.

Value is a placeholder from what a plain Discogs token can read: lowest asking prices
(Discogs' price suggestions need seller settings). The exact pressing in the crate is not
known, so a master is priced at what a common copy goes for: the cheapest asking price
among its most-owned vinyl pressings, never one pressing that happens to be Discogs'
"main" one. Pressings differ a lot (an original can ask $20 where the common reissue
asks $1), so the spread is kept as a range. Asking prices, not sale prices: a floor.

Liquidity ("how fast does it sell") is also a placeholder: community want count across
pressings against copies for sale. It nudges the ranking (a slow $40 record should not
automatically beat a fast $20 one) and gives at most one quiet hint.
"""
from __future__ import annotations

import math
import re
import sqlite3
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import pairwise

from rapidfuzz import fuzz, utils

from crategoblin.identify import storenote
from crategoblin.price import confidence as conf_mod
from crategoblin.price.discogs import Client, DiscogsError


@dataclass
class Priced:
    t: float
    artist: str
    title: str
    kind: str                 # "master" or "release"
    id: str
    value: float | None = None        # USD, what a common copy asks (see common_price)
    value_low: float | None = None    # USD, cheapest copy of any pressing or format
    value_high: float | None = None   # USD, the dearest of the pressings checked (a range)
    source: str = ""                  # where value came from
    want: int = 0
    have: int = 0
    for_sale: int = 0
    quest: bool = False
    quest_match: str = ""             # "this pressing" or "album on want list" (quest.py)
    owned: str = ""                   # in the owner's collection: "this pressing" or another
    tier: str = ""
    flip: bool = False
    liquidity: float = 0.0            # log10(want per copy for sale), clipped
    hint: str = ""                    # "sells fast", "sells slow" or ""
    score: float = 0.0                # what the ranking sorts by
    price_have: int | None = None     # collectors who own the priced pressing
    price_for_sale: int | None = None # copies of the priced pressing listed
    price_want: int | None = None     # wants of the priced pressings ("sells fast" uses these)
    crop: str = ""
    sightings: int = 1                # crops that named this entry
    value_own: float | None = None    # this entry's own main-pressing price
    album_entries: int = 1            # Discogs masters priced together for this album
    rough: bool = False               # priced by the quick first pass only (see price_run)
    master_of: str = ""              # a release's master, to fold duplicate sightings
    trust: str = ""                   # "low" when one ambitious listing sets the price
    conf: float = 1.0                 # match confidence, see confidence.py
    why: list[str] = field(default_factory=list)
    check: bool = False               # shown under "check these", not ranked by price
    # the pressing check (pressing.py)
    common_ids: list[str] = field(default_factory=list)  # pressings the price came from
    reads: list[dict] = field(default_factory=list)  # edition print read off the frames
    text: str = ""                    # all text read off its frames
    check_pressing: bool = False      # a dearer pressing exists: "Check pressing" group
    value_upside: float | None = None # what that pressing asks
    upside_if: str = ""               # "if 1957 original"
    upside_id: str = ""               # that pressing's release id
    upside_year: int | None = None    # and its year
    upside_listed: int | None = None  # how many copies of it are for sale
    common_id: str = ""               # the pressing the price came from (when one)
    reissue_note: str = ""            # "2014 reissue": the price is a reissue's (scarce original)
    tells: list[str] = field(default_factory=list)  # how to tell them apart at the bin
    pressing: str = ""                # "pressing identified from catalog number WGM-8113"
    pressing_ids: list[str] = field(default_factory=list)  # the pressings it settled on
    suggested: dict = field(default_factory=dict)  # Discogs price suggestions by pressing (suggest.py)
    editions: list[dict] = field(default_factory=list)  # a Check pressing's two editions
    big: bool = False                 # an unsure match priced at or above the Flip line
    # good listen (listen.py): the community rating, not the price
    rating: float | None = None       # Discogs average, 0-5
    votes: int = 0                    # how many rated it
    good_listen: float | None = None  # vote-weighted rating plus a lift for wants
    name_read: bool | None = None     # the OCR read a word of the name (None: read too little)
    catno: str = ""                   # catalog number read off the label (45s mode)
    names: list = field(default_factory=list)  # the matched release's artists and track titles
    catnos: list = field(default_factory=list)  # the matched release's catalog numbers
    version_catnos: list = field(default_factory=list)  # a master's vinyl versions' numbers
    long_shots: list = field(default_factory=list)  # pressings left out of Check pressing
    set: dict = field(default_factory=dict)      # 2+ vinyl discs: {"discs", "box", "sides"} (sets.py)
    set_seen: dict = field(default_factory=dict)  # sides/discs read off its label (sets.py)
    handwriting: str = ""             # an act's name written on the cover by hand
    sleeve: str = ""                  # 45s: "loose", "picture sleeve", ... (identify/sleeve.py)
    store_price: float | None = None  # on the shop's sticker or note (identify/storenote.py)
    store_notes: list = field(default_factory=list)  # [{"note": "UK import", "sure": True}]
    store_crop: str = ""              # the picture that price was read on
    store_unread: bool = False        # the shop's note is there, its price was not read
    errors: list[str] = field(default_factory=list)

    @property
    def url(self) -> str:
        return f"https://www.discogs.com/{self.kind}/{self.id}"


def tier(value: float | None, tiers: dict[str, float]) -> str:
    """The highest tier whose lower bound the value reaches, judged on the whole-dollar
    price shown, so a "$10" is always gold."""
    if value is None:
        return ""
    value = round(value)
    best = ""
    for name, low in sorted(tiers.items(), key=lambda kv: kv[1]):
        if value >= low:
            best = name
    return best


def flip_profit(value: float | None, cfg: dict, shelf_price: float | None = None) -> float | None:
    """Resale value after fees, minus the shelf price and the time to grade, clean, list."""
    if value is None:
        return None
    shelf = cfg["default_shelf_price"] if shelf_price is None else shelf_price
    labour = cfg["hourly_rate"] * cfg["minutes_per_record"] / 60
    return value * (1 - cfg["fee_rate"]) - shelf - labour


def liquidity(want: int, for_sale: int, cap: float = 1.0) -> float:
    """log10 of wants per copy for sale, clipped to [-cap, cap]: 0 means one want per copy."""
    ratio = (want + 1) / (for_sale + 1)
    return max(-cap, min(cap, math.log10(ratio)))


def hint(want: int, liq: float, cfg: dict) -> str:
    if want >= cfg["fast_min_want"] and liq >= cfg["fast_at"]:
        return "sells fast"
    if liq <= cfg["slow_at"]:
        return "sells slow"
    return ""


def score(p: Priced, cfg: dict) -> float:
    """Value nudged by liquidity: x(1 + weight * liquidity) when the adjustment is on."""
    if p.value is None:
        return -1.0
    if not cfg.get("adjust_ranking", True):
        return p.value
    return p.value * (1 + cfg["weight"] * p.liquidity)


def _money(d: dict | float | None) -> float | None:
    if isinstance(d, dict):
        d = d.get("value")
    return float(d) if isinstance(d, (int, float)) else None


def _vinyl(ver: dict, fcfg: dict | None = None) -> bool:
    """A version of an allowed kind of vinyl ([formats]: LP unless a 45s mode says)."""
    from crategoblin.price.formats import version_ok

    return version_ok(ver, fcfg)


def _community(ver: dict) -> tuple[int, int]:
    c = ver.get("stats", {}).get("community", {})
    return int(c.get("in_collection") or 0), int(c.get("in_wantlist") or 0)


@dataclass
class Common:
    """A master's price when the pressing is unknown (see common_price)."""
    value: float | None = None
    high: float | None = None
    have: int = 0
    want: int = 0
    for_sale: int = 0
    pressings: int = 0
    source: str = ""
    ids: list[str] = field(default_factory=list)


def common_price(client: Client, versions: list[dict], main, n: int,
                 fcfg: dict | None = None) -> Common:
    """What a common copy goes for: the lowest asking price among the master's `n`
    most-owned pressings of an allowed kind of vinyl (LP by default; never a CD,
    cassette or other format, and no price at all when the master has none). The range's top end also
    takes Discogs' main pressing, which is often a scarcer original. `have`, `want` and
    `for_sale` add up over the pressings that have a price, so trust and "sells fast"
    judge the same copies the price comes from."""
    pool = [v for v in versions if _vinyl(v, fcfg)]
    pool.sort(key=lambda v: (-_community(v)[0], str(v.get("id"))))
    out = Common()
    asks = []
    for ver in pool[:n]:
        try:
            st = client.marketplace_stats(ver["id"])
        except DiscogsError:
            continue  # one pressing's stats missing: judge by the others
        price = _money(st.get("lowest_price"))
        if price is None:
            continue
        have, want = _community(ver)
        asks.append(price)
        out.ids.append(str(ver.get("id")))
        out.have, out.want = out.have + have, out.want + want
        out.for_sale += int(st.get("num_for_sale") or 0)
    if main and str(main) not in {str(v.get("id")) for v in pool[:n]} and any(
            str(v.get("id")) == str(main) for v in pool):
        try:
            top = _money(client.marketplace_stats(main).get("lowest_price"))
        except DiscogsError:
            top = None
        out.high = max([top] + asks) if top is not None else None
    if asks:
        out.value, out.pressings = min(asks), len(asks)
        out.high = max(asks + ([out.high] if out.high else []))
        out.source = ("lowest asking price, most-owned pressing" if len(asks) == 1 else
                      f"lowest asking price over the {len(asks)} most-owned pressings")
    return out


def _versions(client: Client, master_id) -> list[dict]:
    v = client.get(f"/masters/{master_id}/versions", {"page": 1, "per_page": 100})
    return v.get("versions", [])


def _main_release(client: Client, master_id: int | str, con=None):
    """A master's main release: from the local catalog (the dump) when it knows it, else
    one API request."""
    if con is not None:
        try:
            row = con.execute("SELECT main_release_id FROM masters WHERE master_id = ?",
                              (int(master_id),)).fetchone()
        except (ValueError, sqlite3.Error):
            row = None
        if row and row[0]:
            return row[0]
    return client.master(master_id).get("main_release")


def _main_price(client: Client, master_id: int | str, n: int = 3,
                fcfg: dict | None = None, con=None) -> float | None:
    """A sibling master's common-copy price (album.py's median takes these). Never the
    master's own lowest price: Discogs gives that over every format, CDs included."""
    return common_price(client, _versions(client, master_id),
                        _main_release(client, master_id, con), n, fcfg).value


def lookup(client: Client, p: Priced, quest_masters: set[str], con=None,
           acfg: dict | None = None) -> None:
    """Fill value, demand and supply for one record from the Discogs API.

    A master is priced at what a common copy asks (common_price). When the local
    catalog lists other masters for the same album (see album.py), the price is the
    median over all of them, so it does not swing with which one a run happened to name.
    """
    from crategoblin.price.formats import for_versions

    try:
        if p.kind == "master":
            m = client.master(p.id)
            p.value_low = _money(m.get("lowest_price"))
            p.for_sale = int(m.get("num_for_sale") or 0)
            versions = _versions(client, p.id)
            for ver in versions:
                have, want = _community(ver)
                p.want += want
                p.have += have
                p.quest |= bool(ver.get("stats", {}).get("user", {}).get("in_wantlist"))
            n = int((acfg or {}).get("common_pressings", 3))
            fcfg = for_versions(versions, (acfg or {}).get("formats"))
            p.version_catnos = sorted({n.strip() for v in versions if _vinyl(v, fcfg)
                                       for n in str(v.get("catno") or "").split(",")
                                       if n.strip()})
            c = common_price(client, versions, m.get("main_release"), n, fcfg)
            if c.value is not None:
                p.value, p.value_high, p.source = c.value, c.high, c.source
                p.price_have, p.price_want, p.price_for_sale = c.have, c.want, c.for_sale
                p.common_ids = c.ids
            else:  # the master's own lowest price mixes CDs, tapes and singles: not used
                p.value_low = None
                p.source = ("no copy for sale" if any(_vinyl(v, fcfg) for v in versions)
                            else "no LP on Discogs (singles or other formats only)")
            p.quest |= p.id in quest_masters
            p.value_own = p.value
            # a well-listed entry has a price of its own: thinly listed duplicate entries
            # (a bootleg, a two-album set) may lower it but never lift it
            backed = (p.value is not None and p.price_for_sale is not None
                      and p.price_for_sale >= int((acfg or {}).get("own_min_listings", 10**9)))
            if con is not None and acfg and acfg.get("enabled", True):
                from statistics import median

                from crategoblin.price.album import siblings
                ids = siblings(con, p.id, acfg)
                if len(ids) > 1:
                    prices = [x for x in [p.value] + [_main_price(client, i, n, fcfg, con)
                                                       for i in ids[1:]] if x is not None]
                    if len(prices) > 1 and not (backed and median(prices) > p.value):
                        p.value = round(median(prices), 2)
                        p.album_entries = len(prices)
                        p.source = (f"median lowest asking price over {len(prices)} "
                                    "Discogs entries for this album")
        else:
            r = client.release(p.id)
            p.names = release_names(r)
            p.catnos = [str(lb.get("catno") or "") for lb in r.get("labels") or []]
            p.master_of = str(r.get("master_id") or "")
            c = r.get("community", {})
            p.want, p.have = int(c.get("want") or 0), int(c.get("have") or 0)
            p.for_sale = int(r.get("num_for_sale") or 0)
            from crategoblin.price.formats import release_ok

            if release_ok(r, (acfg or {}).get("formats")):
                p.value = p.value_low = _money(r.get("lowest_price"))
                p.source = "lowest asking price, this pressing"
                p.price_have, p.price_for_sale = p.have, p.for_sale
            else:
                p.source = "not an LP (a single or another format): not priced"
    except DiscogsError as e:
        p.errors.append(str(e))


def rough_lookup(client: Client, p: Priced, quest_masters: set[str], con=None,
                 acfg: dict | None = None) -> None:
    """The quick first pass: one Discogs request per record. A master is priced at its
    main pressing's lowest asking price, the main pressing taken from the local catalog;
    the full lookup adds demand, other pressings and the album's other masters. A
    release's one request is already its full lookup."""
    main = None
    if p.kind == "master" and con is not None:
        row = con.execute("SELECT main_release_id FROM masters WHERE master_id = ?",
                          (int(p.id),)).fetchone()
        main = row[0] if row and row[0] else None
        if main is not None:
            # Discogs' main pressing may be a CD or a single: price it roughly only when
            # the catalog knows it is vinyl of an allowed kind (else the full lookup)
            from crategoblin.identify.catalog import has_kinds

            if has_kinds(con):  # (a catalog built before kinds were kept cannot tell)
                allowed = set(((acfg or {}).get("formats") or {}).get("allowed", ["LP"]))
                got = con.execute("SELECT fmt FROM releases WHERE release_id = ?",
                                  (int(main),)).fetchone()
                if got is None or got[0] not in allowed:
                    main = None
    if main is None:
        lookup(client, p, quest_masters, con, acfg)
        return
    try:
        st = client.marketplace_stats(main)
    except DiscogsError as e:
        p.errors.append(str(e))
        return
    p.value = p.value_own = _money(st.get("lowest_price"))
    p.for_sale = p.price_for_sale = int(st.get("num_for_sale") or 0)
    p.quest = p.id in quest_masters
    p.source = "rough price: lowest asking price, main pressing (not checked)"
    p.rough = True


def flip_line(cfg: dict) -> float:
    """The lowest value at which a record clears the Flip bar (see flip_profit)."""
    labour = cfg["hourly_rate"] * cfg["minutes_per_record"] / 60
    return (cfg["default_shelf_price"] + labour) / (1 - cfg["fee_rate"])


def _refined(client: Client, p: Priced, quest_masters: set[str], con, acfg) -> Priced:
    q = Priced(p.t, p.artist, p.title, p.kind, p.id)
    q.sightings, q.crop, q.conf, q.why = p.sightings, p.crop, p.conf, list(p.why)
    q.reads, q.text, q.name_read, q.catno = p.reads, p.text, p.name_read, p.catno
    q.handwriting, q.sleeve = p.handwriting, p.sleeve
    q.store_price, q.store_notes, q.store_unread = p.store_price, p.store_notes, p.store_unread
    q.store_crop = p.store_crop
    lookup(client, q, quest_masters, con, acfg)
    return q


def _key(e: dict) -> tuple[str, str] | None:
    if e.get("master_id"):
        return ("master", str(e["master_id"]))
    if e.get("release_id"):
        return ("release", str(e["release_id"]))
    return None


def records(preds: list[dict], ccfg: dict | None = None) -> list[Priced]:
    """One entry per named record, in video order. Its match confidence is the best
    over its sightings; another crop naming the same record counts as agreement."""
    groups: dict[tuple[str, str], list[dict]] = {}
    for e in sorted(preds, key=lambda e: float(e["t"])):
        k = _key(e)
        if k:
            groups.setdefault(k, []).append(e)
    out, crate = [], storenote.named(preds)
    for k, es in groups.items():
        p = Priced(float(es[0]["t"]), es[0].get("artist") or "", es[0].get("title") or "", *k)
        p.sightings = len(es)
        p.crop = es[0].get("crop") or ""
        for e in es:
            for k in ("vlm_read", "claude_read"):
                if isinstance(e.get(k), dict):
                    p.reads.append(e[k])
        noted = {c: f for e in es for c, f in (e.get("store") or {}).items()}
        vars(p).update(storenote.settle(noted, list(noted), p.title, p.artist, crate))
        storenote.respell(p.store_notes, " ".join(e.get("ocr_text") or "" for e in es))
        p.handwriting = next((e["handwriting"] for e in es if e.get("handwriting")), "")
        sleeves = [e["sleeve"] for e in es if e.get("sleeve")]
        p.sleeve = max(set(sleeves), key=sleeves.count) if sleeves else ""
        p.text = " ".join(filter(None, [e.get("ocr_text") or "" for e in es] + [
            str(r.get("other_text") or "") for r in p.reads]))
        p.catno = label_catno(p.reads)
        if ccfg:
            p.name_read = conf_mod.name_read(
                p.artist, p.title, " ".join(e.get("ocr_text") or "" for e in es), ccfg)
            scored = [(*conf_mod.confidence(e, len(es), ccfg), e) for e in es]
            p.conf, p.why, best = max(scored, key=lambda s: s[0])
            p.crop = best.get("crop") or p.crop
            own = next((e for e in es if e.get("method") == "added"), None)
            if own:  # named by the owner (identify/added.py): its own frame, nothing to doubt
                p.t, p.conf, p.why, p.crop = float(own["t"]), 1.0, [], own.get("crop") or p.crop
        out.append(p)
    return out


def price_run(client: Client, preds: list[dict], cfg: dict, quest_masters: set[str],
              log: Callable[[str], None] = lambda s: None, con=None,
              partial: Callable[[list[Priced]], None] | None = None, every: int = 10,
              refine: bool = True, reader=None) -> list[Priced]:
    """Look up every named record and rank them (best first).

    Sure matches are priced before unsure ones, and every `every` records `partial` gets
    the ranking of those priced so far, so a page can show the best finds early.

    With [two_pass] enabled, pricing goes in two passes to save Discogs requests:
    1. one request per record gives every record a rough price (rough_lookup);
    2. records are then looked up in full, highest rough value first, while they could
       still matter: a record is left rough when even its best case (rough price, best
       demand) cannot reach the ranking's top `top` sure records or the Flip line.
       The album's other masters can move a price a lot, so those are always looked up.
    The top `top` and every Flip are then the same as with the full lookup for all.
    With refine=False only the first pass runs.
    """
    out = records(preds, cfg.get("confidence"))
    tp = cfg.get("two_pass") or {}
    two = bool(tp.get("enabled")) and con is not None
    min_conf = (cfg.get("confidence") or {}).get("min", 0)
    order = sorted(out, key=lambda p: p.conf < min_conf)  # stable: video order within
    first = rough_lookup if two else lookup
    if partial:  # every name at once, marked "pricing…" until its price is in (pmg 2026-12-14)
        for p in out:
            p.pending = True
        partial(_snapshot(out, cfg, con))
    for n, p in enumerate(order, 1):
        first(client, p, quest_masters, con, cfg.get("album"))
        p.__dict__.pop("pending", None)
        if n % 5 == 0 or n == len(out):
            log(f"priced {n}/{len(out)} ({client.requests} requests)")
        if partial and n % every == 0 and n < len(out):
            partial(_snapshot(out, cfg, con))
    if two and not refine:
        settle(out, cfg, con)
        return out
    if two:
        if partial:
            partial(_snapshot(out, cfg, con))
        log(f"rough prices for all {len(out)} ({client.requests} requests)")
        refine_pass(client, out, cfg, quest_masters, con, log, partial, every)
    if (cfg.get("pressing") or {}).get("enabled"):
        if partial:
            partial(_snapshot(out, cfg, con))
        pressing_pass(client, out, cfg, quest_masters, con, log, reader)
    settle(out, cfg, con)
    if (cfg.get("suggestions") or {}).get("enabled"):
        from crategoblin.price.suggest import suggest_pass

        suggest_pass(client, out, cfg["suggestions"], log)
    if (cfg.get("good_listen") or {}).get("enabled"):
        from crategoblin.price.listen import listen_pass

        listen_pass(client, out, cfg["good_listen"], log)
    if (cfg.get("sets") or {}).get("enabled"):
        from crategoblin.price.sets import set_pass

        set_pass(client, out, log, int(cfg["sets"].get("pressings", 3)))
    return out


def pressing_pass(client: Client, out: list[Priced], cfg: dict, quest_masters: set[str],
                  con, log: Callable[[str], None] = lambda s: None, reader=None) -> None:
    """Pass 3: the pressing check (pressing.py) for every sure master, after the ranking
    is already shown; a rough record that has a pressing worth checking is looked up in
    full first."""
    from crategoblin.price import pressing

    pcfg = {**cfg["pressing"], "common_pressings": (cfg.get("album") or {}).get(
        "common_pressings", 3), "formats": (cfg.get("album") or {}).get("formats"),
        "suggestions": cfg.get("suggestions") or {}}
    trust = cfg.get("price_trust") or {"min_have": 0, "max_listings": -1}
    ccfg = cfg.get("confidence") or {}
    sure_at = ccfg.get("flip_min", ccfg.get("min", 0))  # as sure as a FLIP needs
    flagged = found = 0
    for i, p in enumerate(list(out)):
        if p.kind != "master" or round(p.conf, 6) < sure_at:
            continue  # a doubtful name is no reason to look for a dearer pressing
        q = pressing.check(client, p, pcfg, trust, reader,
                           lambda r: _refined(client, r, quest_masters, con, cfg.get("album")))
        out[i] = q
        flagged += q.check_pressing
        found += bool(q.pressing)
    log(f"pressing check: {flagged} to check, {found} settled by the video "
        f"({client.requests} requests)")


def refine_pass(client: Client, out: list[Priced], cfg: dict, quest_masters: set[str],
                con, log: Callable[[str], None] = lambda s: None,
                partial: Callable[[list[Priced]], None] | None = None,
                every: int = 10) -> None:
    """Pass 2 of price_run: replace rough prices by full lookups where they can matter."""
    from crategoblin.price.album import siblings

    tp, acfg = cfg["two_pass"], cfg.get("album") or {}
    top = int(tp.get("top", 20))
    slack = float(tp.get("slack", 1.0))
    best = 1 + cfg["liquidity"]["weight"] * cfg["liquidity"]["cap"] \
        if cfg["liquidity"].get("adjust_ranking", True) else 1.0
    flip_at = flip_line(cfg["flip"])

    def album(p: Priced) -> bool:
        return acfg.get("enabled", True) and len(siblings(con, p.id, acfg)) > 1

    def must(p: Priced) -> bool:
        return p.value is None or p.quest or album(p)

    def bar() -> float:
        """The top-th best score among sure records looked up in full so far, of those
        left in the ranking once two names for one record are folded together."""
        done = _snapshot(out, cfg, con)
        sure = [p.score for p in done if not p.check and not p.rough]
        return sure[top - 1] if len(sure) >= top else -1.0

    todo = sorted((p for p in out if p.rough),
                  key=lambda p: (not must(p), -(p.value or 0)))
    refined = left = 0
    for p in todo:
        if not must(p):
            check = p.conf < (cfg.get("confidence") or {}).get("min", 0)
            if p.value * slack < flip_at and (check or p.value * best * slack < bar()):
                left += 1
                continue
        i = next(i for i, q in enumerate(out) if q is p)
        out[i] = _refined(client, p, quest_masters, con, acfg)
        refined += 1
        if partial and refined % every == 0:
            partial(_snapshot(out, cfg, con))
        if refined % 10 == 0:
            log(f"checked {refined} ({client.requests} requests)")
    log(f"checked {refined} records in full, {left} left rough "
        f"({client.requests} requests)")


def _snapshot(ps: list[Priced], cfg: dict, con) -> list[Priced]:
    import copy

    snap = copy.deepcopy(ps)
    settle(snap, cfg, con)
    return snap


def settle(out: list[Priced], cfg: dict, con=None) -> None:
    """Merge a pressing into its master, fold two names for one record, then rank."""
    masters = {p.id: p for p in out if p.kind == "master"}
    for p in [p for p in out if p.kind == "release" and p.master_of in masters]:
        m = masters[p.master_of]
        m.conf, m.why = max((m.conf, m.why), (p.conf, p.why), key=lambda cw: cw[0])
        out.remove(p)

    def credit(p: Priced) -> str:
        if con is None or p.kind != "master":
            return ""
        row = con.execute("SELECT artist FROM masters WHERE master_id = ?",
                          (int(p.id),)).fetchone()
        return row[0] if row else ""

    fold_neighbours(out, cfg.get("fold_seconds", 2.0), credit)
    finalize(out, cfg)


def _plain(s: str) -> str:
    """Lower case, accents and punctuation dropped."""
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return utils.default_process(s)


def _fold_order(p: Priced) -> tuple:
    """Which entry names an album named twice: the surer match, then the one more crops
    named, then the one with a price, then the lower Discogs id (stable across runs)."""
    return (-p.conf, -p.sightings, p.value is None, p.kind != "master", int(p.id))


def fold_neighbours(out: list[Priced], seconds: float,
                    credit: Callable[[Priced], str] = lambda p: "") -> None:
    """Two crops a moment apart that named the same album under two catalog entries
    (Discogs has duplicate masters) are one record; see _fold_order for which stays.
    Artists match on the names shown or on the entries' full catalog credits (one
    entry may be filed under the composer, the other under the orchestra)."""
    ordered = sorted(out, key=lambda p: p.t)
    for a, b in pairwise(ordered):
        if a not in out or b not in out or b.t - a.t > seconds:
            continue
        if fuzz.token_set_ratio(_plain(a.title), _plain(b.title)) < 85:
            continue
        ca, cb = credit(a), credit(b)
        if (fuzz.token_set_ratio(_plain(a.artist), _plain(b.artist)) >= 70
                or (ca and cb and fuzz.token_set_ratio(_plain(ca), _plain(cb)) >= 70)):
            _, drop = sorted((a, b), key=_fold_order)
            out.remove(drop)


def release_names(r: dict) -> list[str]:
    """Artists and titles of a Discogs release: its title, every track, and every artist
    credited on it or on a track (an EP is filed under its album, its label shows songs)."""
    names = [str(r.get("title") or "")]
    names += [str(a.get("name") or "") for a in r.get("artists") or []]
    for t in r.get("tracklist") or []:
        names.append(str(t.get("title") or ""))
        names += [str(a.get("name") or "") for a in (t.get("artists") or []) + (t.get("extraartists") or [])]
    return [n for n in names if n]


WORD = re.compile(r"[a-z0-9]+")
COMMON = frozenset(["the", "and", "his", "her", "with", "orchestra", "chorus", "band", "from", "for", "you", "your", "are", "not"])


def _words(text: str) -> set[str]:
    return {w for w in WORD.findall(text.lower()) if len(w) >= 4 and w not in COMMON}


def _catno_key(catno: str) -> str:
    return re.sub(r"[^a-z0-9]", "", catno.lower())


def label_catno(reads: list[dict]) -> str:
    """The catalog number read on a label. The number printed as the label's catalog
    field wins over a code read elsewhere on it (a side or matrix code such as LB-2445
    or J-CSP 6 is not the catalog number: pmg's review, 2026-12-13)."""
    for key in ("catalog_number_label", "catalog_number"):
        hit = next((str(r[key]).strip() for r in reads if str(r.get(key) or "").strip()), "")
        if hit:
            return hit
    return ""


def shown_catno(p) -> str:
    """The catalog number to show: the matched pressing's own (Discogs) number nearest to
    what was read, so a misread digit (F-53914 for F-55914) is not shown as the record's;
    what was read when nothing was matched to a pressing."""
    from rapidfuzz import fuzz

    nums = [c for c in getattr(p, "catnos", []) or [] if c]
    if not nums and p.catno:
        return near_version(p.catno, getattr(p, "version_catnos", []) or [])
    if not nums or not p.catno:
        return p.catno
    best = max(nums, key=lambda c: fuzz.ratio(_catno_key(c), _catno_key(p.catno)))
    return best if fuzz.ratio(_catno_key(best), _catno_key(p.catno)) >= 60 else p.catno


def near_version(read: str, nums: list[str]) -> str:
    """A master match: the number of one of its vinyl versions that differs from what was
    read by one character put for another (LSP-4398 for LSP-4318, ST-1247 for ST-1747);
    else what was read. Shown only: it pins no pressing and changes no price. A dropped or
    added character is not taken (5515 is not 515), nor another prefix on the same digits
    (LM-1817 and LSC 1817 are the mono and stereo pressings)."""
    from rapidfuzz.distance import Levenshtein

    plain = _catno_key(read)
    if not plain or not nums or any(_catno_key(n) == plain for n in nums):
        return read
    def dist(n: str) -> int:
        return Levenshtein.distance(_catno_key(n), plain, weights=(2, 2, 1))
    best = min(nums, key=dist)
    return best if dist(best) <= 1 else read


def label_doubt(p: Priced) -> str:
    """Why a 45's match is not yet sure from what its label says, or "".

    - the label's catalog number is the match's, but neither the artist nor a song read
      on the label is on that release (an album side or another record shares it);
    - the label's catalog number is not the match's and the artist read is not on it
      either (the same song title by someone else)."""
    if not p.catno:
        return ""
    def said(*keys):
        return _words(" ".join(str(r.get(k) or "") for r in p.reads for k in keys))
    known = _words(" ".join([p.artist, p.title, *p.names]))
    artist, songs = said("artist"), said("title", "other_text")
    artist_ok, song_ok = bool(artist & known), bool(songs & known)
    plain = _catno_key(p.catno)
    same = [c for c in p.catnos if c and (_catno_key(c) == plain or (len(plain) >= 4 and (
        _catno_key(c).endswith(plain) or plain.endswith(_catno_key(c)))))]
    if same and (artist or songs) and not (artist_ok or song_ok):
        return "catalog number only"
    if p.catnos and not same and artist and not artist_ok:
        return "catalog number and artist on the label differ"
    return ""


def finalize(out: list[Priced], cfg: dict) -> None:
    liq = cfg["liquidity"]
    for p in out:
        p.tier = tier(p.value, cfg["tiers"])
        p.trust = price_trust(p, cfg.get("price_trust"))
        profit = flip_profit(p.value, cfg["flip"], p.store_price)
        ccfg = cfg.get("confidence") or {}
        sure = round(p.conf, 6) >= ccfg.get("flip_min", 0.0)  # 0.7999999 is 0.8
        thin_n = int((cfg.get("price_trust") or {}).get("thin_listings", 0))
        few = int((cfg.get("price_trust") or {}).get("few_owners", 0))
        thin = (p.price_for_sale is not None and 0 < p.price_for_sale <= thin_n
                or p.price_have is not None and p.price_have <= few and p.want <= few)
        p.flip = (profit is not None and profit > 0 and p.trust != "low" and not p.rough
                  and sure and not thin)  # one listing is not a market to sell into
        p.check = bool(ccfg) and ccfg.get("guard", True) and p.conf < ccfg["min"]
        guard = cfg.get("price_guard") or {}
        if (guard and p.value is not None and p.value >= guard["min_value"]
                and (p.trust == "low" or not sure) and not p.rough):
            # a high price that rests on one ambitious listing or on a doubtful match is
            # not a find yet: it waits in "check these", ranked low
            p.check = True
            p.why = [*p.why, "price from one listing" if p.trust == "low" else "unsure match"]
        doubt = label_doubt(p) if ccfg.get("catno_agree") and not p.check else ""
        if doubt:
            # an album's side or another record can share a catalog number or a song
            # title: the name waits until the label's artist or a song agrees
            p.check, p.flip = True, False
            p.why = [*p.why, doubt]
        claim = (p.check_pressing or p.flip or (p.value is not None and p.value >= ccfg.get(
            "big_claim_value", float("inf"))))
        if ccfg.get("big_claim_read") and claim and p.name_read is False and not p.check:
            # a find the OCR never saw named on the cover: the vision model's word alone
            p.check, p.flip = True, False
            p.why = [*p.why, "name not read on the cover"]
        p.big = (p.check and profit is not None and profit >= 0 and not p.rough
                 and not (guard and p.value is not None and p.value >= guard["min_value"]
                          and (p.trust == "low" or not sure)))
        p.liquidity = liquidity(p.want, p.for_sale, liq["cap"])
        if p.price_want is not None and p.price_for_sale is not None:
            # "sells fast" judges the pressings the price came from
            p.liquidity = liquidity(p.price_want, p.price_for_sale, liq["cap"])
        want = p.want if p.price_want is None else p.price_want
        p.hint = hint(want, p.liquidity, liq) if p.value is not None and not p.rough else ""
        p.score = score(p, liq)
        p.catno = shown_catno(p)  # after the label checks above, which judge what was read
        if not sure:  # a weak match does not sit above sure ones of similar value
            p.score *= ccfg.get("weak_rank", 1.0)
        if guard and p.trust == "low" and p.value is not None and p.value >= guard["min_value"]:
            p.score *= guard["rank"]
    # Sure matches first; among them Quest first (the user asked for these), then value
    # Unsure matches follow; a possible big find leads them so it is not buried
    # A record with a dearer pressing to check comes after the sure ones, the biggest
    # upside first, ahead of the unsure matches
    out.sort(key=lambda p: (p.check, p.check_pressing and not p.check, not p.big,
                            not p.quest,
                            -((p.value_upside or 0) - (p.value or 0)) if p.check_pressing
                            else -p.score))


def price_range(p: Priced) -> str:
    """'$1 to $20 depending on pressing', when the pressings checked differ."""
    if p.value is None or p.value_high is None or money(p.value_high) == money(p.value):
        return ""
    return f"{money(p.value)} to {money(p.value_high)} depending on pressing"


def price_trust(p: Priced, cfg: dict | None) -> str:
    """'low' when the price rests on one or two listings of a pressing hardly anyone owns:
    a single ambitious asking price. 'ok' otherwise, '' when there is nothing to judge."""
    if not cfg or p.value is None or p.price_have is None or p.price_for_sale is None:
        return ""
    if p.price_have < cfg["min_have"] and p.price_for_sale <= cfg["max_listings"]:
        return "low"
    return "ok"


def money(v: float | None) -> str:
    """Whole dollars everywhere ("$6", "$24"): asking prices are rough, and cents only
    add noise. Under a dollar reads "<$1"; no price reads "—"."""
    if v is None:
        return "—"
    if v < 0.5:
        return "<$1"
    return f"${max(1, round(v)):,}"  # round() makes 0.5 "$0"


def line(i: int, p: Priced, details: bool = False) -> str:
    """One short line per record; details only when asked for."""
    value = money(p.value)
    badges = " ".join(b for b, on in (("QUEST", p.quest), ("FLIP", p.flip)) if on)
    m, s = divmod(int(p.t), 60)
    text = f"{i:>3}. {value:>6}  {p.tier:<9} {badges:<10} {p.artist} – {p.title}  {m}:{s:02d}"
    if p.hint:
        text += f"  · {p.hint}"
    if p.big and p.why:
        text += f"  · {p.why[0]}"
    if p.check_pressing:
        text += f"  · {money(p.value)} common · {money(p.value_upside)} {p.upside_if}"
    if details:
        text += (f"\n       want {p.want:,} · have {p.have:,} · for sale {p.for_sale:,}"
                 f" · {p.source or 'no price'}"
                 + (f" ({price_range(p)})" if price_range(p) else "")
                 + (" · low price trust" if p.trust == "low" else "")
                 + f" · match {p.conf:.2f}" + (f" ({'; '.join(p.why)})" if p.why else "")
                 + f" · {p.url}")
        for t in p.tells:
            text += f"\n       {t}"
        if p.pressing:
            text += f"\n       {p.pressing}"
        if p.errors:
            text += "\n       " + "; ".join(p.errors)
    return text


def _squash(s: str) -> str:
    """Letters and digits only, lower case: OCR runs words together ("TheRoses")."""
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", s or "").lower())


def _agree(a: str, b: str, ratio: float) -> bool:
    """Two readings of one name agree: close, or one's words all within the other's
    ("The Gospelaires" in "The Gospelaires Quartet")."""
    if fuzz.ratio(_squash(a), _squash(b)) >= ratio:
        return True
    wa, wb = set(utils.default_process(a).split()), set(utils.default_process(b).split())
    wa, wb = wa - {"the", "and", "of"}, wb - {"the", "and", "of"}
    return bool(wa and wb) and (wa <= wb or wb <= wa)


def _clear_read(e: dict, cfg: dict) -> tuple[str, str, str] | None:
    """(artist, title, squashed OCR text) of an unnamed crop read clearly: the local model
    read it, Claude (if asked) agrees, and the crop's OCR text shows the title and (cfg
    artist_shown) the artist, so a guess never counts."""
    if _key(e):
        return None
    ratio, min_len = cfg.get("min_ratio", 85), cfg.get("min_len", 5)
    d = e.get("vlm_read") if isinstance(e.get("vlm_read"), dict) else {}
    c = e.get("claude_read") if isinstance(e.get("claude_read"), dict) else {}
    artist = str(c.get("artist") or d.get("artist") or "").strip()
    title = str(c.get("title") or d.get("title") or "").strip()
    if not (artist and title) or d.get("is_record") is False:
        return None
    if e.get("vlm_upside_down"):
        # the title read is printed upside down on the crop: the record may stand upside
        # down in the crate (Stuart Hamblen), or the one before it leans forward over it.
        # Only the first, and only when both readings agree and the artist is upright
        up = _squash(e.get("ocr_upright") or "")
        if not (cfg.get("flipped") and c and len(up) >= min_len
                and fuzz.partial_ratio(_squash(artist), up) >= ratio):
            return None
    if not (d.get("artist") or d.get("title")) or c and not _agree(
            str(d.get("title") or ""), title, ratio):
        return None
    if c and not _agree(str(d.get("artist") or ""), artist, ratio):
        # the two spell the act differently: the one the print bears out, if either
        if not cfg.get("printed_artist") or e.get("vlm_upside_down"):
            return None
        text = _squash(e.get("ocr_text") or "")
        artist = next((a for a in (artist, str(d.get("artist") or "").strip())
                       if len(_squash(a)) >= min_len and _squash(a) != _squash(title)
                       and len(text) >= min_len
                       and fuzz.partial_ratio(_squash(a), text) >= 95), "")
        if not artist:
            return None
    # OCR leaves out lines it reads upside down; for a record standing upside down they
    # are its own
    text = _squash((e.get("ocr_all") if e.get("vlm_upside_down") else None)
                   or e.get("ocr_text") or "")

    def shown(name: str) -> bool:
        n = _squash(name)
        return len(n) >= min_len and len(text) >= min_len and fuzz.partial_ratio(n, text) >= ratio

    if not shown(title) or cfg.get("artist_shown", True) and not shown(artist):
        return None
    return artist, title, text


def _title_hits(con, title: str, cfg: dict, artist_ok: Callable[[str], bool]
                ) -> dict[int, tuple[str, str, int | None]]:
    """Catalog albums titled `title`, or a part of it ("Symphony For Soul" in "Symphony
    for Soul: The Total Eclipse"), whose artist passes artist_ok."""
    parts = [title, *(p for p in re.split(r"\s*(?::|/| - )\s*", title) if p != title)]
    hits: dict[int, tuple[str, str, int | None]] = {}
    for part in parts:
        words = re.findall(r"\w+", part)
        if len(_squash(part)) < cfg.get("min_len", 5) or not words:
            continue
        q = 'title:"' + " ".join(words) + '"'
        try:
            rows = con.execute(
                "SELECT m.master_id, m.artist, m.title, m.year FROM masters_fts f "
                "JOIN masters m ON m.master_id = f.rowid WHERE masters_fts MATCH ? "
                "LIMIT 200", (q,)).fetchall()
        except Exception:  # noqa: BLE001 - an odd query, or a catalog without the table
            rows = []
        for mid, ma, mt, my in rows:
            if _squash(mt) == _squash(part) and len(_squash(ma)) >= cfg.get("min_len", 5) \
                    and artist_ok(ma):
                hits[mid] = (ma, mt, my)
    return hits


def _near_read(e: dict, cfg: dict) -> tuple[list[str], str, str] | None:
    """([artists read], title, squashed OCR text) of an unnamed crop whose two readings
    agree on the title (shown in the OCR text) but not quite on the artist ("CELESTINO
    ROMERO" and "Celedonio Romero")."""
    if _key(e):
        return None
    d = e.get("vlm_read") if isinstance(e.get("vlm_read"), dict) else {}
    c = e.get("claude_read") if isinstance(e.get("claude_read"), dict) else {}
    ratio, min_len = cfg.get("min_ratio", 85), cfg.get("min_len", 5)
    if e.get("vlm_upside_down"):
        # the local model read a cover leaning forward, upside down ("Mac Davis" over "Joy
        # Is Like The Rain"); Claude read the one standing, whose title is upright
        ct, ca = str(c.get("title") or "").strip(), str(c.get("artist") or "").strip()
        up = _squash(e.get("ocr_upright") or "")
        n = _squash(ct)
        if not (cfg.get("flipped") and ct and ca and len(n) >= min_len and len(up) >= min_len
                and fuzz.partial_ratio(n, up) >= ratio):
            return None
        return [ca], ct, up
    if not cfg.get("near_names"):
        return None
    dt, ct = str(d.get("title") or "").strip(), str(c.get("title") or "").strip()
    artists = [a for a in (str(c.get("artist") or "").strip(),
                           str(d.get("artist") or "").strip()) if a]
    if d.get("is_record") is False or not (dt and ct and artists) or not _agree(dt, ct, ratio):
        return None
    text = _squash(e.get("ocr_text") or "")
    n = _squash(ct)
    if len(n) < min_len or len(text) < min_len or fuzz.partial_ratio(n, text) < ratio:
        return None
    return artists, ct, text


def by_title(preds: list[dict], con, cfg: dict) -> int:
    """Name unnamed crops by the catalog album titled as read, one such album only (see
    _title_hits). For a clear read (see _clear_read) its artist must show in the OCR text;
    otherwise (cfg near_names) the two readings must agree on the title, and the album's
    artist must be what one of them read, give or take a letter or two ("Celedonio
    Romero" for "CELESTINO ROMERO"; cfg near_ratio). The search read the cover's words,
    not its title alone, and missed it. Returns how many were named."""
    if not cfg.get("enabled", False) or not cfg.get("by_title", False) or con is None:
        return 0
    ratio, near, n = cfg.get("min_ratio", 85), cfg.get("near_ratio", 90), 0
    for e in preds:
        if read := _clear_read(e, cfg):
            text = read[2]
            hits = _title_hits(con, read[1], cfg,
                               lambda a, text=text: fuzz.partial_ratio(_squash(a), text) >= ratio)
            how = "vlm_title"
        elif nr := _near_read(e, cfg):
            artists, title, _ = nr

            def close(a: str, artists: list[str] = artists) -> bool:
                return any(fuzz.token_set_ratio(a, r, processor=utils.default_process) >= near
                           for r in artists if len(_squash(r)) >= cfg.get("min_len", 5))

            hits, how = _title_hits(con, title, cfg, close), "vlm_near"
        else:
            continue
        if len(hits) == 1:
            (mid, (ma, mt, my)), = hits.items()
            e.update(master_id=mid, artist=ma, title=mt, year=my, method=how)
            n += 1
    return n


def _same_title(title: str) -> str:
    """A title for comparing: no case, marks or leading article, "&" as "and"."""
    words = re.findall(r"[^\W_]+", title.lower().replace("&", " and ").replace("'", ""))
    return " ".join(words[1:] if len(words) > 1 and words[0] in ("the", "a", "an") else words)


def whole_album(preds: list[dict], con, cfg: dict) -> int:
    """An LP named as a lone catalog entry that belongs to no album, when one LP album of the
    same artist has that very title, is that album: "Best Of The Pointer Sisters", a Japanese
    pressing 1 person owns, was taken over "The Best Of The Pointer Sisters" and led the Finds
    at $1,043. Not when the entry's own catalog number was read. Returns how many changed."""
    if con is None or cfg.get("kind") == "45" or not (cfg.get("album") or {}).get("lone_entry"):
        return 0
    n = 0
    for e in preds:
        if e.get("master_id") or not e.get("release_id"):
            continue
        row = con.execute("SELECT artist, title, catno, master_id FROM releases WHERE release_id = ?",
                          (int(e["release_id"]),)).fetchone()
        if not row or row[3]:
            continue
        no = _squash(str(row[2] or ""))
        if len(no) >= 4 and no in _squash(e.get("ocr_text") or ""):
            continue
        want = _same_title(str(row[1] or ""))
        words = re.findall(r"\w+", str(row[1] or ""))
        if len(words) > 1 and words[0].lower() in ("the", "a", "an"):
            words = words[1:]
        try:
            hits = [m for m in con.execute(
                "SELECT m.master_id, m.title, m.year, m.fmts FROM masters_fts f JOIN masters m "
                "ON m.master_id = f.rowid WHERE masters_fts MATCH ? AND m.artist = ?",
                ('title:"' + " ".join(words) + '"', row[0]))
                if want and _same_title(str(m[1] or "")) == want and "LP" in str(m[3] or "").split(",")]
        except Exception:  # noqa: BLE001 - a catalog without the formats
            return n
        if len(hits) == 1:
            e.update(master_id=hits[0][0], title=hits[0][1], year=hits[0][2], lone_entry=e["release_id"])
            e.pop("release_id")
            n += 1
    return n


def _unnamed_row(e: dict) -> Priced:
    """The row of a record nobody could name: its still, and what it was read as, if anything."""
    t = float(e["t"])
    p = Priced(t, "", "", "read", f"t{round(t * 10)}")
    p.crop, p.check, p.conf, p.text = e.get("crop") or "", True, 0.0, e.get("ocr_text") or ""
    p.why, p.source = ["seen, not named"], ""
    for k in ("claude_read", "vlm_read"):
        d = e.get(k) if isinstance(e.get(k), dict) else {}
        said = " – ".join(s for s in (str(d.get("artist") or "").strip(),
                                      " ".join(str(d.get("title") or "").split())) if s)
        if said:
            p.why.append(f"may say: {said[:120]}")
            break
    return p


def read_rows(preds: list[dict], named: list[Priced], cfg: dict) -> list[Priced]:
    """Records the model read clearly (see _clear_read) but the catalog could not name
    ("Cotton Patch Gospel", a church choir's own pressing): one unsure row each, unpriced,
    so it is still in the list. A read naming a record already listed close by is that
    record."""
    if not cfg.get("enabled", False):
        return []
    ratio, fold = cfg.get("min_ratio", 85), cfg.get("fold_seconds", 2.0)
    out: list[Priced] = []
    for e in sorted(preds, key=lambda e: float(e["t"])):
        if e.get("method") == "added" and not _key(e):  # the owner's, with no Discogs entry
            t = float(e["t"])
            p = Priced(t, e.get("artist") or "", e.get("title") or "", "read", f"t{round(t * 10)}")
            p.crop, p.check, p.conf = e.get("crop") or "", True, 1.0
            p.why, p.source = [e.get("why") or "not found on Discogs"], ""
            out.append(p)
            continue
        read = _clear_read(e, cfg)
        if not read:
            if e.get("unnamed") == "show" and not _key(e):  # seen, not named (identify/unnamed.py)
                out.append(_unnamed_row(e))
            continue
        artist, title, _ = read
        t, name = float(e["t"]), f"{artist} {title}"

        def same(p: Priced, t: float = t, name: str = name) -> bool:
            return abs(p.t - t) <= fold and fuzz.token_set_ratio(
                f"{p.artist} {p.title}", name, processor=utils.default_process) >= ratio

        if any(same(p) for p in named):
            continue
        prev = next((p for p in reversed(out) if same(p)), None)
        if prev:
            prev.sightings += 1
            continue
        p = Priced(t, artist, title, "read", f"t{round(t * 10)}")
        p.crop, p.check, p.conf = e.get("crop") or "", True, 0.0
        p.why, p.source, p.text = ["not found on Discogs"], "", e.get("ocr_text") or ""
        out.append(p)
    return out
