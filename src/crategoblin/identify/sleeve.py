"""Loose or sleeved: how a 45 sits in the bin (pmg, 2026-12-13: "45's for whatever reason
are frequently loose"). The local model answers per named record from its crop: a picture
sleeve, a plain or company sleeve, or loose. Kept in the results data (pricing may use it
later) and shown as a quiet word in a record's details, never as a badge.

Hand-checked 2026-12-13 on 36 named crops of the keyed 45s stacks (IMG_5964/5966/5967):
35 right (97%): 32 of 32 loose, 2 of 2 picture sleeves; the one company sleeve (Coral
"Golden Hits") was called a picture sleeve. Few sleeved 45s in that sample: see
docs/notes-2026-12-13.md (G).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from crategoblin.identify.vlm import Client, Transport, parse_json

PROMPT = ("This photo shows a 7-inch 45 rpm record at a thrift store. Is the record in the front "
          "(a) in a picture sleeve: a printed paper sleeve with artwork, photo or the artist's name "
          "printed on it, (b) in a plain or company sleeve: a paper sleeve with a die-cut hole, plain "
          "or with only the record company's logo, or (c) loose: the bare vinyl disc with no sleeve? "
          'Answer as JSON: {"sleeve": "picture" | "plain" | "loose"}')
WORDS = {"picture": "picture sleeve", "plain": "plain or company sleeve", "loose": "loose"}


def answer(client: Client, crop: Path) -> str:
    """'picture sleeve', 'plain or company sleeve', 'loose', or '' (no clear answer)."""
    return WORDS.get(str(parse_json(client.ask(crop, PROMPT)).get("sleeve") or "").lower(), "")


def mark(run_dir: Path, entries: list[dict], cfg: dict,
         transport: Transport | None = None) -> int:
    """Set e["sleeve"] on every named entry with a crop (cached model calls, in parallel).
    Returns how many got an answer."""
    client = Client(cfg, run_dir / "vlm_cache", transport)
    todo = [e for e in entries if e.get("crop") and e.get("method")
            and (run_dir / e["crop"]).exists()]
    with ThreadPoolExecutor(cfg.get("workers", 8)) as ex:
        words = list(ex.map(lambda e: answer(client, run_dir / e["crop"]), todo))
    for e, w in zip(todo, words, strict=True):
        if w:
            e["sleeve"] = w
    return sum(bool(w) for w in words)
