"""Merge crops that turn out to show the same record.

The segmenter splits one record into several crops when the hand or a wobble disturbs the
picture. Once crops are named, neighbours with the same name are one sighting: keep the
first and fold the others into it.
"""

from __future__ import annotations

from collections import Counter

from rapidfuzz import fuzz

from crategoblin.identify import catalog


def identity(entry: dict) -> str | None:
    """What a named entry names: its master or release ID, else its normalized text."""
    if entry.get("master_id"):
        return f"m{entry['master_id']}"
    if entry.get("release_id"):
        return f"r{entry['release_id']}"
    if entry.get("artist") or entry.get("title"):
        return "t" + catalog.normalize(f"{entry.get('artist') or ''} {entry.get('title') or ''}")
    return None


def label_number(entry: dict, min_chars: int = 4) -> str | None:
    """The catalog number read off a single's label, letters and digits only (45s mode)."""
    n = catalog._plain_catno(str((entry.get("vlm_read") or {}).get("catalog_number") or ""))
    return f"c{n}" if len(n) >= min_chars else None


def sure_glimpse(entry: dict, min_score: float, min_artist: float) -> bool:
    """Whether a glimpse's name is certain enough to add a record nobody else saw.
    Read by OCR: a high catalog score. Read by the local model: the artist it read is the
    artist named. A title alone is not enough ("Living Stereo" is a banner on every RCA
    sleeve; "The King Is Coming" by Bill Michael is not the compilation of that name)."""
    if identity(entry) is None:
        return False
    if entry.get("method") == "ocr":
        return float(entry.get("score") or 0) >= min_score
    if entry.get("method") != "vlm":
        return False
    read = catalog.normalize(str((entry.get("vlm_read") or {}).get("artist") or ""))
    return bool(read) and fuzz.token_set_ratio(
        read, catalog.normalize(str(entry.get("artist") or ""))) >= min_artist


def add_glimpses(entries: list[dict], glimpses: list[dict], max_gap: float = 3.0,
                 min_score: float = 85.0, min_artist: float = 85.0,
                 variants: bool = False) -> list[dict]:
    """The records of a crate plus those only ever seen for a moment ([video]
    glimpse_seconds). `entries` are the settled sightings, already merged. A glimpse counts
    when its name is certain and no settled view (or earlier glimpse) within `max_gap`
    seconds names the same record. The record before it often falls back over it and is seen
    again: that one is then timed by its views before the glimpse, so the crate's order holds.
    """
    out = list(entries)
    for g in sorted(glimpses, key=lambda e: float(e["t"])):
        key = identity(g)
        if key is None:
            continue
        same = next((o for o in out if (identity(o) == key or (
            variants and identity(o) and same_record_filed_twice(o, g))) and any(
            abs(float(t) - float(g["t"])) <= max_gap for t in
            (o["t"], o.get("t_first", o["t"]), *o.get("merged_t", [])))), None)
        if same is not None:  # listed already; the glimpse may still be its best picture
            if g.get("crop"):
                same.setdefault("glimpse_crops", []).append(g["crop"])
            continue
        if not sure_glimpse(g, min_score, min_artist):
            continue
        for o in out:
            first = float(o.get("t_first", o["t"]))
            if first < float(g["t"]) < float(o["t"]):
                before = [t for t in sorted([first, *map(float, o.get("merged_t", []))])
                          if t < float(g["t"])]
                o["t"] = before[-1]
        out.append(g)
    return sorted(out, key=lambda e: float(e["t"]))


# a word that makes another album of the same title ("More Songs Of The Fabulous Fifties")
SEQUEL = {"more", "another", "again", "second", "third", "encore", "return", "returns", "new",
          "live", "concert", "christmas", "best", "greatest", "hits", "favorites", "volume"}
NAMES = ("artist", "title", "year", "method", "master_id", "release_id", "score")


def _words(text: str | None) -> set[str]:
    from crategoblin.identify import vlm

    return {w for w in vlm._fold(text or "").split() if w not in vlm._FILLER}


def same_record_filed_twice(a: dict, b: dict) -> bool:
    """Two neighbours by one act, one's title inside the other's: one cover that two catalog
    entries fit ("Jalousie" / "Jalousie: Pure Gold Latin"). Not when the title is only the
    act's name ("The Kingston Trio" / "... At Large"), and not when what differs is a number
    or an edition ("Greatest Hits" / "Greatest Hits Vol. 2")."""
    from crategoblin.identify import vlm

    ta, tb, act = _words(a.get("title")), _words(b.get("title")), _words(a.get("artist"))
    if not (ta and tb and (ta <= tb or tb <= ta)) or min(ta, tb, key=len) <= act:
        return False
    more = set(vlm._fold(a.get("title") or "").split()) ^ set(
        vlm._fold(b.get("title") or "").split())
    if more & SEQUEL or vlm._EDITION.search(" ".join(more)) or any(
            ch.isdigit() for w in more for ch in w):
        return False
    return fuzz.token_set_ratio(vlm._fold(a.get("artist") or ""),
                                vlm._fold(b.get("artist") or "")) >= 85


def carries_number(con, entry: dict, reads: tuple[dict, ...]) -> bool:
    """A pressing of the named record has the catalog number that was read, letter for letter."""
    want = {catalog._plain_catno(str((r.get("vlm_read") or {}).get(k) or ""))
            for r in reads for k in ("catalog_number", "catalog_number_label")}
    want |= {catalog._plain_catno(w) for r in reads for w in str(r.get("ocr_text") or "").split("|")}
    want = {w for w in want if len(w) >= 4 and any(ch.isdigit() for ch in w)}
    if con is None or not want:
        return False
    col, i = ("release_id", entry.get("release_id")) if entry.get("release_id") else (
        "master_id", entry.get("master_id"))
    if not i:
        return False
    return any(catalog._plain_catno(c or "") in want for (c,) in con.execute(
        f"SELECT catno FROM releases WHERE {col} = ?", (int(i),)))


def better_named(a: dict, b: dict, con=None) -> dict:
    """Of two such neighbours, the one with a pressing that carries the number read (XW077 on
    "Young World"), else the one whose title and act the two covers' texts bear out: the more of
    their words read, less half of those that were not. A tie keeps the first."""
    na, nb = carries_number(con, a, (a, b)), carries_number(con, b, (a, b))
    if na != nb:
        return a if na else b
    read = _words(" ".join(str(v or "") for e in (a, b) for v in (
        e.get("ocr_text"), *(e.get("vlm_read") or {}).values())))

    def fit(e: dict) -> float:
        said = _words(e.get("title")) | _words(e.get("artist"))
        seen = sum(any(fuzz.ratio(t, w) >= 80 for w in read) for t in said)
        return seen - 0.5 * (len(said) - seen)

    return b if fit(b) > fit(a) else a


def reads_as(entry: dict, named: dict) -> bool:
    """One reading of an unnamed view gives both the act and a whole title (one side of a
    single will do) of the named record. The act or the title alone is not enough: two discs of
    one set, or two records by one act, often stand side by side."""
    from crategoblin.identify import vlm

    sides = [w for s in [str(named.get("title") or ""), *str(named.get("title") or "").split(" / ")]
             if len(w := _words(s)) >= 2]
    act = vlm._fold(named.get("artist") or "")
    for r in (entry.get("vlm_read"), entry.get("claude_read"), *(entry.get("vlm_alts") or [])):
        who, title = vlm._fold(str((r or {}).get("artist") or "")), _words((r or {}).get("title"))
        if (len(who.split()) >= 2 and title and fuzz.token_set_ratio(who, act) >= 90
                and any(fuzz.token_sort_ratio(" ".join(sorted(title)), " ".join(sorted(s))) >= 85
                        for s in sides)):
            return True
    return False


def absorb_read(entries: list[dict], max_gap: float = 3.0) -> list[dict]:
    """Fold an unnamed view into the named record right before or after it that it reads as."""
    order = sorted(entries, key=lambda e: e["t"])
    out: list[dict] = []
    for i, e in enumerate(order):
        if identity(e) is None and not e.get("glimpse"):
            near = [o for o in (out[-1] if out else None, order[i + 1] if i + 1 < len(order)
                                else None) if o is not None and identity(o) is not None]
            home = next((o for o in near if reads_as(e, o) and min(
                abs(float(t) - float(e["t"])) for t in
                (o["t"], o.get("t_first", o["t"]), *o.get("merged_t", []))) <= max_gap), None)
            if home is not None:
                home.setdefault("absorbed_t", []).append(e["t"])
                continue
        out.append(e)
    return out


def _printed(entry: dict) -> set[str]:
    return {w for w in vlm_fold(entry.get("ocr_text")).split() if len(w) >= 4}


def vlm_fold(text) -> str:
    from crategoblin.identify import vlm

    return vlm._fold(str(text or "").replace("|", " "))


def same_print(a: dict, b: dict, often: Counter, min_words: int, min_share: float) -> bool:
    """The two views show the same print: enough of the words read on one were read on the other,
    and enough of those are on no more than three views of the video (not "STEREO")."""
    wa, wb = _printed(a), _printed(b)
    both = wa & wb
    return (sum(often[w] <= 3 for w in both) >= min_words
            and len(both) >= min_share * min(len(wa), len(wb)))


def same_reading(a: dict, b: dict) -> bool:
    """One reading of each view gives the same act and the same title."""
    def reads(e: dict) -> list[tuple[str, str]]:
        got = [(vlm_fold(r.get("artist")), vlm_fold(r.get("title")))
               for r in (e.get("vlm_read") or {}, e.get("claude_read") or {})]
        return [(who, title) for who, title in got if who and title]

    return any(fuzz.token_set_ratio(x[0], y[0]) >= 85 and fuzz.ratio(x[1], y[1]) >= 90
               for x in reads(a) for y in reads(b))


def absorb_print(entries: list[dict], max_gap: float, min_words: int, min_share: float,
                 alone: bool) -> list[dict]:
    """Fold a view into its neighbour when both show the same print and at most one is named: a 45
    before and after the hand comes in to turn it. `alone` is for 45s filmed from above. In a crate
    the sleeves around the record are in both views too, so there the same act and title must also
    have been read. The named view stays, else the one with more print."""
    often = Counter(w for e in entries for w in _printed(e))
    out: list[dict] = []
    last = None  # the view right before, folded or not
    for e in sorted(entries, key=lambda e: e["t"]):
        home = out[-1] if out else None
        if (home is not None and not e.get("glimpse") and not home.get("glimpse")
                and (identity(home) is None or identity(e) is None)
                and float(e["t"]) - float(last["t"]) <= max_gap
                and same_print(last, e, often, min_words, min_share)
                and (alone or same_reading(last, e))):
            keep, gone = home, e
            if identity(e) is not None or (
                    identity(home) is None and len(_printed(e)) > len(_printed(home))):
                keep, gone = e, home
            keep.setdefault("absorbed_t", []).extend([gone["t"], *gone.get("absorbed_t", [])])
            out[-1] = keep
        else:
            out.append(e)
        last = e
    return out


def merge_adjacent(entries: list[dict], max_gap: float = 3.0, absorb_unnamed: bool = True,
                   by_catno: bool = False, variants: bool = False, con=None) -> list[dict]:
    """Drop entries that repeat the record named just before them.

    Two named entries in a row (time order) with the same identity, the second at most
    `max_gap` seconds after the crop before it, are one sighting. With `absorb_unnamed`, unnamed entries between two
    such entries go too: a crop between two views of the same cover is that cover.
    The kept entry lists the dropped times in "merged_t" and is re-timed to the middle
    crop of the group (the upper middle for an even count), its first time in "t_first".
    """
    if by_catno:
        # 45s: neighbours with the same catalog number read off the label are one single,
        # however they were named (or left unnamed); the named view is kept
        entries = _fold_label_numbers(sorted(entries, key=lambda e: e["t"]), max_gap)
    order = sorted(entries, key=lambda e: e["t"])
    out: list[dict] = []
    pending: list[dict] = []  # unnamed entries since the last named one
    for e in order:
        key = identity(e)
        if key is None:
            pending.append(e)
            continue
        last = next((o for o in reversed(out) if identity(o) is not None), None)
        prev = [last["t"], *last.get("merged_t", []), *(p["t"] for p in pending)] if last else []
        close = bool(prev) and e["t"] - max(prev) <= max_gap
        if last is not None and identity(last) == key and close and (
                absorb_unnamed or not pending):
            last.setdefault("merged_t", []).extend([p["t"] for p in pending] + [e["t"]])
            pending = []
            continue
        if variants and last is not None and close and not pending \
                and same_record_filed_twice(last, e):
            if better_named(last, e, con) is e:
                for k in NAMES:
                    last.pop(k, None)
                    if k in e:
                        last[k] = e[k]
            last.setdefault("merged_t", []).append(e["t"])
            continue
        out.extend(pending)
        pending = []
        out.append(e)
    out.extend(pending)
    for o in out:  # a merged sighting is timed at its middle crop, not its first
        if o.get("merged_t"):
            times = sorted([o["t"], *o["merged_t"]])
            o["t_first"] = o["t"]
            o["t"] = times[(len(times) - 1) // 2 + (len(times) % 2 == 0)]
    return out


def _fold_label_numbers(order: list[dict], max_gap: float) -> list[dict]:
    out: list[dict] = []
    for e in order:
        key = label_number(e)
        last = out[-1] if out else None
        if (key and last is not None and label_number(last) == key
                and e["t"] - max([last["t"], *last.get("merged_t", [])]) <= max_gap):
            if identity(last) is None and identity(e) is not None:  # keep the named view
                e.setdefault("merged_t", []).extend([last["t"], *last.pop("merged_t", [])])
                out[-1] = e
            else:
                last.setdefault("merged_t", []).append(e["t"])
            continue
        out.append(e)
    return out
