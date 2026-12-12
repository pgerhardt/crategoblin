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
import hashlib
import io
import json
import re
import sqlite3
import sys
import time
import unicodedata
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from rapidfuzz import fuzz

from crategoblin.identify import catalog, ocr

# (messages, cfg) -> the assistant's reply text
Transport = Callable[[list[dict], dict], str]

EXTRACT_PROMPT = """This photo shows a vinyl record being flipped through in a crate. Read the \
front cover of the record nearest the camera. Reply with JSON only, no prose:
{"is_record": true/false, "artist": "...", "title": "...", "label": "...", \
"catalog_number": "...", "other_text": "..."}
Use "" for anything you cannot read. Only report text that is printed on that cover; \
"is_record" is false if no record cover is visible."""

VERIFY_PROMPT = """This photo shows the front cover of a vinyl record. Which of these \
catalog entries is this record?
{choices}
Reply with JSON only: {{"choice": N}} with the number of the matching entry, or \
{{"choice": "none"}} if none of them is this record. The artist and title must both fit."""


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
    """Model calls with an on-disk cache keyed by crop, model and prompt."""

    def __init__(self, cfg: dict, cache_dir: Path, transport: Transport | None = None):
        self.cfg, self.transport = cfg, transport or http_transport
        slug = re.sub(r"\W+", "_", cfg["model"]).strip("_")
        cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_path = cache_dir / f"{slug}.json"
        self.cache: dict[str, str] = (json.loads(self.cache_path.read_text())
                                      if self.cache_path.exists() else {})
        self.calls = 0
        self.seconds = 0.0

    def ask(self, crop: Path, prompt: str) -> str:
        key = f"{crop.name}:{hashlib.sha1(prompt.encode()).hexdigest()[:12]}"
        if key not in self.cache:
            url = image_data_url(crop, self.cfg.get("image_long_side", 768))
            messages = [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": url}},
                {"type": "text", "text": prompt}]}]
            t = time.time()
            self.cache[key] = self.transport(messages, self.cfg)
            self.seconds += time.time() - t
            self.calls += 1
        return self.cache[key]

    def save(self) -> None:
        self.cache_path.write_text(json.dumps(self.cache, indent=0))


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


def candidates_for(con: sqlite3.Connection, d: dict, ocr_cands: list[dict], cfg: dict
                   ) -> list[catalog.Candidate]:
    """Distinct catalog records for the model's reading, topped up with OCR's candidates.

    Searches with artist + title and with the title alone (covers often omit the artist),
    then ranks everything by how well it explains the title and artist read
    (ocr.ocr_score), so "Billy Billy" cannot outrank "Billy Daniels - A Swingin' Affair".
    """
    found: list[catalog.Candidate] = []
    queries = dict.fromkeys(q for q in (extraction_query(d), str(d.get("title") or "").strip())
                            if q)
    for q in queries:
        found += catalog.search(con, q, cfg["search_candidates"], cfg["fts_candidates"])
    for c in ocr_cands:
        found.append(catalog.Candidate(c["kind"], c["id"], c.get("artist"), c.get("title"),
                                       c.get("year"), 0.0))
    lines = read_lines(d)
    head = 2 if d.get("artist") and d.get("title") else 1
    for c in found:
        c.score = ocr.ocr_score(lines, c.text, head_lines=head) if lines else 0.0
    found.sort(key=lambda c: -c.score)
    seen, out = set(), []
    for c in found:
        k = catalog.normalize(c.text)
        if k and k not in seen and c.score >= cfg.get("min_candidate_score", 0):
            seen.add(k)
            out.append(c)
        if len(out) >= cfg["verify_candidates"]:
            break
    return out


def verify_prompt(cands: list[catalog.Candidate]) -> str:
    lines = [f"{i}. {c.artist or '?'} - {c.title or '?'}" + (f" ({c.year})" if c.year else "")
             for i, c in enumerate(cands, 1)]
    return VERIFY_PROMPT.format(choices="\n".join(lines))


def pick(reply: str, n: int) -> int | None:
    """0-based index of the chosen candidate, or None."""
    choice = parse_json(reply).get("choice")
    try:
        i = int(choice)
    except (TypeError, ValueError):
        return None
    return i - 1 if 1 <= i <= n else None


def name_crop(client: Client, con: sqlite3.Connection, crop: Path, entry: dict, cfg: dict
              ) -> None:
    """Fill in entry from the model, if it settles the crop."""
    d = parse_json(client.ask(crop, EXTRACT_PROMPT))
    entry["vlm_read"] = {k: d.get(k) for k in ("is_record", "artist", "title", "label",
                                               "catalog_number", "other_text")}
    if not readable(d):
        return
    cands = candidates_for(con, d, entry.get("candidates", []), cfg)
    if not cands:
        return
    i = pick(client.ask(crop, verify_prompt(cands)), len(cands))
    entry["vlm_candidates"] = [c.text for c in cands]
    if i is None:
        return
    if not title_fits(d, cands[i], cfg.get("min_title_ratio", 0)):
        entry["vlm_rejected"] = cands[i].text
        return
    if not artist_fits(d, cands[i], cfg.get("min_artist_ratio", 0),
                       cfg.get("min_artist_name_len", 5)):
        entry["vlm_rejected"] = cands[i].text
        return
    ocr.name_entry(entry, cands[i], "vlm")


def readable(d: dict) -> bool:
    """The model saw a record and read an artist or a title."""
    return d.get("is_record") is not False and bool(extraction_query(d))


def title_fits(d: dict, c: catalog.Candidate, min_ratio: float) -> bool:
    """A pick must agree with the title the model read, if it read one: small models
    sometimes pick another album by the same artist when the right one is not listed."""
    title = str(d.get("title") or "").strip()
    if not title or not min_ratio:
        return True
    return fuzz.token_set_ratio(catalog.normalize(title),
                                catalog.normalize(c.title or "")) >= min_ratio


_COMPILATION = {"various", "various artists", "unknown artist"}


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return catalog.normalize(s)


def artist_fits(d: dict, c: catalog.Candidate, min_ratio: float, min_name_len: int = 5
                ) -> bool:
    """A pick must agree with the artist the model read, if it read one, unless the pick is
    a compilation: otherwise "Lynn Anderson - The Ways To Love A Man" can be named as Vikki
    Carr's album of the same title."""
    read = _fold(str(d.get("artist") or ""))
    if not read or not min_ratio:
        return True
    artist = _fold(c.artist or "")
    if artist in _COMPILATION or fuzz.token_set_ratio(read, artist) >= min_ratio:
        return True
    # the model put the artist in the title field, or read the title as the artist
    if fuzz.token_set_ratio(read, _fold(c.text)) >= max(min_ratio, 90):
        return True
    # one distinctive name in common ("Peggy Gorme & Steve Lawrence" / "Steve & Eydie")
    names = [w for w in artist.split() if len(w) >= min_name_len]
    return any(fuzz.ratio(w, n) >= 85 for w in read.split() if len(w) >= min_name_len
               for n in names)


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
        list(ex.map(lambda e: client.ask(run_dir / e["crop"], EXTRACT_PROMPT), asked))
    client.save()
    if check:  # an OCR name whose title disagrees with what the model reads is dropped
        for e in asked:
            if e.get("method") != "ocr":
                continue
            d = parse_json(client.ask(run_dir / e["crop"], EXTRACT_PROMPT))
            named = catalog.Candidate("", 0, e.get("artist"), e.get("title"), None, 0.0)
            if readable(d) and not title_fits(d, named, cfg.get("min_title_ratio", 0)):
                e["ocr_overruled"] = named.text
                for k in ("artist", "title", "year", "method", "master_id", "release_id"):
                    e.pop(k, None)
    todo = [e for e in entries if e.get("crop") and not e.get("method")]
    # Verify prompts depend on catalog searches: build them, then call in parallel.
    prompts = []
    for e in todo:
        d = parse_json(client.ask(run_dir / e["crop"], EXTRACT_PROMPT))
        cands = candidates_for(con, d, e.get("candidates", []), cfg) if readable(d) else []
        if cands:
            prompts.append((run_dir / e["crop"], verify_prompt(cands)))
    with ThreadPoolExecutor(cfg.get("workers", 8)) as ex:
        list(ex.map(lambda a: client.ask(*a), prompts))
    client.save()
    for e in todo:
        name_crop(client, con, run_dir / e["crop"], e, cfg)
    dt = time.time() - t
    log(f"vlm: {len(todo)} crops, {client.calls} model calls in {dt:.1f}s"
        + (f" ({dt / len(todo):.2f}s per crop)" if todo else ""))
    return entries
