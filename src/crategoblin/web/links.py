"""Where a record's claims can be checked: its Discogs page, and the page its price comes
from (pmg, 2026-12-16: "can you link me to the discogs or pertinent link to confirm" and "It
says one listed for $50 but I can't click that"). Links only: nothing is fetched."""
from __future__ import annotations

import re
from urllib.parse import urlencode

SITE = "https://www.discogs.com"


def search(r: dict) -> str:
    return f"{SITE}/search/?" + urlencode(
        {"q": f"{r.get('artist') or ''} {r.get('title') or ''}".strip(), "type": "all"})


def release_of(r: dict) -> str:
    """The one pressing this row is about, or '' (the album only)."""
    m = re.search(r"/release/(\d+)", r.get("fixed_url") or "")
    if m:
        return m.group(1)
    if r.get("renamed"):
        return ""
    if r.get("kind") == "release":
        return str(r.get("id"))
    ids = r.get("pressing_ids") or []
    # one pressing, or a catalog number several share (repressings): the most-owned of
    # them, first in the list (a label alone narrows too little to name one)
    return str(ids[0]) if len(ids) == 1 or (ids and "catalog number" in (r.get("pressing") or "")) else ""


def for_sale(r: dict, job=None) -> str:
    """The copies for sale: of its pressing when that is known, else of the album,
    narrowed to the crate's format."""
    if r.get("renamed") and not r.get("fixed_url"):  # the owner's name only
        return search(r)
    rel = release_of(r)
    if rel:
        return f"{SITE}/sell/release/{rel}"
    if r.get("fixed_url"):
        return r["fixed_url"]
    return f"{SITE}/sell/list?" + urlencode({
        "master_id": r.get("id"), "format": "Vinyl",
        "format_desc": '7"' if job is not None and getattr(job, "kind", "") == "45" else "LP"})


def page(r: dict) -> tuple[str, str]:
    """(address, words) of the record's own Discogs page; ('', '') with no name."""
    if not (r.get("title") or r.get("artist")) or r.get("wrong_only"):
        return "", ""
    rel = release_of(r)
    if rel:
        return f"{SITE}/release/{rel}", "This pressing on Discogs"
    m = re.search(r"master(?:_id=|/)(\d+)", r.get("fixed_url") or "")
    if m:
        return f"{SITE}/master/{m.group(1)}", "The album on Discogs"
    if r.get("kind") == "master" and not r.get("renamed"):
        return f"{SITE}/master/{r.get('id')}", "The album on Discogs"
    return search(r), "Search Discogs"


def price(r: dict, job=None) -> tuple[str, str]:
    """(address, words) of where the price comes from; ('', '') when there is no price."""
    if r.get("value") is None or r.get("pstate") == "investigate" or r.get("wrong_only"):
        return "", ""
    rel = release_of(r)
    if r.get("sold_based"):
        return for_sale(r, job), f"Price: Discogs' suggestion for {r['sold_based']}. Copies for sale"
    said = str(r.get("source") or "")
    if said.startswith("median"):
        return for_sale(r, job), "Price: middle of the asking prices"
    if not rel and ("most-owned" in said or "main pressing" in said):
        return for_sale(r, job), "Price: cheapest of its common pressings"
    n = r.get("price_for_sale") or 0
    return for_sale(r, job), (
        "Price: the 1 copy for sale" if n == 1 else
        f"Price: cheapest of {n:,} for sale" if n else "Price: cheapest for sale")


def editions(r: dict) -> list[tuple[str, str]]:
    """An open pressing question: (address, name) of each pressing it is between."""
    return [(f"{SITE}/release/{e['id']}", str(e.get("choice") or e.get("name") or e["id"]))
            for e in r.get("editions") or [] if e.get("id")] if r.get("check_pressing") else []
