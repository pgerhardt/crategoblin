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
    assert one["tier"] == "" and one["tier_if_sold"] == "gold" and deep["tier"] == "gold"
    assert not market.thin(rec(value=None)) and not market.thin(rec(rough=True))


def test_a_thin_market_sets_off_no_money_alert_but_a_want_list_hit_still_does():
    recs = market.annotate([rec()])
    assert alert_for(recs, "gold", "Crate 1") is None
    assert alert_for(market.annotate([rec(quest=True)]), "gold", "Crate 1") is not None


def test_alert_kinds_follow_the_owners_switches():
    sure = {"title": "A", "artist": "B", "value": 3.0, "tier": "bronze", "check": False}
    hot, shiny, keep = {**sure, "mw_hot": True}, {**sure, "variants": [
        {"kind": "shiny", "state": "flag", "label": "Shiny"}]}, {**sure, "keeper": 3.4}
    for r in (hot, shiny, keep):   # off by default
        assert alert_for([r], "gold", "Crate 1") is None
    on = {"wanted": True, "shiny": True, "keeper": True}
    assert "IN DEMAND" in alert_for([hot], "gold", "Crate 1", on)["body"]
    assert "SHINY" in alert_for([shiny], "gold", "Crate 1", on)["body"]
    maybe = {**sure, "variants": [{"kind": "promo", "state": "possible", "label": "Possible Promo"}]}
    assert alert_for([maybe], "gold", "Crate 1", {"promo": True}) is None  # only on the record
    assert "ESSENTIALS" in alert_for([keep], "gold", "Crate 1", on, keeper_min=3.0)["body"]
    assert alert_for([{**keep, "keeper": 2.9}], "gold", "Crate 1", on, keeper_min=3.0) is None
    assert alert_for([{**hot, "check": True}], "gold", "Crate 1", on) is None  # check these
    gold = {**sure, "tier": "gold", "value": 40.0}
    assert alert_for([gold], "gold", "Crate 1") is not None
    assert alert_for([gold], "gold", "Crate 1", {"gold": False}) is None


def test_settings_page_saves_switches_per_person(tmp_path):
    import pytest
    pytest.importorskip("fastapi")
    from test_web import make
    app, c = make(tmp_path)
    assert 'href="/settings"' in c.get("/").text
    page = c.get("/settings").text
    assert 'name="gold" value="1" checked' in page and 'name="keeper" value="1">' in page
    c.post("/settings", data={"gold": "1", "keeper": "1"})
    page = c.get("/settings").text
    assert 'name="keeper" value="1" checked' in page and 'name="quest" value="1">' in page
    push = app.state.store  # stored per owner, ready for accounts
    rows = push.db.execute("select owner, name, value from settings order by name").fetchall()
    assert {(n, v) for _, n, v in rows} >= {("gold", "1"), ("keeper", "1"), ("quest", "0")}
