"""Thin markets: a price that rests on one listing (or fails price trust) is shown as what
it is, "1 copy at $50", with a "thin market" note, never as a price figure; such a record
is never a FLIP and never sets off a money-tier alert. Want-list hits still alert."""
from __future__ import annotations

from markupsafe import Markup, escape

from crategoblin.price.pressing import OTHER, other_price
from crategoblin.price.rank import money


def thin(r: dict, listings: int = 1, few: int = 0) -> bool:
    """The price rests on `listings` copies or fewer, on a catalog entry that at most `few`
    people own and as few want, or the ranker judged it low trust."""
    if r.get("value") is None or r.get("sold_based") or (
            r.get("rough") and not r.get("provisional")):
        return False  # sold_based: Discogs' suggestion for the pressing the owner named
    n = r.get("price_for_sale")
    if few and r.get("price_have") is not None and r["price_have"] <= few and (
            r.get("want") or 0) <= few:
        return True
    return r.get("trust") == "low" or (n is not None and 0 < n <= listings)


def annotate(recs: list[dict], listings: int = 1, few: int = 0) -> list[dict]:
    """Mark thin-market records (in place) and take FLIP and the money tier away from them:
    one asking price does not make a record "mythic" (pmg's review, 2026-12-13)."""
    for r in recs:
        if thin(r, listings, few) and not r.get("thin"):
            r["thin"] = True
            r["flip"] = False
            if r.get("tier"):
                r["tier_if_sold"], r["tier"] = r["tier"], ""
    return recs


def own_pressing(recs: list[dict]) -> list[dict]:
    """Rows priced before pressing.other_price existed: the same correction (in place). The
    doubt that rested on that price goes with it."""
    for r in recs:
        new = other_price(r)
        if new:
            r.update(new)
            r["why"] = [w for w in r.get("why") or [] if "one listing" not in w]
            r["check"] = bool(r["why"])
    return recs


def none_for_sale(r: dict) -> bool:
    return r.get("value") is None and str(r.get("source") or "").startswith(OTHER)


def short(r: dict) -> str:
    """The list row's price: "$24", or "1 copy at $50" / "2 copies from $40"."""
    if not r.get("thin"):
        return money(r.get("value"))
    n = r.get("price_for_sale") or 1
    return f"1 copy at {money(r['value'])}" if n == 1 else f"{n} copies from {money(r['value'])}"


def long(r: dict) -> str:
    """The details' price: "1 copy listed at $50 · thin market (little sales data)"."""
    if r.get("pstate") == "investigate":
        return "Check pressing"
    if r.get("approx"):
        return f"{r['approx']} · multiple pressings"
    if none_for_sale(r):
        return str(r["source"])[:1].upper() + str(r["source"])[1:]
    if r.get("value") is None and r.get("kind") != "read":
        return "Value unknown"
    if r.get("sold_based"):
        n = r.get("price_for_sale") or 0
        few = " (thin market)" if n <= 2 else ""
        sale = (f"{n} for sale, from {money(r['asking'])}" if n and r.get("asking") is not None
                else "none for sale")
        return (f"{money(r['value'])} · Discogs' suggested {r['sold_based']} price, not a sale · "
                f"{sale}{few}")
    if not r.get("thin"):
        return money(r.get("value"))
    n = r.get("price_for_sale") or 1
    said = (f"1 copy listed at {money(r['value'])}" if n == 1
            else f"{n} copies listed, from {money(r['value'])}")
    return f"{said} · thin market (little sales data)"


def quick(r: dict) -> str:
    """A live record's price as the phone prints it: "~" a quick first one, "checking…" when
    that could make a find (most of those come down: the number would mislead)."""
    if r.get("provisional") == "look":
        return "checking…"
    return ("~" if r.get("provisional") and r.get("value") else "") + money(r.get("value"))


def price_html(r: dict) -> Markup:
    """The list row's price span: a thin market drops the tier colour and says so."""
    if r.get("pending"):  # named, price still being looked up (a crate being priced)
        return Markup('<span class="price unknown pending">pricing…</span>')
    if r.get("provisional") == "look":  # may be a find: its full price comes next
        return Markup('<span class="price unknown pending">checking…</span>')
    if r.get("pstate") == "investigate":
        return Markup('<span class="price pcheck">Check pressing</span>')
    if r.get("approx"):
        return Markup(f'<span class="price t-{escape(r.get("tier") or "none")}">'
                      f'{escape(r["approx"])}</span>')
    if none_for_sale(r):
        return Markup('<span class="price unknown">None for sale</span>')
    if r.get("value") is None and r.get("kind") != "read":
        return Markup('<span class="price unknown">Value unknown</span>')
    if r.get("provisional") and not r.get("thin"):  # a live crate's quick first price
        return Markup(f'<span class="price unknown">~{escape(money(r["value"]))}</span>')
    if not r.get("thin"):
        return Markup(f'<span class="price t-{escape(r.get("tier") or "none")}">'
                      f'{escape(money(r.get("value")))}</span>')
    return Markup(f'<span class="price thin" title="thin market">{escape(short(r))}</span>')
