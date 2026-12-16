"""Claude API fallback for crops the local pipeline leaves unnamed.

Claude reads the upright cover and picks one of the gated catalog candidates, or none.
Haiku goes first; Sonnet is asked only when Haiku says it is unsure. The same title and
artist gates as the local model apply to the answer, and every call is metered from
`response.usage` against the per-video cap in config.toml ([budget] max_usd_per_video)
and a running total kept in data/ ([claude] max_usd_total).
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import sqlite3
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from rapidfuzz import fuzz

from crategoblin.identify import catalog, ocr, vlm

# send(model, request kwargs) -> {"text", "stop_reason", "input_tokens", "output_tokens"}
Sender = Callable[[str, dict], dict]

PROMPT = """You are looking at a photo of records in a thrift-store crate. Identify the \
large cover standing upright in the crate, facing the camera. Ignore covers flipped \
forward toward the camera, covers behind it, text printed upside down, record backs, \
signs and dividers.

Read its artist and title as printed on the cover. Then say which of these catalog \
entries is that record, by number, or 0 if none of them is:
{choices}

Set confident to false if you cannot tell which record it is or cannot read the cover \
well. Answer with JSON only."""

# 45s mode ([singles.vlm] prompt = "label", which the Claude step reads too): a stack of 7-inch singles
SINGLES_PROMPT = """You are looking at a photo of a stack of 7-inch singles (45s) in a \
thrift store. Identify the single at the front: read its round centre label (often seen \
through the hole of a paper sleeve) or its picture sleeve. Ignore records behind it and \
ones already flipped forward.

Read its artist and the A-side title as printed. Then say which of these catalog entries \
is that record, by number, or 0 if none of them is (entries name both sides as \
"A-side / B-side"):
{choices}

Set confident to false if you cannot tell which record it is or cannot read the label \
well. Answer with JSON only."""

NUMBER_PROMPT = """You are looking at a photo of a stack of 7-inch singles (45s) in a thrift \
store. The label of the one at the front carries the catalog number {number}. Each of these \
catalog entries by that act was issued with this number, so it is one of them:
{choices}

Say which, by number. Go by everything printed on the label: songs, a sponsor, a slogan. The \
title itself may not be on the label. Give the artist and title as printed. Answer 0 and set \
confident to false if nothing on the label tells them apart. Answer with JSON only."""

SCHEMA = {
    "type": "object",
    "properties": {
        "is_record": {"type": "boolean"},
        "artist": {"type": "string"},
        "title": {"type": "string"},
        "choice": {"type": "integer"},
        "confident": {"type": "boolean"},
    },
    "required": ["is_record", "artist", "title", "choice", "confident"],
    "additionalProperties": False,
}


def load_env(path: Path) -> None:
    """Put NAME=value lines from a .env file into os.environ (existing values win).
    Values are never printed or logged."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip().removeprefix("export ").strip()
        os.environ.setdefault(name, value.strip().strip("'\""))


def sdk_sender(cfg: dict) -> Sender:
    """A sender backed by the official anthropic SDK (key from ANTHROPIC_API_KEY)."""
    import anthropic

    client = anthropic.Anthropic(timeout=cfg.get("timeout", 120))

    def send(model: str, kwargs: dict) -> dict:
        params = {k: v for k, v in kwargs.items() if k != "_escalation"}
        if kwargs.get("_escalation") and cfg.get("server_fallbacks"):
            # a refused request is re-run server-side on the default fallback model
            r = client.beta.messages.create(model=model, betas=["server-side-fallback-2026-07-01"],
                                            fallbacks="default", **params)
        else:
            r = client.messages.create(model=model, **params)
        text = "".join(b.text for b in r.content if b.type == "text")
        return {"text": text if r.stop_reason in ("end_turn", "stop_sequence") else "",
                "stop_reason": r.stop_reason, "model": r.model,
                "input_tokens": r.usage.input_tokens or 0,
                "output_tokens": r.usage.output_tokens or 0}

    return send


def image_b64(path: Path, long_side: int) -> str:
    from PIL import Image

    img = Image.open(path).convert("RGB")
    img.thumbnail((long_side, long_side))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return base64.standard_b64encode(buf.getvalue()).decode()


class Meter:
    """Dollars spent, from token usage and the per-MTok prices in config.toml.

    Safe for calls made side by side: each call first reserves its worst case, so the
    caps hold however many calls are in flight; the reservation is swapped for the real
    cost when the answer comes back."""

    def __init__(self, cfg: dict, cap_usd: float, ledger: Path | None = None):
        self.prices = cfg["prices"]
        self.cap = cap_usd
        self.ledger = ledger
        self.total_cap = cfg.get("max_usd_total", float("inf"))
        self.spent = 0.0          # this video, new calls only
        self.reserved = 0.0       # worst cases of calls in flight
        self.calls = 0
        self.by_model: dict[str, float] = {}
        self._lock = threading.RLock()

    def cost(self, model: str, input_tokens: int, output_tokens: int) -> float:
        p = self.prices[model]
        return (input_tokens * p["input"] + output_tokens * p["output"]) / 1e6

    def worst_case(self, model: str, max_tokens: int, input_tokens: int) -> float:
        return self.cost(model, input_tokens, max_tokens)

    def _ledger_total(self) -> float:
        if self.ledger and self.ledger.exists():
            return json.loads(self.ledger.read_text()).get("usd", 0.0)
        return 0.0

    def allows(self, usd: float) -> bool:
        with self._lock:
            return (self.spent + self.reserved + usd <= self.cap
                    and self._ledger_total() + self.reserved + usd <= self.total_cap)

    def reserve(self, usd: float) -> bool:
        with self._lock:
            if not self.allows(usd):
                return False
            self.reserved += usd
            return True

    def release(self, usd: float) -> None:
        with self._lock:
            self.reserved -= usd

    def add(self, model: str, usd: float) -> None:
        with self._lock:
            self.spent += usd
            self.calls += 1
            self.by_model[model] = self.by_model.get(model, 0.0) + usd
            if self.ledger:
                d = (json.loads(self.ledger.read_text()) if self.ledger.exists()
                     else {"usd": 0.0, "calls": 0})
                d["usd"] = round(d["usd"] + usd, 6)
                d["calls"] += 1
                self.ledger.parent.mkdir(parents=True, exist_ok=True)
                self.ledger.write_text(json.dumps(d))


class Asker:
    """Claude calls with an on-disk cache and the meter.

    The models take no sampling settings, so the same question can get a different
    answer twice. Answers are cached by the image's bytes, the model and the prompt, in
    one file shared by every run ([claude] answer_cache), so the same video gives the
    same names however often it is run. Older per-run caches (RUN_DIR/claude_cache.json,
    keyed by crop file name) are still read.
    """

    def __init__(self, cfg: dict, run_dir: Path, meter: Meter, send: Sender):
        self.cfg, self.meter, self.send = cfg, meter, send
        shared = cfg.get("answer_cache")
        self.cache_path = Path(shared) if shared else run_dir / "claude_cache.json"
        self.cache: dict[str, dict] = (json.loads(self.cache_path.read_text())
                                       if self.cache_path.exists() else {})
        old = run_dir / "claude_cache.json"
        self.old = (json.loads(old.read_text())
                    if shared and old.exists() and old != self.cache_path else {})
        self.stopped = False  # the budget ran out

    @staticmethod
    def key(crop: Path, model: str, prompt: str) -> str:
        image = hashlib.sha1(crop.read_bytes()).hexdigest()[:16]
        return f"{image}:{model}:{hashlib.sha1(prompt.encode()).hexdigest()[:12]}"

    def ask(self, crop: Path, model: str, prompt: str, escalation: bool = False
            ) -> dict | None:
        key = self.key(crop, model, prompt)
        if key in self.cache:
            return self.cache[key]
        old_key = f"{crop.name}:{model}:{hashlib.sha1(prompt.encode()).hexdigest()[:12]}"
        if old_key in self.old:
            self.cache[key] = self.old[old_key]
            return self.cache[key]
        worst = self.meter.worst_case(model, self.cfg["max_tokens"],
                                      self.cfg["est_input_tokens"])
        if not self.meter.reserve(worst):
            self.stopped = True
            return None
        kwargs = {
            "max_tokens": self.cfg["max_tokens"],
            "output_config": {"effort": self.cfg["effort"][model],
                              "format": {"type": "json_schema", "schema": SCHEMA}},
            "messages": [{"role": "user", "content": [
                {"type": "image", "source": {
                    "type": "base64", "media_type": "image/jpeg",
                    "data": image_b64(crop, self.cfg.get("image_long_side", 1024))}},
                {"type": "text", "text": prompt}]}],
            "_escalation": escalation,
        }
        try:
            r = self.send(model, kwargs)
        finally:
            self.meter.release(worst)
        usd = self.meter.cost(model, r["input_tokens"], r["output_tokens"])
        self.meter.add(model, usd)
        r = {**r, "usd": round(usd, 6)}
        self.cache[key] = r
        return r

    def save(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.cache_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.cache, indent=0))
        tmp.replace(self.cache_path)


def prompt_for(cands: list[catalog.Candidate], cfg: dict | None = None) -> str:
    lines = [f"{i}. {c.artist or '?'} - {c.title or '?'}" + (f" ({c.year})" if c.year else "")
             for i, c in enumerate(cands, 1)]
    text = SINGLES_PROMPT if (cfg or {}).get("prompt") == "label" else PROMPT
    return text.format(choices="\n".join(lines) or "(no entries)")


def answer(r: dict | None) -> dict:
    if not r or r.get("stop_reason") != "end_turn":
        return {}
    return vlm.parse_json(r.get("text", ""))


def _cands(con: sqlite3.Connection, read: dict, entry: dict, cfg: dict
           ) -> list[catalog.Candidate]:
    if vlm.readable(read):
        if cfg.get("label_number") and read.get("catalog_number_label"):
            # the number the close-ups of the label agreed on, not the first reading's
            read = {**read, "catalog_number": read["catalog_number_label"]}
        return vlm.candidates_for(con, read, entry.get("candidates", []), cfg)
    # nothing read: OCR's own candidates, best first
    return [catalog.Candidate(c["kind"], c["id"], c.get("artist"), c.get("title"),
                              c.get("year"), 0.0, c.get("score", 0.0))
            for c in entry.get("candidates", [])[:cfg["verify_candidates"]]]


def _same_read(a: dict, b: dict) -> bool:
    return (vlm._fold(str(a.get("artist") or "")) == vlm._fold(str(b.get("artist") or ""))
            and vlm._fold(str(a.get("title") or "")) == vlm._fold(str(b.get("title") or "")))


def _title_words(title: str | None) -> set[str]:
    return {w for w in vlm._fold(title or "").split() if len(w) > 2 and w not in vlm._FILLER}


def _seen(entry: dict, title: set[str]) -> set[str]:
    """The words of a title that were read on the cover, by the text reader or the local model."""
    read = " ".join([str(entry.get("ocr_text") or ""),
                     *(str(v or "") for v in (entry.get("vlm_read") or {}).values())])
    words = [w for w in vlm._fold(read).split() if len(w) > 2]
    return {t for t in title if any(fuzz.ratio(t, w) >= 80 for w in words)}


def title_seen(entry: dict, c: catalog.Candidate) -> bool:
    """Whether any telling word of the record's title was read on the cover."""
    title = _title_words(c.title)
    return not title or bool(_seen(entry, title))


def nobody_credited(c: catalog.Candidate, *reads: dict) -> bool:
    """The record is filed under nobody ("Unknown Artist", "Various") while the cover or label
    names an act: an unsure pick of it confirms nothing."""
    if vlm._fold(c.artist or "") not in vlm._COMPILATION:
        return False
    label = [w for r in reads for w in vlm._fold(str(r.get("label") or "")).split()]
    label += vlm._fold(c.title or "").split()  # "My Fair Lady" read as the act is the title
    for r in reads:
        act = vlm._fold(str(r.get("artist") or ""))
        if not act or act in vlm._COMPILATION or "no artist" in act:
            continue
        if any(all(fuzz.ratio(w, x) < 80 for x in label) for w in act.split()
               if w not in vlm._FILLER):  # more than the label's own name
            return True
    return False


def fuller_credit(c: catalog.Candidate, cands: list[catalog.Candidate], entry: dict
                  ) -> catalog.Candidate:
    """Of the listed records with the picked one's title, the one that credits somebody more
    whose name was read too ("... Conducted By Joseph Gershenson")."""
    who, title = _title_words(c.artist), _title_words(c.title)
    for o in cands:
        more = _title_words(o.artist) - who
        if (more - CREDIT and who <= _title_words(o.artist) and title <= _title_words(o.title)
                and {w for w in more if w not in CREDIT} == _seen(entry, more) - CREDIT):
            return o
    return c


def rival_title(con, entry: dict, c: catalog.Candidate, cfg: dict) -> bool:
    """Part of the title was read, and another record of the same act has that part too:
    "WORLD" on an Eddy Arnold sleeve is My World as well as The Wonderful World Of."""
    act = set(vlm._fold(c.artist or "").split())
    title = _title_words(c.title) - act
    seen = _seen(entry, title)
    if not seen or seen == title:
        return False
    for r in catalog.search(con, f"{c.artist} {' '.join(sorted(seen))}",
                            cfg.get("search_candidates", 20), cfg.get("fts_candidates", 300)):
        words = _title_words(r.title) - act
        if ((r.kind, r.id) != (c.kind, c.id) and seen <= words and not title <= words
                and fuzz.token_set_ratio(vlm._fold(r.artist or ""), vlm._fold(c.artist or "")) >= 90):
            return True
    return False


CREDIT = {"conducted", "conductor", "under", "direction", "featuring", "orchestra", "chorus"}
_WORK = re.compile(r"\b(?:symphon\w*|concert[oi]s?|sonatas?|op|opus|suite|overtures?)\b")


def _symphonic(title: str | None) -> bool:
    """A composer's work, which many orchestras recorded: the players must be read too."""
    return bool(_WORK.search(vlm._fold(title or "")))


def spelled_record(con, d: dict, entry: dict, cfg: dict) -> catalog.Candidate | None:
    """The one record whose whole title and act a confident reading spells out, although the
    model picked nothing from its list ("Polka Party: Beer and Pretzel Polkas"; it wants the
    list's entry to be worded as the cover is). At least half of the title's telling words must
    also have been read by the text reader or the local model, and no other act or album of the
    catalog may fit as well."""
    if d.get("confident") is not True:
        return None
    said, act = _title_words(d.get("title")), _title_words(d.get("artist"))
    if not said or not act:
        return None
    fits: dict[str, catalog.Candidate] = {}
    for q in (f"{d.get('artist')} {d.get('title')}", str(d.get("title"))):
        for c in catalog.search(con, q, cfg.get("search_candidates", 20),
                                cfg.get("fts_candidates", 300)):
            who = _title_words(c.artist)
            title = _title_words(c.title) - act - who
            if not title or not who or not title <= said or not (act <= who or who <= act):
                continue
            extra = said - title - act - who
            if vlm.edition_differs(d.get("title"), c.title) or (
                    extra and len(title) < 3):  # "Polkas" is not "Beer And Pretzel Polkas"
                continue
            if 2 * len(_seen(entry, title)) < len(title):
                continue
            fits.setdefault(f"{c.kind}{c.id}", c)
    # two acts fit (a composer's symphony by several orchestras): it is neither for certain
    if len({frozenset(_title_words(c.artist)) for c in fits.values()}) != 1:
        return None
    who = _title_words(next(iter(fits.values())).artist)
    if len(who - act) > 2 * len(act) or (who - act and _symphonic(d.get("title"))):
        return None
    most = max(len(_title_words(c.title)) for c in fits.values())
    best = [c for c in fits.values() if len(_title_words(c.title)) == most]
    masters = [c for c in best if c.kind == "master"]
    if len(masters) == 1:
        return masters[0]
    return best[0] if len(best) == 1 else None


def spelled_label(con, d: dict, entry: dict) -> catalog.Candidate | None:
    """The one single with the number the local model read off the label, the act a confident
    paid reading gives, and that reading's title as one whole side."""
    number = str((entry.get("vlm_read") or {}).get("catalog_number") or "")
    act, said = vlm._fold(str(d.get("artist") or "")), vlm._fold(str(d.get("title") or ""))
    if d.get("confident") is not True or not number or len(act.split()) < 2 or not said:
        return None
    # by act and title: the pressings of one single are one record
    fits = {vlm._fold(c.text): c for c in catalog.by_catno(con, number)
            if fuzz.token_set_ratio(act, vlm._fold(c.artist or "")) >= 90
            and any(fuzz.ratio(said, vlm._fold(s)) >= 90 for s in (c.title or "").split(" / "))}
    return next(iter(fits.values())) if len(fits) == 1 else None


_NUMERAL = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "i": "1", "ii": "2",
            "iii": "3", "iv": "4", "v": "5"}
DIGITS = set("123456789")
_NO = {"no", "number", "vol", "volume", "the"}


def _wording(title: str | None) -> list[str]:
    """A title's words in any order, its number written one way ("Number Two ..." = "... No. 2")."""
    return sorted(_NUMERAL.get(w, w) for w in vlm._fold(title or "").split() if w not in _NO)


def same_as_text(d: dict, entry: dict) -> catalog.Candidate | None:
    """The record the text reader had named, when the local model's reading overruled it and
    this one reads the same act and title after all."""
    was = entry.get("overruled") or {}
    if not vlm.spelled_alike(d, was.get("artist"), was.get("title")):
        return None
    kind = "master" if was.get("master_id") else "release"
    return catalog.Candidate(kind, int(was[f"{kind}_id"]), was.get("artist"), was.get("title"),
                             was.get("year"), 0.0)


def same_wording(con, d: dict, entry: dict, cfg: dict) -> catalog.Candidate | None:
    """The one record with the act and exactly the title words of a confident reading, which
    the checks on close titles miss: "Barry Manilow I", "Number Two Greatest Western Hits"."""
    said, act = _wording(d.get("title")), vlm._fold(str(d.get("artist") or ""))
    words = {w for w in said if len(w) > 2}
    if d.get("confident") is not True or len(said) < 3 or not act \
            or 2 * len(_seen(entry, words)) < len(words):
        return None
    anon = act in vlm._COMPILATION or act == "various artists"
    fits = {}
    for q in (f"{d.get('artist')} {d.get('title')}", str(d.get("title"))):
        for c in catalog.search(con, q, cfg.get("search_candidates", 20),
                                cfg.get("fts_candidates", 300)):
            who = vlm._fold(c.artist or "")
            if not (who in vlm._COMPILATION if anon else fuzz.token_sort_ratio(act, who) >= 90):
                continue
            titles = [c.title]
            # filed as "Barry Manilow", with "Barry Manilow I" only on some pressings
            if c.kind == "master" and sorted([*_wording(c.title), *(set(said) & DIGITS)]) == said:
                titles += [t for (t,) in con.execute(
                    "SELECT DISTINCT title FROM releases WHERE master_id = ?", (int(c.id),))]
            if any(_wording(t) == said for t in titles):
                fits[f"{c.kind}{c.id}"] = c
    return next(iter(fits.values())) if len(fits) == 1 else None


def printed_pick(con, d: dict, entry: dict, c: catalog.Candidate,
                 cands: list[catalog.Candidate] = ()) -> bool:
    """A confident pick whose title the model worded differently, borne out by the print: the
    text reader has every word of a long title ("Tour De Farce: American History ..."), or the
    number read is on a pressing and the title read is part of the record's ("Tuxedo Junction").
    Not when the sleeve bears out another record of the act on either reader's list just as well:
    the print of a Karl Scheit sleeve spelled out a 1978 listing, and the record was the 1967
    "Concertos For Guitar" beside it."""
    from crategoblin.identify import merge

    act = vlm._fold(c.artist).removeprefix("the ")
    printed = {"ocr_text": f"{entry.get('ocr_text') or ''} {d.get('title') or ''}"}
    for k, i, a, t in [(o.kind, o.id, o.artist, o.title) for o in cands] + [
            (o["kind"], o["id"], o.get("artist"), o.get("title"))
            for o in entry.get("candidates") or []]:
        words = _title_words(t)
        if (k, str(i)) != (c.kind, str(c.id)) and act not in vlm._COMPILATION and words \
                and fuzz.token_sort_ratio(act, vlm._fold(a).removeprefix("the ")) >= 90 \
                and _seen(printed, words) == words:
            return False

    title, said = _title_words(c.title), _title_words(d.get("title"))
    if d.get("confident") is not True or not said:
        return False
    if len(title) >= 4 and not vlm.edition_differs(d.get("title"), c.title) \
            and _seen({"ocr_text": entry.get("ocr_text")}, title) == title:
        return True
    if len(said) < 2 or not said <= title:
        return False
    number = str((entry.get("vlm_read") or {}).get("catalog_number") or "")
    bare = re.sub(r"^[A-Za-z]{1,3}[ -]?(?=\d{4})", "", number)  # "R 2050" is filed as 2050
    key = {"release_id" if c.kind == "release" else "master_id": c.id}
    return any(n and merge.carries_number(con, key, ({"vlm_read": {"catalog_number": n}},))
               for n in {number, bare})


_SCREEN = re.compile(r"soundtrack|motion picture|original cast|\bfilm\b", re.IGNORECASE)


def soundtrack(con, d: dict, entry: dict, cfg: dict) -> catalog.Candidate | None:
    """The one soundtrack with the long title a confident reading gives. Its cover names the
    film's actors where the catalog has the composer or "Various", so the act can't match."""
    said = _title_words(d.get("title"))
    if d.get("confident") is not True or len(said) < 4 or 2 * len(_seen(entry, said)) < len(said):
        return None
    text = " ".join(str(x or "") for x in (
        d.get("title"), entry.get("ocr_text"), *(entry.get("vlm_read") or {}).values()))
    if not _SCREEN.search(text):
        return None
    fits = {f"{c.kind}{c.id}": c for c in catalog.search(
        con, str(d["title"]), cfg.get("search_candidates", 20), cfg.get("fts_candidates", 300))
        if said <= _title_words(c.title) and _SCREEN.search(c.title or "")}
    return next(iter(fits.values())) if len(fits) == 1 else None


def try_model(asker: Asker, con: sqlite3.Connection, crop: Path, entry: dict, cfg: dict,
              model: str, lines: list[ocr.Line], escalation: bool = False
              ) -> tuple[catalog.Candidate | None, dict]:
    """One model's verdict: up to two calls, the second with candidates for its own
    reading when the first list held nothing it recognised."""
    read = entry.get("vlm_read") or {}
    cands = _cands(con, read, entry, cfg)
    d: dict = {}
    for attempt in range(2):
        d = answer(asker.ask(crop, model, prompt_for(cands, cfg), escalation))
        if not d or d.get("is_record") is False:
            return None, d
        i = d.get("choice")
        picked = isinstance(i, int) and 1 <= i <= len(cands)
        # a 45's label has text at every angle: no flipped sleeve when its number finds the pick
        by_number = cfg.get("upside_down_exact") and picked and cands[i - 1].exact
        if not by_number and vlm.read_upside_down(d, lines, cfg.get("max_upside_down_conf", 1.01)):
            return None, {**d, "confident": True, "upside_down": True}
        if picked:
            c = cands[i - 1]
            if cfg.get("unsure_needs_title") and not d.get("confident", True):
                c = fuller_credit(c, cands, entry)
                if nobody_credited(c, d, read):
                    return None, {**d, "rejected": c.text}
            if cfg.get("one_word_needs_title") and vlm.album_unsaid(
                    {**d, "other_text": read.get("other_text")}, c):
                return None, {**d, "rejected": c.text}
            if cfg.get("unsure_needs_title") and not d.get("confident", True) \
                    and (not title_seen(entry, c) or (
                        cfg.get("unsure_rivals") and rival_title(con, entry, c, cfg))):
                return None, {**d, "rejected": c.text}
            if ((vlm.title_fits(d, c, cfg.get("min_title_ratio", 0)) or (
                    cfg.get("two_part_title") and vlm.two_part_title(
                        {**d, "other_text": read.get("other_text")}, c))) and vlm.artist_fits(
                    d, c, cfg.get("min_artist_ratio", 0), cfg.get("min_artist_name_len", 5))) \
                    or (vlm.readable(read) and vlm.spelled_out(read, c, cfg)):
                return c, d
            if cfg.get("printed_pick") and printed_pick(con, d, entry, c, cands):
                return c, d
            return None, {**d, "rejected": c.text}
        if attempt or not vlm.readable(d) or (vlm.readable(read) and _same_read(d, read)):
            return None, d
        cands = vlm.candidates_for(con, d, entry.get("candidates", []), cfg, spelled=False)
        if not cands:
            return None, d
    return None, d


def by_label_number(asker: Asker, con: sqlite3.Connection, crop: Path, entry: dict, model: str,
                    unsure: catalog.Candidate | None) -> catalog.Candidate | None:
    """Two to four records of the act have the number on the label and the name the model was
    unsure of does not: ask which of them it is. Without a sure answer no name is given, since
    the unsure one contradicts the label."""
    read = entry.get("vlm_read") or {}
    number = str(read.get("catalog_number_label") or read.get("catalog_number") or "")
    text = vlm._fold(str(entry.get("ocr_text") or "").replace("|", " "))
    if unsure is None or len(catalog._plain_catno(number)) < 5:
        return unsure  # a short number ("C-32A") is used by many companies
    acts = (text, vlm._fold(str(read.get("artist") or "")))
    hits: dict[str, catalog.Candidate] = {}
    for c in catalog.by_catno(con, number, limit=50):
        if c.artist and any(a and fuzz.token_set_ratio(vlm._fold(c.artist), a) >= 95
                            for a in acts):
            hits.setdefault(vlm._fold(c.title or ""), c)  # each title's first pressing
    if not 2 <= len(hits) <= 4 or vlm._fold(unsure.title or "") in hits:
        return unsure
    cands = list(hits.values())
    choices = "\n".join(f"{i}. {c.artist} - {c.title}" for i, c in enumerate(cands, 1))
    d = answer(asker.ask(crop, model, NUMBER_PROMPT.format(number=number, choices=choices)))
    if asker.stopped:
        return unsure
    i = d.get("choice")
    return cands[i - 1] if d.get("confident") and isinstance(i, int) and 1 <= i <= len(cands) \
        else None


def identify_run(run_dir: Path, con: sqlite3.Connection, cfg: dict, entries: list[dict],
                 cap_usd: float, send: Sender | None = None, ledger: Path | None = None,
                 log: Callable[[str], None] | None = None) -> tuple[list[dict], Meter]:
    """Ask Claude about every crop still unnamed. Returns the entries and the meter."""
    log = log or (lambda s: print(s, file=sys.stderr, flush=True))
    meter = Meter(cfg, cap_usd, ledger)
    asker = Asker(cfg, run_dir, meter, send or sdk_sender(cfg))
    lines = ocr._load_cache(run_dir / ocr.CACHE_NAME)
    first, second = cfg["model"], cfg.get("escalate_model")
    # a glimpse ([video] glimpse_seconds) is never worth a paid call
    todo = [e for e in entries if e.get("crop") and not e.get("method") and not e.get("glimpse")]
    t = time.time()

    def one(e: dict) -> None:
        """Claude's verdict on one crop; crops are asked side by side."""
        if asker.stopped:
            return
        crop = run_dir / e["crop"]
        c, d = try_model(asker, con, crop, e, cfg, first, lines.get(e["crop"], []))
        used = first
        if c is None and second and d and not d.get("confident", True):
            c, d = try_model(asker, con, crop, e, cfg, second, lines.get(e["crop"], []),
                             escalation=True)
            used = second
        if c is not None and cfg.get("label_number") and not d.get("confident", True):
            c = by_label_number(asker, con, crop, e, used, c)
        if c is None and cfg.get("spelled_label") and d and not d.get("upside_down"):
            c = spelled_label(con, d, e)  # also a pick refused for its wording
        if c is None and cfg.get("spelled_record") and d and not d.get("rejected") \
                and not d.get("upside_down"):
            c = spelled_record(con, d, e, cfg) or (
                soundtrack(con, d, e, cfg) if cfg.get("soundtrack_title") else None) or (
                same_wording(con, d, e, cfg) if cfg.get("same_wording") else None)
        if c is None and cfg.get("spelled_alike") and d and d.get("confident") is True \
                and not d.get("upside_down"):
            c = same_as_text(d, e)
        e["claude_read"] = {k: d.get(k) for k in ("artist", "title", "choice",
                                                  "confident", "rejected")} if d else None
        if c is not None:
            ocr.name_entry(e, c, "claude-" + used.removeprefix("claude-"))

    try:
        with ThreadPoolExecutor(cfg.get("workers", 4)) as ex:
            list(ex.map(one, todo))
        if asker.stopped:
            log(f"claude: budget reached (${meter.spent:.4f} of ${cap_usd:.2f}); stopped")
    finally:
        asker.save()
    named = sum(1 for e in todo if (e.get("method") or "").startswith("claude"))
    log(f"claude: {len(todo)} unnamed crops, {meter.calls} new calls, ${meter.spent:.4f} "
        f"this run, named {named} in {time.time() - t:.1f}s")
    return entries, meter
