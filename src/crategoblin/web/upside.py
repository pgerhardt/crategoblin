"""The pressing check in the lists (docs/pressing-check.md): opportunity x confidence.

- pressing unknown, high opportunity ("investigate"): no headline price and no tier
  colour; both editions named with equal weight ("1974 original $222 / 2014 reissue $11
  sold-based"); ranks by the sought-after edition's sold-based value; clears the Value bar
  when that would. The owner settles it on the record by the edition's choice ("Audio
  House AHSPL 113L74"), or holds it ("Hold": look at it again).
- pressing unknown, low opportunity ("approx"): one approximate price when the album's
  copies range widely ("~$15–$20", "multiple pressings").
- confirmed: its price, as any record.
A price resting on one asking listing (a thin market) ranks below backed prices.
"""
from __future__ import annotations

import re

from markupsafe import Markup

from crategoblin.price.rank import money, tier
from crategoblin.web import market

YEAR = re.compile(r"\b(1[89]\d\d|20\d\d)\b")
HOLD = "held"         # "Hold": I need to look at the record again (the Held list)
LEGACY_HOLD = "hold"  # the old "Can't tell yet": read as unanswered (pmg, 2026-12-14)
LEGACY = ("up", "common")  # rulings stored before editions: the sought-after / common one
THIN_RANK = 1e6            # thin rows rank below every backed price


def open_check(r: dict) -> bool:
    """A Check pressing the owner has not settled, on a sure name."""
    return bool(r.get("check_pressing") and not r.get("check") and r.get("editions"))


def year(r: dict) -> int | None:
    if r.get("upside_year"):
        return int(r["upside_year"])
    m = YEAR.search(r.get("upside_if") or "")
    return int(m.group(1)) if m else None


def edition_price(e: dict) -> str:
    """'$222' (sold-based) or '$200 asking' or 'no price'."""
    if e.get("sold") is not None:
        return money(e["sold"])
    if e.get("ask") is not None:
        return f"{money(e['ask'])} asking"
    return "no price"


def line(r: dict) -> str:
    """'1974 original $222 / 2014 reissue $11 · sold-based VG'."""
    eds = r.get("editions") or []
    s = " / ".join(f"{e['name']} {edition_price(e)}" for e in eds)
    if any(e.get("sold") is not None for e in eds):
        s += f" · sold-based {eds[0].get('grade') or ''}".rstrip()
    return s


def short_names(r: dict) -> list[str]:
    """The editions named as briefly as tells them apart: "original" / "reissue", else their
    full names ("1965 Chess" / "1965 Cadet"), or what their buttons say when those are one."""
    eds = r.get("editions") or []
    names = [str(e.get("name") or "") for e in eds]
    if len(set(names)) < len(names):
        return [str(x) for _, x in choices(r)][:len(eds)]
    last = [n.split()[-1] if n.split() else "" for n in names]
    return last if set(last) <= {"original", "reissue"} and len(set(last)) == len(last) else names


def headline(r: dict) -> str:
    """A record's price on one line with its pressing state: "$222 · 1974 original" once the
    owner said which, "Check pressing · $222 original / $11 reissue" while it is open."""
    if r.get("pressing_name"):
        return f"{market.short(r)} · {r['pressing_name']}"
    if r.get("pstate") == "investigate":
        said = " / ".join(f"{edition_price(e)} {n}" for e, n in zip(r["editions"], short_names(r)))
        return f"Check pressing · {said}"
    return r.get("approx") or ("Value unknown" if r.get("value") is None else market.short(r))


def headline_html(r: dict) -> Markup:
    """The headline as a price span: its tier's colour, or the plain style of an open check,
    an unknown value or a thin market."""
    plain = r.get("pending") or r.get("thin") or r.get("value") is None or \
        r.get("pstate") == "investigate"
    if plain and not r.get("pressing_name") and r.get("pstate") != "investigate":
        return market.price_html(r)
    cls = "pcheck" if plain else f"t-{r.get('tier') or 'none'}"
    return Markup('<span class="price {}">{}</span>').format(cls, headline(r))


def unshown(recs: list[dict], rulings: dict[str, str], rkey) -> list[str]:
    """The records whose stored pressing answer is not what their row shows: none, ever
    (the smoke test asks). A name corrected later, or a pressing named by Fix match,
    has overtaken the answer."""
    out = []
    for r in recs:
        got = rulings.get(rkey(r))
        if not got or got == LEGACY_HOLD or r.get("renamed") or r.get("fixed_url"):
            continue
        shown = r.get("held") if got == HOLD else r.get("pressing_ruled") == got and (
            not r.get("check_pressing") and r.get("pstate") != "investigate")
        if not shown:
            out.append(f"{rkey(r)} {r.get('title')}: {got}")
    return out


def choices(r: dict) -> list[tuple[str, str]]:
    """The taps that settle it: (edition id, what to look for), then Hold."""
    out = [(str(e["id"]), e["choice"]) for e in r.get("editions") or [] if e.get("choice")]
    from crategoblin.web.words import W
    return out + [(HOLD, W["hold"])]


def options(r: dict) -> list[dict]:
    """The pressing choices on a Review card: what to tap (the edition's choice), its name,
    and a few words on how to tell it from the other, from what differs in the data
    (label, catalog number, year, country)."""
    eds = [e for e in r.get("editions") or [] if e.get("choice")]
    out = []
    for e in eds:
        others = [o for o in eds if o is not e]
        o = others[0] if others else {}
        tell = []
        said = str(e["choice"]).lower()  # label and catalog number are on the button already
        if e.get("label") and str(e["label"]).lower() not in said \
                and str(e["label"]).lower() != str(o.get("label") or "").lower():
            tell.append(f"label says {e['label']}")
        if e.get("catno") and str(e["catno"]).lower() not in said \
                and str(e["catno"]).lower() != str(o.get("catno") or "").lower():
            tell.append(f"catalog no. {e['catno']}")
        if e.get("year") and e.get("year") != o.get("year"):
            tell.append(str(e["year"]))
        if e.get("country") and e.get("country") != o.get("country"):
            tell.append(str(e["country"]))
        out.append({"id": str(e["id"]), "choice": e["choice"], "name": e.get("name") or e["choice"],
                    "tell": ", ".join(tell)})
    return out


def floor(tiers: dict | None, min_tier: str) -> float:
    return float((tiers or {}).get(min_tier, 10))


def _band(v: float, tiers: dict | None) -> int:
    """How many tier floors a price clears (editions in one band show one price)."""
    return sum(float(f) <= v for f in (tiers or {}).values()
               if isinstance(f, (int, float)))


def annotate(recs: list[dict], cfg: dict | None, tiers: dict | None, min_tier: str) -> list[dict]:
    """Mark each row's pressing state (`pstate`), `rank_value`, and for an open check
    `upside_line` and `upside_clears` (the sought-after edition is at or above min_tier's
    floor). Idempotent."""
    cfg = cfg or {}
    spread = float(cfg.get("approx_spread", 0.3))
    bar = floor(tiers, min_tier)
    for r in recs:
        v = r.get("value")
        r["rank_value"] = (v or 0) - (THIN_RANK if r.get("thin") else 0)
        if open_check(r):
            r["pstate"] = "investigate"
            up = r.get("value_upside")
            r["upside_line"] = line(r)
            r["rank_value"] = float(up or v or 0)
            r["upside_clears"] = up is not None and float(up) >= bar
            if r.get("tier"):
                r["tier_common"], r["tier"] = r["tier"], ""  # no tier colour until known
            continue
        hi = r.get("value_high")
        if (r.get("kind") == "master" and not r.get("pressing_ids") and not r.get("thin")
                and v is not None and hi and money(hi) != money(v) and hi > v * (1 + spread)
                and _band(v, tiers) != _band(hi, tiers)):  # one tier: one price
            r["pstate"] = "approx"
            r["approx"] = f"~{money(v)}–{money(hi).removeprefix('$')}"
            r["upside_line"] = "multiple pressings"
        elif v is None and r.get("kind") != "read":
            r["pstate"] = "unknown"
        else:
            r["pstate"] = "confirmed" if r.get("pressing_ids") else "price"
    return recs


def _edition(r: dict, got: str) -> dict | None:
    eds = r.get("editions") or []
    if got in LEGACY:
        return next((e for e in eds if e.get("role") == got), None)
    return next((e for e in eds if str(e.get("id")) == got), None)


def rule(recs: list[dict], rulings: dict[str, str], rkey, tiers: dict | None,
         thin_n: int = 1) -> list[dict]:
    """Apply the owner's pressing rulings ({rkey: edition id | 'up' | 'common' | 'hold'}):
    a chosen edition confirms that release (its price, from sales when there is a
    sold-based figure, and its link); Hold keeps the check open, marked held."""
    for r in recs:
        got = rulings.get(rkey(r))
        if not got or got == LEGACY_HOLD or r.get("renamed"):
            continue
        if not r.get("check_pressing"):
            # pricing again can close a check the owner already answered (White Nights,
            # IMG_5962 1:00, 2026-12-18): the release they picked stays theirs, shown as such
            if got.isdigit() and r.get("kind") == "master" and not r.get("fixed_url"):
                was = (r.get("pressing_ids") or [None])[0]
                r["pressing_ruled"], r["pressing_ids"] = got, [got]
                r["pressing"] = "you picked this pressing"
                r["pressing_name"] = r.get("pressing_name") or "the pressing you picked"
                if was and str(was) != got:  # another pressing's price: no longer this one's
                    r["source"] = (r.get("source") or "") + " (priced before your pick)"
            continue
        if got == HOLD:
            r["held"] = True
            continue
        e = _edition(r, got)
        if e is None:
            continue
        r["check_pressing"] = False
        r["pressing_ruled"] = got
        r["pressing_ids"] = [str(e["id"])]
        r["pressing"] = f"you said it's the {e['name']}"
        r["pressing_name"] = str(e["name"])
        r["pressing_choice"] = str(e.get("choice") or "")
        for k in ("thin", "tier_if_sold", "trust", "tier_common", "hint"):  # the common price's
            r.pop(k, None)
        r["flip"] = False  # never FLIP on a pressing's price alone
        if e.get("sold") is not None:
            r["value"] = float(e["sold"])
            r["source"] = f"sold-based {e.get('grade') or ''} price of the {e['name']} (Discogs suggestion)"
            r["price_for_sale"] = e.get("for_sale")
            # not one seller's asking price: the few copies for sale are said beside it
            r["sold_based"] = e.get("grade") or "VG"
            r["asking"] = e.get("ask")
        elif e.get("ask") is not None:
            r["value"] = float(e["ask"])
            n = e.get("for_sale")
            r["source"] = f"lowest asking price of the {e['name']}" + (f" ({n} for sale)" if n is not None else "")
            r["price_for_sale"] = n
            market.annotate([r], thin_n)  # one copy for sale: "1 copy at $200"
        if r.get("value") is not None and tiers and not r.get("thin"):
            r["tier"] = tier(r["value"], tiers)
        r["value_upside"] = None
    return recs
