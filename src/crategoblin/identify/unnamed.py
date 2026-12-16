"""Records the camera saw and nobody could name.

They belong in the crate's list, with their own still: a record left out is the dearer mistake.
But an unnamed view is often only the next or last moment of a record already listed, or the
empty crate at the end. The local model looks at the pictures and settles that. In doubt the view
is shown:

- "empty" needs all three questions about the picture to say so;
- "repeat" needs the model to see the same record in both pictures, and nothing that was read to
  speak against it (an act both readers agree on, other words printed, a bare disc or blank sleeve
  beside a printed cover). When the two pictures also line up patch by patch
  (`ruled.agreement`) nothing speaks against it any more.

`join_named` does the same for neighbours that got two titles by one act: one record, so the name
that is not printed on it is taken back and the view becomes a repeat.

Each unnamed entry gets e["unnamed"]: "show", "empty" or "repeat" (with "repeat_t", the view it
repeats). Nothing is taken out of the predictions and no named entry is touched. price.rank lists
the ones marked "show"; without a mark (runs from before this) nothing changes.
"""
from __future__ import annotations

import itertools
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageOps
from rapidfuzz import fuzz

from crategoblin.identify import vlm

EMPTY = (
    "Look at the front of the crate, stack or table in this photo. Is there a vinyl record there "
    "to look at: a cover, a plain or printed sleeve, or a bare disc, facing the camera? Answer "
    '"empty" only if you see just the crate or table itself, or only the top edges of records. '
    'JSON only: {"front": "record"} or {"front": "empty"}.')
WHAT = (
    'Describe what is at the front of this photo in one word. Choose: "cover" (a record sleeve '
    'with a picture or print), "plain" (a blank sleeve or cardboard), "disc" (a bare record), '
    '"edges" (only the top edges of records, or an empty crate, shelf, table or bin). '
    'JSON only: {"front": "..."}.')
BLANK = (
    "Is a blank sleeve, an inner sleeve or a piece of cardboard without any print standing upright "
    "at the front of the records in this photo, with its flat side to the camera? A bare table, a "
    "shelf, the inside of a crate or the edges of records do not count. "
    'JSON only: {"blank": true} or {"blank": false}.')
SAME = (
    "Two photos taken moments apart while someone flips through records, left and right. Compare "
    "only the record at the front of each photo. Is it the same record in both (perhaps moved, "
    "tilted, partly covered by a hand, blurred, or with its disc pulled out), or a different one? "
    "Records standing behind it do not count. "
    'JSON only: {"same": true} or {"same": false}.')


def is_named(e: dict) -> bool:
    return bool(e.get("master_id") or e.get("release_id") or e.get("method"))


def _words(e: dict) -> set[str]:
    return {w for w in vlm._fold(str(e.get("ocr_text") or "").replace("|", " ")).split()
            if len(w) > 2}


def print_shared(a: dict, b: dict, min_words: int = 3) -> float | None:
    """The share of the words read on the view with less print that were read on the other too;
    None when one of them shows too little print to tell."""
    x, y = sorted((_words(a), _words(b)), key=len)
    if len(x) < min_words:
        return None
    return sum(any(fuzz.ratio(w, v) >= 80 for v in y) for w in x) / len(x)


def other_act(e: dict, named: dict) -> bool:
    """Both readers got one act off the view, and it is not on the named record."""
    a, b = (vlm._fold(str((e.get(k) or {}).get("artist") or ""))
            for k in ("vlm_read", "claude_read"))
    if min(len(a), len(b)) < 5 or fuzz.token_set_ratio(a, b) < 85:
        return False
    name = vlm._fold(f"{named.get('artist') or ''} {named.get('title') or ''}")
    return max(fuzz.partial_ratio(a, name), fuzz.partial_ratio(b, name)) < 80


def _beside(a: Path, b: Path, out: Path) -> Path:
    ims = []
    for p in (a, b):
        with Image.open(p) as im:
            ims.append(ImageOps.contain(im.convert("RGB"), (900, 1100)))
    both = Image.new("RGB", (ims[0].width + 20 + ims[1].width, max(i.height for i in ims)), "white")
    both.paste(ims[0], (0, 0))
    both.paste(ims[1], (ims[0].width + 20, 0))
    both.save(out, quality=92)
    return out


def _ask(client: vlm.Client, picture: Path, prompt: str, key: str):
    """The model's answer, or None when it gave none: then the view is shown."""
    try:
        return vlm.parse_json(client.ask(picture, prompt)).get(key)
    except Exception:  # noqa: BLE001 - the model is away or answered no JSON
        return None


def between(a: dict, b: dict) -> float:
    """Seconds from the end of one view to the start of the next."""
    return max(0.0, float(b.get("t_start", b["t"])) - float(a.get("t_end", a["t"])))


def _lines_up(run: Path, a: dict, b: dict, least: float | None) -> bool:
    from crategoblin.identify import ruled

    if not least:
        return False
    x, y = run / str(a["crop"]), run / str(b["crop"])
    return max(ruled.agreement(x, y) or 0.0, ruled.agreement(y, x) or 0.0) >= least


def _compare(run: Path, pairs: list[tuple[dict, dict]], client: vlm.Client, workers: int
             ) -> list[tuple[dict, dict]]:
    """The pairs the model takes for one record."""
    tmp = run / "pairs"
    tmp.mkdir(exist_ok=True)

    def one(ab: tuple[dict, dict]) -> bool:
        name = "-".join(re.sub(r"\W+", "_", str(x["crop"])) for x in ab) + ".jpg"
        both = _beside(run / ab[0]["crop"], run / ab[1]["crop"], tmp / name)
        return _ask(client, both, SAME, "same") is True

    try:
        with ThreadPoolExecutor(workers) as ex:
            return [ab for ab, yes in zip(pairs, ex.map(one, pairs), strict=True) if yes]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _title_on(e: dict, *views: dict) -> float | None:
    """The share of the words of e's title printed on the views. None for a title that is only
    the act's name: it is on all the act's records."""
    act = set(vlm._fold(str(e.get("artist") or "")).split())
    title = [w for w in vlm._fold(re.sub(r"\(.*?\)", " ", str(e.get("title") or ""))).split()
             if len(w) > 2 and w not in act]
    seen = set().union(*(_words(v) for v in views))
    return sum(any(fuzz.ratio(w, v) >= 80 for v in seen) for w in title) / len(title) if title else None


def join_named(run: Path, entries: list[dict], cfg: dict,
               transport: vlm.Transport | None = None) -> int:
    """Neighbours that are one record under two titles: the title printed on it stays. Only when
    the model says so, the pictures line up and both names are by one act: two acts in one picture
    are two records, one standing behind the other (December and Tarkus, Basement Books crate 8)."""
    if not cfg.get("join_named") or not cfg.get("same_picture"):
        return 0
    order = sorted((e for e in entries if e.get("crop") and (run / str(e["crop"])).exists()),
                   key=lambda e: float(e["t"]))
    pairs = [(a, b) for a, b in itertools.pairwise(order)
             if is_named(a) and is_named(b) and between(a, b) <= cfg.get("max_gap_seconds", 3.0)
             and vlm._fold(str(a.get("title"))) != vlm._fold(str(b.get("title")))
             and fuzz.token_set_ratio(vlm._fold(str(a.get("artist") or "")),
                                      vlm._fold(str(b.get("artist") or ""))) >= 90]
    if not pairs:
        return 0
    client = vlm.Client({**cfg, "fill_hole": False}, run / "vlm_cache", transport)
    try:
        same = _compare(run, pairs, client, cfg.get("workers", 8))
    finally:
        client.save()
    n = 0
    for a, b in same:
        if not (is_named(a) and is_named(b) and _lines_up(run, a, b, cfg["same_picture"])):
            continue
        on = {id(e): _title_on(e, a, b) for e in (a, b)}
        if None in on.values():
            continue
        good, bad = sorted((a, b), key=lambda e: -on[id(e)])
        if on[id(good)] >= 0.5 and on[id(bad)] <= on[id(good)] - 0.4:
            bad["misnamed"] = {k: bad.get(k) for k in ("artist", "title", "master_id", "release_id")}
            for k in ("artist", "title", "year", "master_id", "release_id", "method"):
                bad.pop(k, None)
            bad["unnamed"], bad["repeat_t"] = "repeat", good["t"]
            n += 1
    return n


def mark(run: Path, entries: list[dict], cfg: dict, transport: vlm.Transport | None = None
         ) -> dict[str, int]:
    """Set e["unnamed"] on every entry without a name; how many of each."""
    order = sorted(entries, key=lambda e: float(e["t"]))
    has = {id(e): bool(e.get("crop")) and (run / str(e["crop"])).exists() for e in order}
    todo = [e for e in order if not is_named(e) and has[id(e)] and not e.get("glimpse")
            and not e.get("misnamed")]
    if not todo:
        return {}
    # whole pictures: no hole filled in, no other size than the one this was measured at
    client = vlm.Client({**cfg, "fill_hole": False}, run / "vlm_cache", transport)
    gap, reach = cfg.get("max_gap_seconds", 3.0), cfg.get("reach", 2)
    pairs: dict[tuple[int, int], tuple[dict, dict]] = {}
    for e in todo:
        i = next(k for k, o in enumerate(order) if o is e)
        for j in range(max(0, i - reach), min(len(order), i + reach + 1)):
            o = order[j]
            a, b = order[min(i, j)], order[max(i, j)]
            # a record held up for long has its best picture seconds from the view before, so
            # neighbours count by the time between them; then only the picture itself joins them
            if j != i and has[id(o)] and (abs(float(o["t"]) - float(e["t"])) <= gap
                                          or cfg.get("same_picture") and between(a, b) <= gap):
                pairs[min(i, j), max(i, j)] = (a, b)

    def look(e: dict) -> tuple[bool, str]:
        p = run / e["crop"]
        what = str(_ask(client, p, WHAT, "front") or "")
        return (not is_named(e) and _ask(client, p, EMPTY, "front") == "empty"
                and _ask(client, p, BLANK, "blank") is False, what)

    try:
        same = _compare(run, list(pairs.values()), client, cfg.get("workers", 8))
        sure = {(id(a), id(b)) for a, b in same
                if _lines_up(run, a, b, cfg.get("same_picture"))}
        same = [(a, b) for a, b in same if (id(a), id(b)) in sure
                or abs(float(a["t"]) - float(b["t"])) <= gap]
        with ThreadPoolExecutor(cfg.get("workers", 8)) as ex:
            seen = {id(e): e for e in (*todo, *(x for ab in same for x in ab))}
            looks = dict(zip(seen, ex.map(look, seen.values()), strict=True))
    finally:
        client.save()
    settle(order, todo, looks, same, cfg, sure)
    out: dict[str, int] = {}
    for e in todo:
        out[e["unnamed"]] = out.get(e["unnamed"], 0) + 1
    return out


def settle(order: list[dict], todo: list[dict], looks: dict[int, tuple[bool, str]],
           same: list[tuple[dict, dict]], cfg: dict,
           sure: set[tuple[int, int]] = frozenset()) -> None:
    """Turn the answers into marks (see the module's rules)."""
    least = cfg.get("other_print", 0.2)
    last = order[-1]
    for e in todo:
        e.pop("repeat_t", None)
        empty, what = looks[id(e)]
        # the bare table a stack ends on looks like a blank sleeve to the second question
        gone = what == "edges" or what == "plain" and e is last
        e["unnamed"] = "empty" if empty and gone else "show"

    def against(e: dict, o: dict) -> bool:
        if (id(e), id(o)) in sure or (id(o), id(e)) in sure:
            return False
        kinds = {looks[id(e)][1], looks[id(o)][1]}
        if kinds == {"cover", "disc"}:
            return True  # what print they share may be on the sleeves around them
        shared = print_shared(e, o)
        return len(kinds) > 1 if shared is None else shared < least

    for a, b in same:
        for e, o in ((a, b), (b, a)):
            if e.get("unnamed") and not is_named(e) and is_named(o) and e["unnamed"] == "show" \
                    and not against(e, o) and (
                        (id(a), id(b)) in sure or not other_act(e, o)):
                e["unnamed"], e["repeat_t"] = "repeat", o["t"]
    # views of one unnamed record: the one with the most print stands for them
    for a, b in same:
        if not (is_named(a) or is_named(b)) and not against(a, b) \
                and a.get("unnamed") == b.get("unnamed") == "show":
            keep, drop = sorted((a, b), key=lambda e: (-len(_words(e)), float(e["t"])))
            drop["unnamed"], drop["repeat_t"] = "repeat", keep["t"]
