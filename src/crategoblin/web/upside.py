"""Check pressing rows in the lists: the common price and the upside, side by side.

A record the pressing check flagged keeps the common copies' price as its value (and its
tier colour), but the list shows the dearer pressing too ("or $200 if 1974 original";
"up to $200 ... · 1 listed" when that price rests on one copy for sale), ranks by a
blend of the two ([pressing] upside_rank_weight), and clears the Value bar when the
upside alone would. The owner can settle it on the record ("It's the original" / "It's
the reissue"): the row then shows that pressing's price and links to it.
"""
from __future__ import annotations

import re

from crategoblin.price.rank import money, tier
from crategoblin.web import market

YEAR = re.compile(r"\b(1[89]\d\d|20\d\d)\b")
LISTED = re.compile(r"(\d+) for sale")
RULINGS = ("up", "common")  # "It's the original" (the upside pressing), "It's the reissue"


def open_check(r: dict) -> bool:
    """A Check pressing the owner has not settled, with an upside price to show."""
    return bool(r.get("check_pressing") and not r.get("check") and r.get("value_upside"))


def year(r: dict) -> int | None:
    if r.get("upside_year"):
        return int(r["upside_year"])
    m = YEAR.search(r.get("upside_if") or "")
    return int(m.group(1)) if m else None


def listed(r: dict) -> int | None:
    if r.get("upside_listed") is not None:
        return int(r["upside_listed"])
    m = LISTED.search(r.get("upside_if") or "")
    return int(m.group(1)) if m else None


def words(r: dict) -> str:
    """'if 1974 original' (a scarce original), else the check's own ('if 1973 Stax')."""
    w = r.get("upside_if") or ""
    if w.startswith("original"):
        y = year(r)
        return f"if {y} original" if y else "if original"
    return w


def line(r: dict) -> str:
    """The row's second price: 'or $200 if 1974 original', or with one copy for sale
    'up to $200 if 1974 original · 1 listed'."""
    up = money(r.get("value_upside"))
    if listed(r) == 1:
        return f"up to {up} {words(r)} · 1 listed"
    return f"or {up} {words(r)}"


def floor(tiers: dict | None, min_tier: str) -> float:
    return float((tiers or {}).get(min_tier, 10))


def annotate(recs: list[dict], cfg: dict | None, tiers: dict | None, min_tier: str) -> list[dict]:
    """Mark each open Check pressing row: `upside_line`, `rank_value` (the common price
    plus a share of the upside, a smaller share when one copy is for sale) and
    `upside_clears` (the upside is at or above min_tier's floor). Others rank by value."""
    cfg = cfg or {}
    w, w1 = float(cfg.get("upside_rank_weight", 0.25)), float(cfg.get("upside_rank_weight_one", 0.1))
    bar = floor(tiers, min_tier)
    for r in recs:
        r["rank_value"] = r.get("value") or 0
        if not open_check(r):
            continue
        up = float(r["value_upside"])
        r["upside_line"] = line(r)
        r["rank_value"] = (r.get("value") or 0) + (w1 if listed(r) == 1 else w) * up
        r["upside_clears"] = up >= bar
    return recs


def rule(recs: list[dict], rulings: dict[str, str], rkey, tiers: dict | None,
         thin_n: int = 1) -> list[dict]:
    """Apply the owner's pressing rulings ({rkey: 'up' | 'common'}): the record is no
    longer a check; its price and link are the pressing named. The original's price from
    `thin_n` or fewer copies for sale reads as a thin market."""
    for r in recs:
        got = rulings.get(rkey(r))
        if got not in RULINGS or not r.get("check_pressing") or r.get("renamed"):
            continue
        r["check_pressing"] = False
        r["pressing_ruled"] = got
        if got == "up":
            y = year(r)
            if r.get("value_upside"):
                r["value"] = float(r["value_upside"])
                r["tier"] = tier(r["value"], tiers) if tiers else r.get("tier_if_sold") or r.get("tier")
            n = listed(r)
            for k in ("thin", "tier_if_sold", "trust"):  # the common price's market
                r.pop(k, None)
            r["price_for_sale"] = n
            market.annotate([r], thin_n)  # one copy for sale: "1 copy at $200"
            r["flip"] = False  # never FLIP on a pressing's asking price alone
            if r.get("upside_id"):
                r["pressing_ids"] = [str(r["upside_id"])]
            r["pressing"] = f"you said it's the {y or ''} original".replace("  ", " ")
            r["source"] = (f"lowest asking price of the {y} original" if y else
                           "lowest asking price of the dearer pressing") + (
                               f" ({n} for sale)" if n is not None else "")
        else:
            if r.get("common_id"):
                r["pressing_ids"] = [str(r["common_id"])]
            r["pressing"] = "you said it's the reissue" if r.get("reissue_note") else \
                "you said it's a common pressing"
        r["value_upside"] = None
    return recs
