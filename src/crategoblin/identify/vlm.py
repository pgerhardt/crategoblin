"""Name the crops OCR could not settle with a local vision-language model.

Two calls per crop, both to an OpenAI-compatible server (vLLM, llama.cpp) on this machine:

1. extract: the model reads the cover and returns strict JSON (is_record, artist, title,
   label, catalog_number, other_text). That text is searched in the local catalog.
2. verify: the model sees the cover again with the top catalog candidates, numbered, and
   picks one or answers "none".

Only a candidate the model picks is accepted: free text with no catalog match never names a
record. Responses are cached per crop and prompt in RUN_DIR/vlm_cache/, so re-scoring is
instant and tests can replay recorded responses.
"""

from __future__ import annotations

import base64
import dataclasses
import hashlib
import io
import json
import os
import re
import sqlite3
import sys
import threading
import time
import unicodedata
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from rapidfuzz import fuzz

from crategoblin.identify import catalog, labelcrop, ocr

# (messages, cfg) -> the assistant's reply text
Transport = Callable[[list[dict], dict], str]

EXTRACT_PROMPT = """This photo shows someone flipping through vinyl records in a crate or bin. \
Read the record being looked at: the large cover standing upright in the crate. Covers that \
were already flipped forward lean or lie in front of it, tilted and partly hidden; ignore \
them, and ignore covers behind it, upside-down text, record backs, signs and dividers. \
Reply with JSON only, no prose:
{"is_record": true/false, "artist": "...", "title": "...", "label": "...", \
"catalog_number": "...", "other_text": "..."}
Use "" for anything you cannot read. Only report text printed on that one cover; \
"is_record" is false if no upright record cover is visible."""

VERIFY_PROMPT = """This photo shows someone flipping through vinyl records. Look at the \
large cover standing upright in the crate (not covers flipped forward in front of it, nor \
ones behind it). Which of these catalog entries is that record?
{choices}
Reply with JSON only: {{"choice": N}} with the number of the matching entry, or \
{{"choice": "none"}} if none of them is this record. The artist and title must both fit."""


# 45s mode: a stack of 7-inch singles, mostly in plain or company sleeves with the round
# centre label showing through the hole; some have picture sleeves
SINGLES_EXTRACT_PROMPT = """This photo shows someone flipping through a stack of 7-inch \
singles (45 rpm records). Read the single at the front, the one being looked at: its round \
centre label (often seen through the hole of a paper sleeve), or its picture sleeve if it \
has one. Ignore records behind it and ones already flipped forward. Reply with JSON only:
{"is_record": true/false, "artist": "...", "title": "...", "label": "...", \
"catalog_number": "...", "other_text": "..."}
"label" is the record company printed on the label (Columbia, Capitol, RCA Victor...); \
"catalog_number" is the issue number printed on it (like "4-43305" or "F-4142"), not the \
matrix number or a timing. When two song titles are printed, give the larger or A-side one \
as "title" and put the other in "other_text". Use "" for anything you cannot read; \
"is_record" is false if no single's label or sleeve is visible."""

LABEL_CATNO_PROMPT = """This is a close-up of the round centre label of a 7-inch single \
(it may be rotated or upside down). Reply with JSON only: {"label": "...", \
"catalog_number": "..."}
"label" is the record company name printed on it; "catalog_number" is the issue number \
printed on it (like "4-43305", "45-D-4031" or "F-4142"), not the matrix number, a \
publisher or a timing. Use "" for anything you cannot read."""

SINGLES_VERIFY_PROMPT = """This photo shows someone flipping through 7-inch singles. Look \
at the single at the front: its centre label or picture sleeve. Which of these catalog \
entries is that record? (Entries name both sides as "A-side / B-side".)
{choices}
Reply with JSON only: {{"choice": N}} with the number of the matching entry, or \
{{"choice": "none"}} if none of them is this record. The artist and a song title must fit \
(an EP may be listed under its album title rather than its songs)."""


def image_data_url(path: Path, long_side: int = 768) -> str:
    from PIL import Image

    img = Image.open(path).convert("RGB")
    img.thumbnail((long_side, long_side))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def http_transport(messages: list[dict], cfg: dict) -> str:
    """POST to an OpenAI-compatible /chat/completions endpoint."""
    body = json.dumps({"model": cfg["model"], "messages": messages,
                       "temperature": cfg.get("temperature", 0.0),
                       "seed": cfg.get("seed", 0),
                       "max_tokens": cfg.get("max_tokens", 300)}).encode()
    req = urllib.request.Request(cfg["base_url"].rstrip("/") + "/chat/completions", body,
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=cfg.get("timeout", 120)) as r:
        return json.loads(r.read())["choices"][0]["message"]["content"]


def parse_json(text: str) -> dict:
    """The first JSON object in a reply (models sometimes wrap it in ``` fences)."""
    m = re.search(r"\{.*\}", text or "", re.DOTALL)
    if not m:
        return {}
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError:
        return {}
    return d if isinstance(d, dict) else {}


class Client:
    """Model calls with an on-disk cache.

    Even at temperature 0 with a fixed seed, a batching server can answer the same
    question two ways. Answers are therefore cached by the image's bytes and the prompt
    in one file shared by every run ([vlm] answer_cache), so the same video gets the
    same readings however often it is run. A run's own older cache (keyed by crop file
    name) is still read.
    """

    def __init__(self, cfg: dict, cache_dir: Path, transport: Transport | None = None):
        self.cfg, self.transport = cfg, transport or http_transport
        slug = re.sub(r"\W+", "_", cfg["model"]).strip("_")
        cache_dir.mkdir(parents=True, exist_ok=True)
        old = cache_dir / f"{slug}.json"
        shared = cfg.get("answer_cache")
        self.cache_path = Path(shared) / f"{slug}.json" if shared else old
        self.cache: dict[str, str] = (json.loads(self.cache_path.read_text())
                                      if self.cache_path.exists() else {})
        self.old: dict[str, str] = (json.loads(old.read_text())
                                    if old.exists() and old != self.cache_path else {})
        self.calls = 0
        self.seconds = 0.0

    def ask(self, crop: Path, prompt: str) -> str:
        if self.cfg.get("fill_hole"):  # 45s: not what shows through the centre hole
            crop = labelcrop.filled(crop)
        p = hashlib.sha1(prompt.encode()).hexdigest()[:12]
        side = int(self.cfg.get("image_long_side", 768))
        # the size the model saw is part of the answer (768 predates it in the key)
        sized = "" if side == 768 else f"@{side}"
        key = f"{hashlib.sha1(crop.read_bytes()).hexdigest()[:16]}{sized}:{p}"
        for k in (key, *([f"{crop.name}:{p}"] if not sized else [])):  # new or old keys
            if key not in self.cache and k in self.old:
                self.cache[key] = self.old[k]
        if key not in self.cache:
            url = image_data_url(crop, side)
            messages = [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": url}},
                {"type": "text", "text": prompt}]}]
            t = time.time()
            self.cache[key] = self.transport(messages, self.cfg)
            self.seconds += time.time() - t
            self.calls += 1
        return self.cache[key]

    def save(self) -> None:
        """Merge with what other runs saved meanwhile, then replace the file whole."""
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        with _SAVING:  # two parts of one run may finish together
            disk = json.loads(self.cache_path.read_text()) if self.cache_path.exists() else {}
            tmp = self.cache_path.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps({**dict(self.cache), **disk}, indent=0))
            tmp.replace(self.cache_path)


def extraction_query(d: dict) -> str:
    return " ".join(str(d.get(k) or "") for k in ("artist", "title")).strip()


def read_lines(d: dict) -> list[ocr.Line]:
    """The model's reading as pseudo OCR lines: title, then artist, as the headline."""
    lines = []
    for k, h in (("title", 3.0), ("artist", 2.0), ("label", 1.0), ("other_text", 0.5)):
        v = str(d.get(k) or "").strip()
        if v:
            lines.append({"text": v, "conf": 1.0, "height": h})
    return lines


def search_queries(d: dict) -> list[str]:
    """Catalog queries for a reading: artist + title, then the title alone."""
    return list(dict.fromkeys(q for q in (extraction_query(d), str(d.get("title") or "").strip())
                              if q))


def candidates_for(con: sqlite3.Connection, d: dict, ocr_cands: list[dict], cfg: dict,
                   spelled: bool = True) -> list[catalog.Candidate]:
    """Distinct catalog records for the model's reading, topped up with OCR's candidates.

    Searches with artist + title and with the title alone (covers often omit the artist),
    then ranks everything by how well it explains the title and artist read
    (ocr.ocr_score), so "Billy Billy" cannot outrank "Billy Daniels - A Swingin' Affair".
    Candidates that fail the title or artist check are not shown to the model at all.
    """
    found: list[catalog.Candidate] = []
    exact: list[catalog.Candidate] = []
    if cfg.get("catno_first") and d.get("catalog_number"):
        # a single's label carries its catalog number: those pressings first ([singles]).
        # With the label read too, a hit is the pressing itself: it goes to the pick step
        # whatever its title (an EP is filed under its album, the label lists songs)
        hits = catalog.by_catno(con, str(d["catalog_number"]), str(d.get("label") or ""),
                                cfg["search_candidates"], cfg.get("label_ratio", 70),
                                cfg.get("catno_prefixes", ()))
        if str(d.get("label") or "").strip() and cfg.get("catno_label_exact", False):
            exact = [dataclasses.replace(c, exact=True) for c in hits]
        else:
            found += hits
    if d.get("_sides"):  # the last try, nothing else named it: only the side table's singles
        exact = side_hits(con, d, cfg)
        if not exact:
            return []
    for q in search_queries(d):
        found += catalog.search(con, q, cfg["search_candidates"], cfg["fts_candidates"],
                                cfg.get("retitle_ratio", 90))
    for c in ocr_cands:
        found.append(catalog.Candidate(c["kind"], c["id"], c.get("artist"), c.get("title"),
                                       c.get("year"), 0.0))
    lines = read_lines(d)
    head = 2 if d.get("artist") and d.get("title") else 1

    def off_label(c: catalog.Candidate) -> bool:
        # only a title read, and a label this record was never on: another album of that
        # title ("The Pick Of The Country" on RCA Victor is not Roy Drusky's on Mercury)
        return (not str(d.get("artist") or "").strip()
                and catalog.normalize(c.artist or "") not in ("", "various")
                and catalog.other_label(con, str(d.get("label") or ""), c))

    if cfg.get("title_only_label") and any(
            passes_gates(d, c, cfg) and catalog.on_label(con, str(d.get("label") or ""), c)
            for c in found):
        found = [c for c in found if not off_label(c)]  # (a misread label leaves them all)
    for c in found:
        c.score = ocr.ocr_score(lines, c.text, head_lines=head) if lines else 0.0
    found.sort(key=lambda c: (-c.score, c.kind, c.id))  # ties broken the same way every run
    seen, out = set(), []
    if exact and cfg.get("exact_only"):  # the label's own pressing: no title-search others
        found = []
    for c in exact[:cfg["verify_candidates"]]:
        k = catalog.normalize(c.text)
        if k not in seen:
            seen.add(k)
            out.append(c)
    for c in found if len(out) < cfg["verify_candidates"] else []:
        k = catalog.normalize(c.text)
        if (k and k not in seen and c.score >= cfg.get("min_candidate_score", 0)
                and passes_gates(d, c, cfg)):
            seen.add(k)
            out.append(c)
        if len(out) >= cfg["verify_candidates"]:
            break
    if not out and cfg.get("label_as_artist"):
        for c in found:  # the company's name read as the artist ("BOWMAR")
            k = catalog.normalize(c.text)
            if k and k not in seen and company_read(con, d, c):
                seen.add(k)
                out.append(c)
            if len(out) >= cfg["verify_candidates"]:
                break
    if not out and spelled:  # nothing fits the fields as read: records the cover spells out
        whole = [c for c in found if spelled_out(d, c, cfg)]
        # ... unless another record of the act read also holds every title word read: a
        # part of a title ("WORLD") is then no evidence for one ("My World" / "The World
        # Of Eddy Arnold")
        tw = {w for w in _fold(str(d.get("title") or "")).split() if w not in _FILLER}
        names = {catalog.normalize(c.text) for c in whole}
        # (a volume or year the cover does not show is no rival: "Vol. 1" beside "VOL. 2")
        seen_n = set(re.findall(r"\d+", " ".join(str(v or "") for v in d.values())))
        rival = tw and any(
            catalog.normalize(c.text) not in names
            and set(re.findall(r"\d+", c.title or "")) <= seen_n and tw <= set(_fold(c.title or "").split())
            and fuzz.token_set_ratio(_fold(str(d.get("artist") or "")), _fold(c.artist or ""))
            >= cfg.get("spelled_rival_artist", 90)
            for c in found)
        for c in [] if rival else whole:
            k = catalog.normalize(c.text)
            if k and k not in seen:
                seen.add(k)
                out.append(c)
            if len(out) >= cfg["verify_candidates"]:
                break
    return out


def company_read(con, d: dict, c: catalog.Candidate) -> bool:
    """The title read is the record's whole title, and the artist read is the company that put
    it out: "BOWMAR" / "Songs of the Presidency" is the Jimmy Joyce Singers on Bowmar."""
    artist, title = str(d.get("artist") or ""), _fold(str(d.get("title") or ""))
    words = [w for w in title.split() if w not in _FILLER]
    return (bool(artist.strip()) and len(words) >= 2
            and fuzz.ratio(title, _fold(c.title or "")) >= 90
            and catalog.on_label(con, artist, c, 90))


_SIDES: dict[str, object] = {}


def side_hits(con, d: dict, cfg: dict) -> list[catalog.Candidate]:
    """Singles with a side titled as the label read, by the act read ([singles.vlm]
    side_titles, the 7-inch side table): the catalog files a single under its A-side, so a
    B-side label ("Kay Starr - Kay's Lament") found nothing. The pressing must also be on the
    label read, or carry the number read ("Jack, Jack, Jack" / "The Moon Was Yellow" on Rama is
    not Jack Pleis on Brunswick). A hit is then treated like a number and label match: the pick step, then one_pressing, decide among them."""
    from crategoblin.identify import sides

    title, artist = str(d.get("title") or "").strip(), str(d.get("artist") or "").strip()
    if not title or not artist:
        return []
    path = cfg["sides_db"]
    if path not in _SIDES:
        _SIDES[path] = sides.Sides(Path(path))
    fit, afit = cfg.get("side_title_fit", 90), cfg.get("exact_artist_ratio", 85)
    out = []
    allowed = getattr(con, "allowed", None)
    for rid, tracks in _SIDES[path].find(title, cfg.get("side_limit", 200)):
        if not any(fuzz.ratio(_fold(title), _fold(t)) >= fit for t in tracks):
            continue
        row = con.execute("SELECT artist, title, year, fmt, label, catno FROM releases "
                          "WHERE release_id = ?", (rid,)).fetchone()
        if row is None or (allowed is not None and row[3] not in allowed):
            continue
        if fuzz.token_set_ratio(_fold(artist), _fold(row[0] or "")) < afit:
            continue
        if (d.get("label") or d.get("catalog_number")) and not (
                catalog.same_label(d.get("label"), row[4])
                or catalog.same_number(d.get("catalog_number"), row[5])):
            continue
        out.append(catalog.Candidate("release", rid, row[0], row[1], row[2], 0.0, 100.0,
                                     exact=True))
        if len(out) >= cfg.get("search_candidates", 20):
            break
    return out


def verify_prompt(cands: list[catalog.Candidate], cfg: dict | None = None) -> str:
    lines = [f"{i}. {c.artist or '?'} - {c.title or '?'}" + (f" ({c.year})" if c.year else "")
             for i, c in enumerate(cands, 1)]
    labels = (cfg or {}).get("prompt") == "label"
    return (SINGLES_VERIFY_PROMPT if labels else VERIFY_PROMPT).format(
        choices="\n".join(lines))


# catalog numbers an earlier label prompt gave as examples: a reading that returns one
# copied the prompt, not the label
PROMPT_ECHOES = frozenset({"443305", "f4142", "45d4031"})


def read_crop(client: Client, crop: Path, cfg: dict | None) -> dict:
    """The model's reading of a crop, without a catalog number echoed from a prompt."""
    d = parse_json(client.ask(crop, extract_prompt(cfg)))
    if catalog._plain_catno(str(d.get("catalog_number") or "")) in PROMPT_ECHOES:
        d = {**d, "catalog_number": ""}
    return d


def label_reads(client: Client, run_dir: Path, crop: str, cfg: dict) -> list[dict]:
    """Label name and catalog number read off the label alone, once per turn of it."""
    if not cfg.get("label_catno"):
        return []
    return [parse_json(client.ask(p, LABEL_CATNO_PROMPT))
            for p in labelcrop.crops(run_dir, crop, fill_hole=cfg.get("fill_hole", False))]


def vote_catno(con, d: dict, reads: list[dict], cfg: dict) -> dict:
    """The reading with the catalog number most readings agree on that is on that label in
    the catalog (the frame's own reading counts once, each turn of the label once). With no
    such number the reading is left as it was."""
    if not reads:
        return d
    votes: dict[str, list[str]] = {}
    for r in [d, *reads]:
        n = str(r.get("catalog_number") or "").strip()
        if catalog._plain_catno(n) and catalog._plain_catno(n) not in PROMPT_ECHOES:
            votes.setdefault(catalog._plain_catno(n), []).append(n)
    label = str(d.get("label") or "").strip()
    found: list[tuple[str, float]] = []  # numbers on that label in the catalog, most votes first
    for _, said in sorted(votes.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        for n in dict.fromkeys(said):
            hits = catalog.by_catno(con, n, label, cfg.get("search_candidates", 20),
                                    cfg.get("label_ratio", 70), cfg.get("catno_prefixes", ()))
            if hits:
                found.append((n, max(side_fit(d, c) for c in hits)))
                break
    if not found:
        return d
    n = found[0][0]
    # one character apart, both real ("C-82" and "C-32"): the one whose record carries the
    # title or artist read wins over the vote ([singles.vlm] catno_side_fit)
    fit = cfg.get("catno_side_fit")
    if fit and found[0][1] < fit:
        better = [m for m, f in found[1:] if f >= fit]
        if better:
            n = better[0]
    return d if n == d.get("catalog_number") else {**d, "catalog_number": n,
                                                   "catalog_number_read": d.get("catalog_number")}


def side_fit(d: dict, c: catalog.Candidate) -> float:
    """How well a pressing's credit explains the label read: the best of the title read
    against its title (or either side of "A / B"), and the artist read against its artist."""
    best = 0.0
    title = _fold(str(d.get("title") or ""))
    if title:
        sides = [c.title or "", *(c.title or "").split(" / ")]
        best = max(fuzz.token_set_ratio(title, _fold(s)) for s in sides)
    artist = _fold(str(d.get("artist") or ""))
    if artist and c.artist:
        best = max(best, fuzz.token_set_ratio(artist, _fold(c.artist)))
    return best


def extract_prompt(cfg: dict | None) -> str:
    """What to read: a cover (LPs), or a single's centre label ([singles.vlm] prompt)."""
    return SINGLES_EXTRACT_PROMPT if (cfg or {}).get("prompt") == "label" else EXTRACT_PROMPT


def pick(reply: str, n: int) -> int | None:
    """0-based index of the chosen candidate, or None."""
    choice = parse_json(reply).get("choice")
    try:
        i = int(choice)
    except (TypeError, ValueError):
        return None
    return i - 1 if 1 <= i <= n else None


def name_crop(client: Client, con: sqlite3.Connection, crop: Path, entry: dict, cfg: dict,
              lines: list[ocr.Line] | None = None) -> None:
    """Fill in entry from the model, if it settles the crop. `lines` are the crop's OCR
    lines, used to catch a reading of the cover flipped toward the camera."""
    d = read_crop(client, crop, cfg)
    entry["vlm_read"] = {k: d.get(k) for k in ("is_record", "artist", "title", "label",
                                               "catalog_number", "other_text")}
    turns = label_reads(client, crop.parent, crop.name, cfg)
    d = vote_catno(con, d, turns, cfg)
    if d.get("catalog_number") != entry["vlm_read"]["catalog_number"]:
        entry["vlm_read"]["catalog_number_label"] = d["catalog_number"]
    settle(client, con, crop, entry, d, cfg, lines)
    alts = [crop.parent / a for a in entry.get("alts", [])[: int(cfg.get("alt_frames", 0))]]
    alts = [a for a in alts if a.exists()]
    if alts and not (entry.get("master_id") or entry.get("release_id")):
        # not settled by its sharpest frame: read the sighting's other frames (a thumb or
        # glare may hide the label or number in one) and vote on label and number
        reads = [read_crop(client, a, cfg) for a in alts]
        merged = vote_frames(con, d, reads, turns, cfg)
        if merged != d:
            entry["vlm_alts"] = [{k: r.get(k) for k in ("artist", "title", "label",
                                                        "catalog_number")} for r in reads]
            entry.pop("vlm_upside_down", None)
            entry.pop("vlm_rejected", None)
            settle(client, con, crop, entry, merged, cfg, lines)
            d = merged
        if cfg.get("alt_each") and not (entry.get("master_id") or entry.get("release_id")):
            # still unnamed: each other frame's own reading, in turn ([vlm] alt_each), for a
            # cover misread or half hidden in its sharpest frame
            for a, r in zip(alts, reads):
                settle(client, con, a, entry, r, cfg, None)
                if entry.get("master_id") or entry.get("release_id"):
                    entry["vlm_alt_named"] = a.name
                    entry.pop("vlm_rejected", None)
                    break
    if cfg.get("printed_numbers") and not (entry.get("master_id") or entry.get("release_id")):
        hits = number_hits(con, d, lines or [], cfg)
        if hits:  # still unnamed: a catalog number printed on the cover, and a title to match
            entry["vlm_number"] = [c.text for c in hits]
            i = pick(client.ask(crop, verify_prompt(hits, cfg)), len(hits))
            if i is not None:
                ocr.name_entry(entry, hits[i], "vlm")
                entry.pop("vlm_rejected", None)
    if cfg.get("sides_db") and not (entry.get("master_id") or entry.get("release_id")):
        # still unnamed: the title read may be the B-side of a single filed under its A-side
        # ([singles.vlm] side_titles); never used to rename or re-press a named single
        named = {k: entry.get(k) for k in ("vlm_upside_down", "vlm_rejected")}
        entry.pop("vlm_upside_down", None)
        settle(client, con, crop, entry, {**d, "_sides": True}, cfg, lines)
        if entry.get("master_id") or entry.get("release_id"):
            entry["vlm_side_title"] = True
        else:
            entry.update({k: v for k, v in named.items() if v is not None})


_SAVING = threading.Lock()
_NUMBER = re.compile(r"\b[A-Z]{0,5}[ /-]?\d{2,6}[A-Z]{0,2}\b")


def number_hits(con, d: dict, lines: list[ocr.Line], cfg: dict) -> list[catalog.Candidate]:
    """Pressings whose whole catalog number is printed on the cover and whose title is too:
    "STAGECOACH" with 6077 is Jerry Goldsmith's score though the cover names its producer, and
    "Lonesome Country" with ABCS-618 is Curly Putman's though the name was misread. The
    title read must be in the record's, or the record's whole title in the text, by two
    telling words or more: numbers of the records behind show in the frame as well."""
    texts = [ln["text"] for ln in lines if ln.get("conf", 1) >= cfg.get("number_conf", 0.6)]
    texts.append(str(d.get("catalog_number") or ""))
    numbers = dict.fromkeys(m.group(0).strip() for t in texts for m in _NUMBER.finditer(t.upper())
                            if len(re.sub(r"\W", "", m.group(0))) >= 4)

    # S/6077 read as 5/6077
    numbers.update({"S" + m: None for t in texts for m in re.findall(r"\b5([/-]\d{3,6})\b", t)})

    def telling(s: str) -> set[str]:
        return {w for w in _fold(s).split() if w not in _FILLER and len(w) > 1}

    read = telling(str(d.get("title") or ""))
    vols = set(re.findall(r"\bvol(?:ume)?\.? ?(\d+)", str(d.get("title") or ""), re.IGNORECASE))
    text = telling(" ".join([*texts, *(str(d.get(k) or "") for k in (
        "artist", "title", "label", "other_text"))]))
    out: dict[str, catalog.Candidate] = {}
    for n in list(numbers)[:10]:
        for c in catalog.by_catno(con, n, "", cfg["search_candidates"]):
            title, whole = telling(c.title or ""), telling(c.text)
            if vols and vols.isdisjoint(re.findall(r"\d+", c.title or "")):
                continue  # "Vol. 4" was read: another volume than this one
            if (len(read) >= 2 and read <= whole) or (len(title) >= 2 and title <= text):
                out.setdefault(catalog.normalize(c.text), c)
    return list(out.values())[:cfg["verify_candidates"]]


def vote_frames(con, d: dict, reads: list[dict], turns: list[dict], cfg: dict) -> dict:
    """One reading from a sighting's frames: the label most frames read (the sharpest frame
    breaks ties), artist and title from the sharpest frame or else the first frame that read
    both, and the catalog number voted over every frame and turn of the label (vote_catno)."""
    frames = [d, *reads]
    labels = [str(r.get("label") or "").strip() for r in frames]
    groups: list[list[str]] = []
    for lab in filter(None, labels):
        for g in groups:
            if fuzz.token_set_ratio(_fold(lab), _fold(g[0])) >= cfg.get("label_ratio", 70):
                g.append(lab)
                break
        else:
            groups.append([lab])
    out = dict(d)
    if groups:
        best = max(groups, key=len)
        if len(best) > 1 or not labels[0]:
            out["label"] = labels[0] if labels[0] in best else best[0]
    if not (str(d.get("artist") or "").strip() and str(d.get("title") or "").strip()):
        both = next((r for r in reads if str(r.get("artist") or "").strip()
                     and str(r.get("title") or "").strip()), None)
        if both:
            out.update(artist=both["artist"], title=both["title"],
                       is_record=both.get("is_record", True))
    return vote_catno(con, out, [*reads, *turns], cfg)


def same_album(cands: list[catalog.Candidate], i: int) -> int:
    """One album can be listed under several of its pressings' titles ("Concertos For Guitar",
    "Music For Guitar"): whichever the model picked, the one closest to the text read."""
    return next(j for j, c in enumerate(cands) if (c.kind, c.id) == (cands[i].kind, cands[i].id))


def settle(client: Client, con: sqlite3.Connection, crop: Path, entry: dict, d: dict,
           cfg: dict, lines: list[ocr.Line] | None) -> None:
    """Name entry from reading d, if the catalog and the model's pick agree."""
    if not readable(d):
        return
    if series_sleeve(d, cfg):
        entry["vlm_series"] = True
        return
    cands = candidates_for(con, d, entry.get("candidates", []), cfg)
    if flipped(d, lines or [], cands, cfg):
        entry["vlm_upside_down"] = True
        return
    if not cands:
        return
    i = pick(client.ask(crop, verify_prompt(cands, cfg)), len(cands))
    entry["vlm_candidates"] = [c.text for c in cands]
    if i is None:
        one = one_pressing(d, cands, cfg)
        if one:  # the model saw a side the catalog's title leaves out
            entry["vlm_exact_artist"] = True
            ocr.name_entry(entry, one, "vlm")
        return
    i = same_album(cands, i)

    if cands[i].exact:  # catalog number and label agree: the pick step was the check
        ocr.name_entry(entry, cands[i], "vlm")
        return
    if not (passes_gates(d, cands[i], cfg) or spelled_out(d, cands[i], cfg)):
        entry["vlm_rejected"] = cands[i].text
        return
    spelled = ocr_spelled(entry, d, cands[i], cfg)
    if spelled is not None:  # the cover's text names an album the model's name-only read missed
        entry["vlm_rejected"] = cands[i].text
        ocr.name_entry(entry, spelled, "ocr")
        return
    if cfg.get("hits_need_artist") and hits_unseen(entry, cands[i]):
        entry["vlm_rejected"] = cands[i].text
        return
    ocr.name_entry(entry, cands[i], "vlm")


_HITS = {"greatest", "hits", "hit", "best", "very", "golden", "gold", "more", "all", "time", "ii",
         "iii", "collection", "album"}


def hits_unseen(entry: dict, c: catalog.Candidate) -> bool:
    """A "Greatest Hits" whose only telling word is its artist, and that artist nowhere in the
    text printed on the cover: the model guessed who from the picture ("Diana Ross" on a Barbra
    Streisand sleeve). Left for the next reader rather than named."""
    text = _fold(str(entry.get("ocr_text") or ""))
    act = [w for w in _fold(c.artist or "").split() if len(w) > 3 and w not in _FILLER]
    if len(text.split()) < 6 or not act:
        return False
    if any(w not in _FILLER | _HITS and not w.isdigit() and len(w) > 1
           and not any(w.rstrip("s") == a.rstrip("s") for a in _fold(c.artist or "").split())
           for w in _fold(c.title or "").split()):
        return False
    run = text.replace(" ", "")
    return not any(fuzz.partial_ratio(a, run) >= 75 for a in act)


_FILLER = {"the", "a", "an", "and", "of", "with", "to", "in", "on", "for", "by", "his", "her",
           "their", "orchestra", "various", "vol", "volume"}


def _words(s: str | None) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", (s or "").lower()) if t not in _FILLER and len(t) > 1}


def ocr_spelled(entry: dict, d: dict, pick: catalog.Candidate, cfg: dict
                ) -> catalog.Candidate | None:
    """The album the cover's OCR text spells out, when the model read only a name (no
    title) that appears nowhere in that text ("Skyline" for a "Shine" title logo, the text
    reading "Shine | Featuring | NEW SONG | with | Rick Powell"): the OCR candidate with at
    least [vlm] ocr_min_words of its words in the text, covering [vlm] ocr_min_cover of
    them. None when the rule is off or nothing qualifies. Measured over the 18 keyed crates
    (docs/notes-2026-12-14.md): wider versions (a title read too, or some support for the
    pick) undid right names, so it stays this narrow."""
    if not cfg.get("ocr_over_name_only") or (d.get("title") or "").strip():
        return None
    text = _words(entry.get("ocr_text"))
    if not text or _words(f"{pick.artist} {pick.title}") & text:
        return None
    best, key = None, (0, 0.0)
    for c in entry.get("candidates") or []:
        w = _words(f"{c.get('artist')} {c.get('title')}")
        if not w:
            continue
        k = (len(w & text), len(w & text) / len(w))
        if k > key:
            best, key = c, k
    if best is None or key[0] < int(cfg.get("ocr_min_words", 3)) \
            or key[1] < float(cfg.get("ocr_min_cover", 0.8)):
        return None
    return catalog.Candidate(best["kind"], int(best["id"]), best.get("artist"), best.get("title"),
                             best.get("year"), 0.0, float(best.get("score") or 0.0))


def one_pressing(d: dict, cands: list[catalog.Candidate], cfg: dict) -> catalog.Candidate | None:
    """With [singles.vlm] exact_artist on: the catalog number and label read find one
    record (every exact hit the same artist and title) and the artist read fits it. The
    verify step said none because the label shows the B-side, or a title the catalog
    leaves out ("The Happenings - I Got Rhythm" read as "You're In A Bad Way")."""
    exact = [c for c in cands if c.exact]
    if not cfg.get("exact_artist") or not exact or len(exact) != len(cands):
        return None
    artist = str(d.get("artist") or "").strip()
    if not artist:
        # nothing read but the songs: one record under that number and label is it
        # ([singles.vlm] exact_no_artist; an EP's label lists songs, not the act)
        if cfg.get("exact_no_artist") and len({catalog.normalize(c.text) for c in exact}) == 1:
            return exact[0]
        return None
    # another act's record shares the number on that label (a Capitol 4542 in Holland):
    # the ones whose artist fits the read, if they are one record ([singles.vlm] exact_artist_only)
    ratio = cfg.get("exact_artist_ratio", 85)
    if cfg.get("exact_artist_only"):
        exact = [c for c in exact
                 if fuzz.token_set_ratio(_fold(artist), _fold(c.artist or "")) >= ratio]
    if not exact or len({catalog.normalize(c.text) for c in exact}) != 1:
        return None
    return exact[0] if fuzz.token_set_ratio(_fold(artist), _fold(exact[0].artist or "")) >= ratio \
        else None


def same_song(a: catalog.Candidate, b: catalog.Candidate, min_ratio: float = 90) -> bool:
    """One artist and a side title in common ("Judy Collins - Amazing Grace" and "Judy
    Collins - Amazing Grace / The Hostage")."""
    if fuzz.token_set_ratio(_fold(a.artist or ""), _fold(b.artist or "")) < min_ratio:
        return False

    def sides(c: catalog.Candidate) -> set[str]:
        return {_fold(t) for t in re.split(r"\s+/\s+", c.title or "") if _fold(t)}
    return any(fuzz.ratio(x, y) >= min_ratio for x in sides(a) for y in sides(b))


def flipped(d: dict, lines: list[ocr.Line], cands: list[catalog.Candidate], cfg: dict) -> bool:
    """The reading is of a cover flipped toward the camera (read_upside_down), unless the
    catalog number and label read off a single's label find the pressing
    ([singles.vlm] upside_down_exact): a label's text runs at every angle, and a number
    on the label it was read with is the single in front."""
    if cfg.get("upside_down_exact") and any(c.exact for c in cands):
        return False
    return read_upside_down(d, lines, cfg.get("max_upside_down_conf", 1.01))


_HITS_ONLY = re.compile(r"^(?:(?:the|very|best|of|greatest|hits?|all|time|more|vol|volume|no|\d+|"
                   r"i{1,3}|one|two|three)\s*)+$")  # a title many acts have


def read_upside_down(d: dict, lines: list[ocr.Line], min_conf: float,
                     min_ratio: float = 85) -> bool:
    """The title the model read is in the OCR's upside-down text and not in its upright
    text: it read the cover flipped forward ("Mac Davis" printed upside down below "Joy Is
    Like The Rain"), not the one standing in the crate."""
    title = _fold(str(d.get("title") or ""))
    if len(title) < 4:
        return False

    def seen(ls: list[ocr.Line]) -> bool:
        # a line much shorter than the title ("o") would match any title partially
        return any(fuzz.partial_ratio(title, t) >= min_ratio
                   for t in (_fold(ln["text"]) for ln in ls) if len(t) >= len(title) / 2)

    flipped = [ln for ln in lines if ln.get("upside_down", 0.0) >= min_conf]
    upright = [ln for ln in lines if ln.get("upside_down", 0.0) < min_conf]
    if not seen(flipped) or seen(upright):
        return False
    act = _fold(str(d.get("artist") or ""))
    if len(act) >= 4 and _HITS_ONLY.match(title):
        # "Greatest Hits" is on the flipped Helen Reddy sleeve and on the Streisand behind it:
        # the act says which one was read
        return any(fuzz.partial_ratio(act.replace(" ", ""), _fold(ln["text"]).replace(" ", ""))
                   >= min_ratio for ln in flipped if len(_fold(ln["text"])) >= 4)
    return True


def _one_word(d: dict, c: catalog.Candidate) -> bool:
    """One word read as the artist, no title, and no word of this record's title anywhere:
    too little to name it by ("ULTRA" on the back of a Petra LP is not Ultra's "Zoll"). Nor is
    half a name enough for an album called by its act's name ("DUKES OF HELLAND")."""
    name = _fold(str(d.get("artist") or ""))
    if str(d.get("title") or "").strip() or not name:
        return False
    if ocr.name_only(c):
        def bare(t: str) -> str:
            return " ".join(w for w in _fold(t).split() if w not in _FILLER)
        return max(fuzz.ratio(bare(name), bare(x or "")) for x in (c.artist, c.title)) < 85
    title = {w for w in _fold(c.title or "").split() if w not in _FILLER}
    if len(name.split()) != 1:
        # part of a name ("EL JOHNSON" is not the Brothers Johnson): every word read must be in
        # the credit, unless the cover says a word of the title too
        credit = _fold(c.artist or "").split()
        rest = [w for w in name.split() if len(w) > 1 and w not in _FILLER
                and not any(fuzz.ratio(w, a) >= 80 for a in credit)]
        said = {*rest, *_fold(str(d.get("other_text") or "")).split()}
        return bool(rest) and not said & {w for w in title if len(w) > 2}
    read = set(_fold(" ".join(str(d.get(k) or "") for k in ("artist", "other_text"))).split())
    return not read & title


def album_unsaid(d: dict, c: catalog.Candidate) -> bool:
    """Only a name read, and the pick is "The <name> Album", a word nothing on the cover said:
    any of the act's records fits as well ("That's That" was named The Michael Johnson Album)."""
    title = {w for w in _fold(c.title or "").split() if w not in _FILLER}
    act = set(_fold(c.artist or "").split())
    if title - act - {"el", "de", "la", "le", "das"} != {"album"}:  # "El álbum de ..." too
        return False
    read = set(_fold(" ".join(str(d.get(k) or "") for k in (
        "artist", "title", "other_text", "label"))).split())
    return "album" not in read


def passes_gates(d: dict, c: catalog.Candidate, cfg: dict) -> bool:
    """Whether a candidate agrees with the title and artist read (see the two checks), or
    is spelled out whole on the cover (spelled_out)."""
    if cfg.get("one_word_needs_title") and (_one_word(d, c) or album_unsaid(d, c)):
        return False
    return ((title_fits(d, c, cfg.get("min_title_ratio", 0), cfg.get("split_sides", False))
             or (cfg.get("two_part_title") and two_part_title(d, c)))
            and artist_fits(
            d, c, cfg.get("min_artist_ratio", 0), cfg.get("min_artist_name_len", 5)))


def spelled_out(d: dict, c: catalog.Candidate, cfg: dict) -> bool:
    """Nearly every word of the record's credit and title is somewhere in what was read
    ([vlm] spelled_share, at least spelled_words distinct words): the read put the words in
    other fields than the catalog does ("Mort Garson" / "Symphony For Soul The Total Eclipse"
    for "The Total Eclipse - Symphony For Soul"; "Beverly Sills" / "Concert" plus the
    credit's "with artists of the Chamber Music Society of Lincoln Center")."""
    share = cfg.get("spelled_share", 0)
    if not share:
        return False
    read = " ".join(str(d.get(k) or "") for k in ("artist", "title", "label", "other_text"))
    rf = _fold(read)
    rw, squashed = set(rf.split()), rf.replace(" ", "")
    words = list(dict.fromkeys(w for w in _fold(f"{c.artist or ''} {c.title or ''}").split()
                               if w not in _FILLER and len(w) > 1))
    if len(words) < cfg.get("spelled_words", 3):
        return False
    hit = sum(1 for w in words if w in rw or (len(w) >= 4 and w in squashed))
    if hit / len(words) < share:
        return False
    # ... and the title read is in the record's name ("My World" is not "The World Of ...")
    cw = set(_fold(f"{c.artist or ''} {c.title or ''}").split())
    tw = [w for w in dict.fromkeys(_fold(str(d.get("title") or "")).split())
          if w not in _FILLER and len(w) > 1]
    if tw and sum(1 for w in tw if w in cw) / len(tw) < share:
        return False
    # numbers and editions must agree with everything read ("Vol. 4" is not "Vol. 1")
    cand = _fold(c.title or "")
    rn, cn = set(re.findall(r"\d+", rf)), set(re.findall(r"\d+", cand))
    if cn and not cn <= rn:
        return False
    if _EDITION.search(" ".join(set(cand.split()) - rw)):
        return False
    # a credit made of two covers' words ("John Gary Williams")
    return not stitched(_fold(str(d.get("artist") or "")), _fold(c.artist or ""),
                        _fold(str(d.get("title") or "")))


def series_sleeve(d: dict, cfg: dict) -> bool:
    """Only the name of a record series or club was read, with no artist and no catalog
    number ("Music Treasures of the World"): it names the sleeve, not the disc inside, so
    nothing is named from it ([vlm] series_titles, from the owner's rulings)."""
    if str(d.get("artist") or "").strip() or str(d.get("catalog_number") or "").strip():
        return False
    read = _fold(str(d.get("title") or ""))
    return bool(read) and any(fuzz.ratio(read, _fold(t)) >= 90
                              for t in cfg.get("series_titles", []))


def readable(d: dict) -> bool:
    """The model saw a record and read an artist or a title."""
    return d.get("is_record") is not False and bool(extraction_query(d))


_EDITION = re.compile(r"\b(?:vol|volume|part|pt|ii|iii|iv|two|three|[1-9])\b")


def edition_differs(read: str | None, title: str | None) -> bool:
    """One title carries a volume or number that the other does not."""
    a, b = (sorted(_EDITION.findall(_fold(t or "").replace("volume", "vol"))) for t in (read, title))
    return a != b


def two_part_title(d: dict, c: catalog.Candidate) -> bool:
    """The sleeve prints the record's title in two places, and the model read the second as
    other text: "BRIGADOON" and "AN ORIGINAL CAST RECORDING". Every word of the record's title
    is in the two, and every word of the title read is in the record's. A long other text (a
    track list) holds too many words to say anything. Nor is a title enough with no act read:
    "Purpose", "A Contemporary Musical for Youth" is two groups' record."""
    read, more = _fold(str(d.get("title") or "")).split(), _fold(
        str(d.get("other_text") or "")).split()
    title = _fold(c.title or "").split()
    if not _fold(str(d.get("artist") or "")) or not set(read) - _FILLER or not 2 <= len(more) <= 12:
        return False
    return set(read) < set(title) <= {*read, *more}


_ONE_WAY = {"vol": "volume", "no": "number", "pt": "part", "i": "1", "ii": "2", "iii": "3",
            "iv": "4", "v": "5", "vi": "6", "one": "1", "two": "2", "three": "3"}


def spelled_alike(d: dict, artist: str | None, title: str | None) -> bool:
    """The act and title read are these, letter for letter but for how a number, "Volume" or a
    compound is written ("Addictions Vol. 1" / "Addictions Volume I", "Blue Grass Festival" /
    "Bluegrass Festival"), the act's name in the title, or the rest of a long title after
    " / ". Nothing close counts: "Eva" is not "Eve", nor "The Best" "Best"."""
    def plain(s: str, act: str) -> str:
        words = _fold(re.sub(r"(?i)['\u2019]s\b", "", s)).split()
        mine = _fold(act).split()
        for n in range(len(words) - len(mine) + 1):
            if mine and words[n:n + len(mine)] == mine and len(words) > len(mine):
                words = words[:n] + words[n + len(mine):]
                break
        return "".join(_ONE_WAY.get(w, w) for w in words)

    who, act = re.sub(r"(?i)['\u2019]s\b", "", str(d.get("artist") or "")), str(artist or "")
    read = plain(str(d.get("title") or ""), act)
    if len(read) < 4 or not _fold(who) or read == _fold(act).replace(" ", ""):
        return False
    a, b = set(_fold(who).split()) - _FILLER, set(_fold(act).split()) - _FILLER
    if not a or not b or not (a <= b or b <= a):
        return False
    first = (title or "").split(" / ")[0]
    return read in {plain(title or "", act), plain(first, act)}


def title_fits(d: dict, c: catalog.Candidate, min_ratio: float, sides: bool = False) -> bool:
    """A pick must agree with the title the model read, if it read one. Small models pick
    another album by the same artist when the right one is not listed, so this is strict:

    - numbers must agree ("30 Solid Gold Hits" is not "Solid Gold Hits 36");
    - the difference may not name another edition ("Greatest Hits Volume Two");
    - the titles must be close (ratio or token_sort_ratio >= min_ratio), or the title read
      (two words at least) must appear whole inside the candidate's ("George M!" in
      "Music From The Broadway Musical George M!"), or three words or more of it must
      appear in order ("More Fabulous Fifties" in "More Songs Of The Fabulous Fifties").
    """
    read = _fold(str(d.get("title") or ""))
    if not read or not min_ratio:
        return True
    # a single is filed as "A-side / B-side": the label read names one side
    if sides and "/" in (c.title or "") and any(
            title_fits(d, dataclasses.replace(c, title=side.strip()), min_ratio)
            for side in (c.title or "").split("/")):
        return True
    cand = _fold(c.title or "")
    rn, cn = set(re.findall(r"\d+", read)), set(re.findall(r"\d+", cand))
    if rn and cn and not (rn <= cn or cn <= rn):
        return False
    r, k = set(read.split()), set(cand.split())
    if _EDITION.search(" ".join(r ^ k)):
        return False
    if max(fuzz.ratio(read, cand), fuzz.token_sort_ratio(read, cand)) >= min_ratio:
        return True
    if len(r) >= 2 and f" {read} " in f" {cand} ":
        return True
    # ... or with its "The" left out ("The Bingo Long Traveling All-Stars" in "Music From The
    # Original Motion Picture Soundtrack Bingo Long Traveling All Stars")
    if len(r) >= 5 and f" {read.removeprefix('the ')} " in f" {cand} ":
        return True
    # five telling words or more, all of them in the record's credit and title: composers read
    # into the title ("Khachaturian: Masquerade Suite / Tchaikovsky: Francesca da Rimini")
    tell = r - _FILLER
    if len(tell) >= 5 and len(tell & k) >= 3 and tell <= set(_fold(c.text).split()):
        return True
    # three words or more read in order, with words skipped between them: a cover's
    # headline drops filler ("More Fabulous Fifties" is "More Songs Of The Fabulous Fifties")
    return len(read.split()) >= 3 and _in_order(read.split(), cand.split())


def _in_order(words: list[str], within: list[str]) -> bool:
    it = iter(within)
    return all(w in it for w in words)


_COMPILATION = {"various", "various artists", "unknown artist"}
_JOINERS = {"&", "and", "the", "with", "his", "her", "their"}
GIVEN_NAMES = frozenset(
    w for line in (Path(__file__).parent / "given_names.txt").read_text().splitlines()
    if not line.startswith("#") for w in line.split())
_GROUP_WORDS = {"artists", "stars", "various", "great", "greatest", "original", "cast",
                "hits", "favorites", "orchestras", "bands", "singers"}


def _person_name(read: str) -> bool:
    """Two to four plain words, none of them a word that names a group of performers."""
    words = read.split()
    return (2 <= len(words) <= 4 and all(w.isalpha() for w in words)
            and not _GROUP_WORDS & set(words))


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return catalog.normalize(s)


def stitched(read: str, artist: str, title: str) -> bool:
    """A credit made of two covers' words: it shares a surname with the artist read, each
    has a name the other lacks, and the credit's other words are what was read as the
    title. Two covers side by side give the model one cover's artist and the other's name
    as the title: "Roger Williams" / "John Gary" read off a Roger Williams LP beside John
    Gary's sleeve, credited "John Gary Williams". A misread first name with no such
    borrowing ("Carl Schmidt" for Earl Schmidt) still fits."""
    rw, aw = read.split(), artist.split()

    def lacks(ws: list[str], other: list[str]) -> list[str]:
        return [w for w in ws if w not in _JOINERS and len(w) >= 3
                and not any(fuzz.ratio(w, o) >= 85 for o in other)]

    mine, theirs = lacks(rw, aw), lacks(aw, rw)
    shared = [w for w in rw if w not in mine and w not in _JOINERS]
    # only over a shared surname: a shared first name is the act ("Steve & Eydie")
    if not mine or not theirs or not shared or any(w in GIVEN_NAMES for w in shared):
        return False
    tw = set(title.split())
    return all(any(fuzz.ratio(w, t) >= 85 for t in tw) for w in theirs)


def artist_fits(d: dict, c: catalog.Candidate, min_ratio: float, min_name_len: int = 5
                ) -> bool:
    """A pick must agree with the artist the model read, if it read one: otherwise "Lynn
    Anderson - The Ways To Love A Man" can be named as Vikki Carr's album of the same title.
    A compilation passes unless what was read looks like one performer's name ("Hugo
    Montenegro", "Harry Chapin"): "20 Great Artists" or a series name ("Hootenanny") passes."""
    read = _fold(str(d.get("artist") or ""))
    if not read or not min_ratio:
        return True
    artist = _fold(c.artist or "")
    if artist in _COMPILATION:
        return not _person_name(read) or read in _fold(c.title or "")
    rw, aw = read.split(), artist.split()
    # what read and credit share must be more than a first name: "RICHARD" (or "Richard
    # Roberts") against "The Richard Hewson Orchestra" is no match. A credit made of
    # first names only ("Steve & Eydie") is the exception: there the name is the act.
    shared = [w for w in rw if any(fuzz.ratio(w, a) >= 85 for a in aw)]
    first_names_only = all(w in GIVEN_NAMES or w in _JOINERS for w in aw)
    if shared and all(w in _GROUP_WORDS or w in _FILLER for w in shared) \
            and fuzz.ratio(read, artist) < 85:
        return False  # only "Orchestra" in common ("Tango Orchestra" / "Les Baxter & His Orchestra")
    if shared and all(w in GIVEN_NAMES for w in shared) and not first_names_only:
        # ... unless the whole name reads alike, a surname misread ("JOHNNY MADDUX")
        return fuzz.ratio(read, artist) >= min_ratio
    if fuzz.token_set_ratio(read, artist) >= min_ratio:
        return True
    # the model put the artist in the title field, or read the title as the artist
    if fuzz.token_set_ratio(read, _fold(c.text)) >= max(min_ratio, 90):
        return True
    # one distinctive name in common ("Peggy Gorme & Steve Lawrence" / "Steve & Eydie")
    # but not a shared surname under different first names ("Sandy Nelson" / "Ricky Nelson")
    if (len(rw) == 2 and len(aw) == 2 and fuzz.ratio(rw[1], aw[1]) >= 85
            and fuzz.ratio(rw[0], aw[0]) < 85):
        return False
    if stitched(read, artist, _fold(str(d.get("title") or ""))):
        return False
    names = [w for w in aw if len(w) >= min_name_len
             and (w not in GIVEN_NAMES or first_names_only)]
    return any(fuzz.ratio(w, n) >= 85 for w in rw if len(w) >= min_name_len
               for n in names)


def read_all(run_dir: Path, cfg: dict, transport: Transport | None = None) -> int:
    """Read every crop of a run (the extraction prompt) into the answer cache, so the
    model can work while OCR does; identify_run then finds the answers cached. A crop
    OCR names after all was read for nothing (a few per stack)."""
    try:
        preds = json.loads((run_dir / "predictions.json").read_text())
        client = Client(cfg, run_dir / "vlm_cache", transport)
        crops = [run_dir / p["crop"] for p in preds if p.get("crop")]
        with ThreadPoolExecutor(cfg.get("workers", 8)) as ex:
            list(ex.map(lambda c: client.ask(c, extract_prompt(cfg)), crops))
        client.save()
        return client.calls
    except Exception as e:  # noqa: BLE001 - only a head start: identify_run asks again
        print(f"vlm: early reads stopped ({e})", file=sys.stderr, flush=True)
        return 0


def identify_run(run_dir: Path, con: sqlite3.Connection, cfg: dict, entries: list[dict],
                 transport: Transport | None = None,
                 log: Callable[[str], None] | None = None) -> list[dict]:
    """Ask the model about every crop in `entries` (from ocr.identify_run) not yet named.

    Catalog search is not thread-safe on one connection, so model calls for extraction run
    in parallel first, then each crop is matched in turn (its verify call is cached or made
    then)."""
    log = log or (lambda s: print(s, file=sys.stderr, flush=True))
    client = Client(cfg, run_dir / "vlm_cache", transport)
    check = cfg.get("check_ocr", False)
    asked = [e for e in entries if e.get("crop") and (check or not e.get("method"))]
    t = time.time()
    with ThreadPoolExecutor(cfg.get("workers", 8)) as ex:
        for n, _ in enumerate(ex.map(lambda e: client.ask(run_dir / e["crop"],
                                                          extract_prompt(cfg)), asked), 1):
            if n % 10 == 0:
                log(f"vlm: {n}/{len(asked)}")
    if cfg.get("label_catno"):  # the labels alone, cut out and turned, read side by side
        jobs = [(p, LABEL_CATNO_PROMPT) for e in asked
                for p in labelcrop.crops(run_dir, e["crop"],
                                         fill_hole=cfg.get("fill_hole", False))]
        with ThreadPoolExecutor(cfg.get("workers", 8)) as ex:
            list(ex.map(lambda a: client.ask(*a), jobs))
    client.save()
    if check:  # an OCR name whose title disagrees with what the model reads is dropped
        for e in asked:
            if e.get("method") != "ocr":
                continue
            d = read_crop(client, run_dir / e["crop"], cfg)
            named = catalog.Candidate("", 0, e.get("artist"), e.get("title"), None, 0.0)
            held = []
            if cfg.get("label_catno") and readable(d):
                v = vote_catno(con, d, label_reads(client, run_dir, e["crop"], cfg), cfg)
                n = str(v.get("catalog_number") or "")
                held = catalog.by_catno(con, n, str(v.get("label") or ""),
                                        cfg["search_candidates"], cfg.get("label_ratio", 70),
                                        cfg.get("catno_prefixes", ())) if n else []
            # the label's number is on another record than the one OCR named: ask again
            other = bool(held) and not any(same_song(h, named) for h in held)
            if readable(d) and (other or not title_fits(d, named,
                                                        cfg.get("min_title_ratio", 0))):
                if cfg.get("spelled_alike") and not other and spelled_alike(
                        d, named.artist, named.title):
                    continue
                e["ocr_overruled"] = named.text
                e["overruled"] = {k: e.get(k) for k in (
                    "artist", "title", "year", "master_id", "release_id") if e.get(k)}
                for k in ("artist", "title", "year", "method", "master_id", "release_id"):
                    e.pop(k, None)
    todo = [e for e in entries if e.get("crop") and not e.get("method")]
    ocr_lines = ocr._load_cache(run_dir / ocr.CACHE_NAME)
    if hasattr(con, "prefetch"):  # this step's catalog searches, side by side
        reads = [read_crop(client, run_dir / e["crop"], cfg) for e in todo]
        con.prefetch((q for d in reads if readable(d) for q in search_queries(d)),
                     cfg["search_candidates"], cfg["fts_candidates"],
                     cfg.get("retitle_ratio", 90), cfg.get("search_workers", 8))
    # Verify prompts depend on catalog searches: build them, then call in parallel.
    prompts = []
    for e in todo:
        d = read_crop(client, run_dir / e["crop"], cfg)
        d = vote_catno(con, d, label_reads(client, run_dir, e["crop"], cfg), cfg)
        cands = candidates_for(con, d, e.get("candidates", []), cfg) if readable(d) else []
        if cands and not flipped(d, ocr_lines.get(e["crop"], []), cands, cfg):
            prompts.append((run_dir / e["crop"], verify_prompt(cands, cfg)))
    with ThreadPoolExecutor(cfg.get("workers", 8)) as ex:
        list(ex.map(lambda a: client.ask(*a), prompts))
    client.save()
    for e in todo:
        name_crop(client, con, run_dir / e["crop"], e, cfg, ocr_lines.get(e["crop"]))
    dt = time.time() - t
    log(f"vlm: {len(todo)} crops, {client.calls} model calls in {dt:.1f}s"
        + (f" ({dt / len(todo):.2f}s per crop)" if todo else ""))
    return entries
