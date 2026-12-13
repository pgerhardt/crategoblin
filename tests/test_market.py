"""Thin markets: one listing is shown as one listing, never as a price, a FLIP or an alert."""
from crategoblin.web import market
from crategoblin.web.push import alert_for


def rec(**kw):
    return {"title": "A", "artist": "B", "value": 50.0, "tier": "gold", "flip": True,
            "price_for_sale": 1, "trust": "ok", "check": False, **kw}


def test_one_listing_is_a_thin_market_and_says_so():
    one, low, deep = rec(), rec(price_for_sale=2, trust="low"), rec(price_for_sale=12)
    market.annotate([one, low, deep])
    assert one["thin"] and not one["flip"] and low["thin"] and "thin" not in deep and deep["flip"]
    assert market.short(one) == "1 copy at $50" and market.short(low) == "2 copies from $50"
    assert market.short(deep) == "$50"
    assert market.long(one) == "1 copy listed at $50 · thin market (little sales data)"
    assert "thin market" in market.price_html(one) and "t-gold" not in market.price_html(one)
    assert "t-gold" in market.price_html(deep)
    assert not market.thin(rec(value=None)) and not market.thin(rec(rough=True))


def test_a_thin_market_sets_off_no_money_alert_but_a_want_list_hit_still_does():
    recs = market.annotate([rec()])
    assert alert_for(recs, "gold", "Crate 1") is None
    assert alert_for(market.annotate([rec(quest=True)]), "gold", "Crate 1") is not None
