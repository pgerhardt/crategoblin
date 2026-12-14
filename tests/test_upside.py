"""Check pressing rows: both prices in the lists, ranking, Review, rulings, alerts, and
the missed-value flag (offline)."""
import json

import pytest

pytest.importorskip("fastapi")
from crategoblin.web import push, upside
from crategoblin.web.words import W
from test_player import ALICE_H, crate  # noqa: F401  (fixture)

FORM = {**ALICE_H, "Content-Type": "application/x-www-form-urlencoded"}
LOGOS = {"artist": "Logos", "title": "Firesides And Guitars", "kind": "master",
         "id": "753633", "check": False, "check_pressing": True, "value": 10.75,
         "tier": "gold", "value_upside": 200.0,
         "upside_if": "original 1974: 1 for sale at $200, 143 want",
         "reissue_note": "2014 reissue", "upside_id": "5514169", "upside_year": 1974,
         "upside_listed": 1, "common_id": "7438624", "for_sale": 33, "price_for_sale": 32,
         "flip": False}


def key(r):
    return f"{float(r['t']):.1f}"


def setup(app, job, **more):
    """The crate's first record made a Logos-like Check pressing; the second a dearer
    sure record that out-prices its common price but not the blend."""
    f = app.state.store.run_dir(job) / "ranked.json"
    rows = json.loads(f.read_text())
    a, b = rows[0], rows[1]
    a.update(LOGOS, **more)
    b.update(check=False, check_pressing=False, value=14.0, tier="gold", title="Dear One")
    f.write_text(json.dumps(rows))
    return a, b


def visit(app):
    return app.state.store.db.execute("select id from visits").fetchone()[0]


def test_the_list_row_shows_both_prices_and_ranks_by_the_blend(crate):  # noqa: F811
    app, c, job, _ = crate
    a, _ = setup(app, job)
    page = c.get(f"/visits/{visit(app)}", headers=ALICE_H).text
    assert '<span class="upside">up to $200 if 1974 original · 1 listed</span>' in page
    at = page.index(f'data-t="{a["t"]}"')
    row = page[page.rindex("<a ", 0, at):page.index(">", at)]
    assert 'data-value="30.75"' in row and 'data-bar="v' in row       # 10.75 + 0.1 * 200
    assert page.index("Firesides And Guitars") < page.index("Dear One")  # blend 30.75 > 14
    assert f">{W["b_pressing"]}<" in page
    finds = c.get("/finds", headers=ALICE_H).text
    assert "Firesides And Guitars" in finds and "up to $200" in finds
    # more than one copy for sale: the full share and plain wording
    a, _ = setup(app, job, upside_listed=3, upside_if="original 1974: 3 for sale at $200")
    r = upside.annotate([dict(a)], {}, None, "gold")[0]
    assert r["upside_line"] == "or $200 if 1974 original" and r["rank_value"] == 60.75


def test_an_upside_below_the_gold_floor_does_not_clear_the_bar():
    r = upside.annotate([{**LOGOS, "value": 0.5, "tier": "black", "value_upside": 8.0}],
                        {}, {"gold": 10}, "gold")[0]
    assert not r["upside_clears"] and "$8" in r["upside_line"]
    old = {**LOGOS, "upside_year": None, "upside_listed": None}  # rows ranked before
    assert upside.line(old) == "up to $200 if 1974 original · 1 listed"
    stax = {**LOGOS, "upside_if": "if 1973 Stax", "upside_listed": 4, "upside_year": 1973}
    assert upside.line(stax) == "or $200 if 1973 Stax"


def test_its_the_original_prices_and_links_that_pressing(crate):  # noqa: F811
    app, c, job, _ = crate
    a, _ = setup(app, job)
    t = key(a)
    sheet = c.get(f"/jobs/{job}/sheet?t={t}", headers=ALICE_H).text
    assert "It&#39;s the 1974 original" in sheet and "It&#39;s the reissue" in sheet
    assert c.post(f"/jobs/{job}/mark", content=f"rkey={t}&name=pressing&value=up",
                  headers=FORM).status_code == 200
    sheet = c.get(f"/jobs/{job}/sheet?t={t}", headers=ALICE_H).text
    assert "1 copy listed at $200" in sheet and "thin market" in sheet
    assert "https://www.discogs.com/sell/release/5514169" in sheet
    assert "You said it&#39;s the 1974 original" in sheet and "Undo pressing choice" in sheet
    assert "It&#39;s the reissue" not in sheet and "FLIP" not in sheet
    page = c.get(f"/visits/{visit(app)}", headers=ALICE_H).text
    assert 'class="upside"' not in page and "1 copy at $200" in page
    # the reissue: its own link, no upside
    c.post(f"/jobs/{job}/mark", content=f"rkey={t}&name=pressing&value=common", headers=FORM)
    sheet = c.get(f"/jobs/{job}/sheet?t={t}", headers=ALICE_H).text
    assert "/sell/release/7438624" in sheet and "$11" in sheet and "You said it&#39;s the reissue" in sheet
    # undone: a Check pressing again
    c.post(f"/jobs/{job}/mark", content=f"rkey={t}&name=pressing&value=", headers=FORM)
    assert "It&#39;s the 1974 original" in c.get(f"/jobs/{job}/sheet?t={t}", headers=ALICE_H).text
    assert c.post(f"/jobs/{job}/mark", content=f"rkey={t}&name=pressing&value=maybe",
                  headers=FORM).status_code == 400


def test_review_waits_for_the_pressing_and_counts_its_upside(crate):  # noqa: F811
    app, c, job, _ = crate
    a, _ = setup(app, job, value=0.5, tier="black")   # cheap if common, $200 if original
    flow = app.state.flow
    owner = app.state.store.db.execute("select owner from jobs").fetchone()[0]
    assert flow.waiting(owner, fresh=True) >= 1                       # the Review badge
    rv = c.get("/review", headers=ALICE_H).text
    assert "Firesides And Guitars" in rv and "up to $200 if 1974 original" in rv
    first = rv.index('<section class="rv"')                          # most at stake first
    assert "Firesides And Guitars" in rv[first:rv.find('<section class="rv"', first + 1)]
    c.post(f"/jobs/{job}/rate", content=f"rkey={key(a)}&verdict=1", headers=FORM)
    assert "Firesides And Guitars" in c.get("/review", headers=ALICE_H).text  # name right,
    go = c.post(f"/jobs/{job}/mark", content=f"rkey={key(a)}&name=pressing&value=common"
                "&back=/review", headers=FORM, follow_redirects=False)   # pressing open
    assert go.status_code == 303 and go.headers["location"] == "/review"
    assert "Firesides And Guitars" not in c.get("/review", headers=ALICE_H).text


def test_a_check_pressing_alert_says_both_prices_and_has_its_own_switch():
    r = upside.annotate([{**LOGOS, "t": 91.2}], {}, {"gold": 10}, "gold")[0]
    msg = push.alert_for([r], "gold", "Crate 7")
    assert msg["body"] == "Check pressing: Firesides And Guitars, $11 or up to $200"
    assert push.alert_for([r], "gold", "Crate 7", {"pressing": False})["body"].startswith("Best:")
    low = upside.annotate([{**LOGOS, "value": 0.5, "tier": "black", "value_upside": 8.0}],
                          {}, {"gold": 10}, "gold")
    assert push.alert_for(low, "gold", "Crate 7") is None
    assert ("pressing", "Check pressing (a dearer pressing at that tier or up)", True) in push.KINDS


def test_flag_as_missed_value_is_kept_per_person_and_exported(crate, tmp_path):  # noqa: F811
    from crategoblin import cases

    app, c, job, recs = crate
    r = recs[1]
    t = key(r)
    assert "Flag as missed value" in c.get(f"/jobs/{job}/sheet?t={t}", headers=ALICE_H).text
    c.post(f"/jobs/{job}/mark", content=f"rkey={t}&name=missed&value=1&note=first+press+label",
           headers=FORM)
    sheet = c.get(f"/jobs/{job}/sheet?t={t}", headers=ALICE_H).text
    assert "Flagged as missed value: first press label" in sheet and "Unflag" in sheet
    out = tmp_path / "missed.csv"
    assert cases.export(app.state.store.root / "jobs.db", out) == 1
    text = out.read_text()
    assert "first press label" in text and r["title"] in text and "@" not in text
    c.post(f"/jobs/{job}/mark", content=f"rkey={t}&name=missed&value=", headers=FORM)
    assert cases.export(app.state.store.root / "jobs.db", out) == 0
