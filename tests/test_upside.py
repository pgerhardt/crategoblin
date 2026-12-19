"""Check pressing rows: both prices in the lists, ranking, Review, rulings, alerts, and
the missed-value flag (offline)."""
import json

import pytest

pytest.importorskip("fastapi")
from crategoblin.web import push, upside
from test_player import ALICE_H, crate  # noqa: F401  (fixture)

FORM = {**ALICE_H, "Content-Type": "application/x-www-form-urlencoded"}
EDITIONS = [
    {"id": "7438624", "role": "up", "name": "1974 original", "label": "Audio House",
     "catno": "AHSPL 113L74", "year": 1974, "country": "US", "sold": 222.35, "grade": "VG",
     "ask": 200.0, "for_sale": 1, "want": 143, "have": 35, "choice": "Audio House AHSPL 113L74"},
    {"id": "5514169", "role": "common", "name": "2014 reissue", "label": "Out-Sider",
     "catno": "OSR025", "year": 2014, "country": "Spain", "sold": 10.65, "grade": "VG",
     "ask": 10.75, "for_sale": 32, "want": 37, "have": 79, "choice": "Out-Sider OSR025"}]
LOGOS = {"artist": "Logos", "title": "Firesides And Guitars", "kind": "master",
         "id": "753633", "check": False, "check_pressing": True, "value": 10.75,
         "tier": "silver", "value_upside": 222.35, "upside_if": "if 1974 original",
         "reissue_note": "2014 reissue", "upside_id": "7438624", "upside_year": 1974,
         "upside_listed": 1, "common_id": "5514169", "for_sale": 33, "price_for_sale": 32,
         "flip": False, "editions": EDITIONS}
LINE = "1974 original $222 / 2014 reissue $11 · sold-based VG"


def key(r):
    return f"{float(r['t']):.1f}"


def setup(app, job, **more):
    """The crate's first record made a Logos-like Check pressing; the second a dearer
    sure record that out-prices its common price but not its sought-after edition."""
    f = app.state.store.run_dir(job) / "ranked.json"
    rows = json.loads(f.read_text())
    a, b = rows[0], rows[1]
    a.update(LOGOS, **more)
    b.update(check=False, check_pressing=False, value=14.0, tier="gold", title="Dear One")
    f.write_text(json.dumps(rows))
    return a, b


def visit(app):
    return app.state.store.db.execute("select id from visits").fetchone()[0]


def test_an_open_check_has_no_headline_price_and_ranks_by_the_sought_after_edition(crate):  # noqa: F811
    app, c, job, _ = crate
    a, _ = setup(app, job)
    page = c.get(f"/visits/{visit(app)}", headers=ALICE_H).text
    at = page.index(f'data-t="{a["t"]}"')
    row = page[page.rindex("<a ", 0, at):page.index("</a>", at)]
    assert f'<span class="upside">{LINE}</span>' in row
    assert '<span class="price pcheck">Check pressing</span>' in row
    assert "$11<" not in row and "t-silver" not in row               # no $11 headline, no tier
    assert 'data-value="222.35"' in row and 'data-bar="v' in row
    assert page.index("Firesides And Guitars") < page.index("Dear One")
    finds = c.get("/finds", headers=ALICE_H).text
    assert "Firesides And Guitars" in finds and LINE in finds


def test_states_one_price_approx_unknown_and_lone_listings_rank_below():
    r = upside.annotate([{**LOGOS, "value": 0.5, "tier": "black", "value_upside": 8.0,
                          "editions": [{**EDITIONS[0], "sold": 8.0}, EDITIONS[1]]}],
                        {}, {"gold": 10}, "gold")[0]
    assert r["pstate"] == "investigate" and not r["upside_clears"]
    tiers = {"silver": 5, "gold": 10, "platinum": 15, "legendary": 20}
    approx = upside.annotate([{"kind": "master", "value": 15.0, "value_high": 20.0,
                               "tier": "gold"}], {"approx_spread": 0.3}, tiers, "gold")[0]
    assert approx["pstate"] == "approx" and approx["approx"] == "~$15–20"
    assert approx["upside_line"] == "multiple pressings"
    one_tier = upside.annotate([{"kind": "master", "value": 11.0, "value_high": 14.0}],
                               {"approx_spread": 0.2}, tiers, "gold")[0]
    assert one_tier["pstate"] == "price"  # editions in one tier: one price
    close = upside.annotate([{"kind": "master", "value": 15.0, "value_high": 16.0}],
                            {"approx_spread": 0.3}, None, "gold")[0]
    assert close["pstate"] == "price" and "approx" not in close
    unknown = upside.annotate([{"kind": "master", "value": None}], {}, None, "gold")[0]
    assert unknown["pstate"] == "unknown"
    from crategoblin.web import market
    assert "Value unknown" in market.price_html(unknown)
    thin = upside.annotate([{"kind": "release", "value": 200.0, "thin": True},
                            {"kind": "release", "value": 12.0}], {}, None, "gold")
    assert thin[0]["rank_value"] < thin[1]["rank_value"]


def test_choosing_an_edition_confirms_that_release(crate):  # noqa: F811
    app, c, job, _ = crate
    a, _ = setup(app, job)
    t = key(a)
    sheet = c.get(f"/jobs/{job}/sheet?t={t}", headers=ALICE_H).text
    assert "Sought-after pressing possible" in sheet and "Sold-based (VG)" in sheet
    assert "Audio House AHSPL 113L74" in sheet and "Out-Sider OSR025" in sheet
    assert "Hold" in sheet and "1 from $200 asking" in sheet
    assert c.post(f"/jobs/{job}/mark", content=f"rkey={t}&name=pressing&value=7438624",
                  headers=FORM).status_code == 200
    sheet = c.get(f"/jobs/{job}/sheet?t={t}", headers=ALICE_H).text
    assert "$222" in sheet and "sold-based VG price of the 1974 original" in sheet
    assert "https://www.discogs.com/sell/release/7438624" in sheet
    assert "Confirmed by you: 1974 original (Audio House AHSPL 113L74)" in sheet
    assert "Discogs&#39; suggested VG price, not a sale · 1 for sale, from $200 (thin market)" in sheet
    assert "1 copy listed at" not in sheet and "Undo pressing choice" in sheet
    assert "FLIP" not in sheet
    page = c.get(f"/visits/{visit(app)}", headers=ALICE_H).text
    assert LINE not in page and "$222" in page
    # the reissue
    c.post(f"/jobs/{job}/mark", content=f"rkey={t}&name=pressing&value=5514169", headers=FORM)
    sheet = c.get(f"/jobs/{job}/sheet?t={t}", headers=ALICE_H).text
    assert "/sell/release/5514169" in sheet and "$11" in sheet
    # held: still open, marked held
    c.post(f"/jobs/{job}/mark", content=f"rkey={t}&name=pressing&value=held", headers=FORM)
    sheet = c.get(f"/jobs/{job}/sheet?t={t}", headers=ALICE_H).text
    assert "held to check" in sheet and "Unhold" in sheet
    c.post(f"/jobs/{job}/mark", content=f"rkey={t}&name=pressing&value=", headers=FORM)
    assert ">Hold<" in c.get(f"/jobs/{job}/sheet?t={t}", headers=ALICE_H).text
    assert c.post(f"/jobs/{job}/mark", content=f"rkey={t}&name=pressing&value=maybe",
                  headers=FORM).status_code == 400


def test_review_waits_for_the_pressing_and_counts_its_upside(crate):  # noqa: F811
    app, c, job, _ = crate
    a, _ = setup(app, job, value=0.5, tier="black")
    flow = app.state.flow
    owner = app.state.store.db.execute("select owner from jobs").fetchone()[0]
    assert flow.waiting(owner, fresh=True) >= 1
    before = flow.waiting(owner, fresh=True)
    rv = c.get("/review", headers=ALICE_H).text
    assert "Firesides And Guitars" in rv and LINE in rv
    card = rv[rv.rindex('<section class="rv"'):]   # pressing questions come last (2026-12-15)
    assert "Firesides And Guitars" in card
    # one question: which pressing (tapping one also says the name is right), else
    # Wrong record or Hold; no Right next to it, and no form for a script to swallow
    assert "Which pressing is it?" in card and card.count('class="rv-pick"') == 2
    assert 'data-v="1"' not in card and "Wrong record" in card and ">Hold<" in card
    assert "<form method=\"post\" action=\"/jobs/" not in card
    c.post(f"/jobs/{job}/rate", content=f"rkey={key(a)}&verdict=1", headers=FORM)
    # labeled: it leaves the queue at once (pmg 2026-12-14); the pressing stays to settle
    assert "Firesides And Guitars" not in c.get("/review", headers=ALICE_H).text
    assert "Firesides And Guitars" in c.get("/review?show=done", headers=ALICE_H).text
    go = c.post(f"/jobs/{job}/mark", content=f"rkey={key(a)}&name=pressing&value=5514169"
                "&back=/review", headers=FORM, follow_redirects=False)
    assert go.status_code == 303 and go.headers["location"] == "/review"
    assert "Firesides And Guitars" not in c.get("/review", headers=ALICE_H).text
    assert flow.waiting(owner, fresh=True) == before - 1


def test_a_check_pressing_alert_names_both_editions_and_has_its_own_switch():
    r = upside.annotate([{**LOGOS, "t": 91.2}], {}, {"gold": 10}, "gold")[0]
    msg = push.alert_for([r], "gold", "Crate 7")
    assert msg["body"] == f"Check pressing: Firesides And Guitars, {LINE}"
    assert push.alert_for([r], "gold", "Crate 7", {"pressing": False}) is None or \
        not push.alert_for([r], "gold", "Crate 7", {"pressing": False})["body"].startswith("Check")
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


def test_a_held_record_is_listed_on_its_visit_with_where_to_find_it(crate):  # noqa: F811
    app, c, job, _ = crate
    a, _ = setup(app, job)
    c.post(f"/jobs/{job}/mark", content=f"rkey={key(a)}&name=pressing&value=held", headers=FORM)
    page = c.get(f"/visits/{visit(app)}", headers=ALICE_H).text
    held = page[page.index("Held to check (1)"):page.index("</section>", page.index("Held to check"))]
    assert "Firesides And Guitars" in held and LINE in held and "Crate 1 ·" in held
    assert "before " in held or "after " in held


def test_a_visits_to_review_counts_the_cards_still_waiting(crate):  # noqa: F811
    import re
    app, c, job, _ = crate
    a, _ = setup(app, job)

    def n():
        m = re.search(r">(\d+) to review<", c.get(f"/visits/{visit(app)}", headers=ALICE_H).text)
        return int(m.group(1)) if m else 0
    before = n()
    assert before >= 1
    c.post(f"/jobs/{job}/rate", content=f"rkey={key(a)}&verdict=1", headers=FORM)
    assert n() == before - 1                         # labeled: it left the queue


def test_a_crate_being_priced_shows_its_names_at_once_on_the_visit(crate):  # noqa: F811
    import json as _json
    app, c, job, _ = crate
    run = app.state.store.run_dir(job)
    recs = _json.loads((run / "ranked.json").read_text())
    for r in recs:
        r.update(pending=True, value=None)
    (run / "ranked.partial.json").write_text(_json.dumps(recs))
    app.state.store.update(job, status="running", stage="Pricing", detail="Pricing 0 of 9")
    page = c.get(f"/visits/{visit(app)}/list", headers=ALICE_H).text
    assert "pricing…" in page


def test_a_pressing_choice_shows_the_same_on_the_card_the_list_finds_and_the_sheet(crate):  # noqa: F811
    from crategoblin.web import answers
    app, c, job, _ = crate
    flow = app.state.flow
    flow.tiers = {"black": 0, "silver": 5, "gold": 10, "mythic": 50}
    a, _b = setup(app, job, hint="sells fast")  # the reissue's, not the original's
    v = flow.visits.get(visit(app))
    t, owner = key(a), v.owner

    def pages():
        return [c.get(u, headers=ALICE_H).text for u in ("/visits", f"/visits/{v.id}", "/finds")]

    def best():
        return flow.visit_card(v)["best"]["title"]
    assert "Check pressing · $222 original / $11 reissue" in pages()[0] and best() == a["title"]
    c.post(f"/jobs/{job}/mark", content=f"rkey={t}&name=pressing&value=7438624", headers=FORM)
    c.post(f"/jobs/{job}/rate", content=f"rkey={t}&verdict=1", headers=FORM)
    card, lst, finds = pages()
    assert "$222 · 1974 original" in card and "Check pressing" not in card
    for page in (lst, finds):
        at = page.index(f'data-t="{a["t"]}"')
        row = page[at:page.index("</a>", at)]
        assert "$222" in row and "1974 original ✓" in row and "Check pressing" not in row
    assert "sells fast" not in c.get(f"/jobs/{job}/results", headers=ALICE_H).text
    assert answers.check(flow, owner)[1:] == ([], [])
    # marked wrong: no longer the best, nor a find
    finds_n = flow.visit_card(v)["finds"]
    c.post(f"/jobs/{job}/mark", content=f"rkey={t}&name=pressing&value=", headers=FORM)
    c.post(f"/jobs/{job}/rate", content=f"rkey={t}&verdict=-1", headers=FORM)
    # the card leads with the list's own first row now (pmg 2026-12-18), never the wrong one
    from crategoblin.web.flow import first_row
    assert best() != a["title"] and best() == first_row(flow.visit_sure(v))["r"]["title"]
    assert flow.visit_card(v)["finds"] == finds_n - 1
    assert answers.check(flow, owner)[1] == []


def test_an_answer_no_screen_shows_is_reported(crate):  # noqa: F811
    from crategoblin.web import answers
    app, _c, job, _ = crate
    a, _ = setup(app, job)
    owner = app.state.flow.visits.get(visit(app)).owner
    app.state.store.mark(owner, job, key(a), "pressing", "999", a)  # an edition not on offer
    assert len(answers.check(app.state.flow, owner)[1]) == 1


def test_an_unsure_top_record_leads_the_card_said_unsure_until_marked_right(crate):  # noqa: F811
    app, c, job, _ = crate
    f = app.state.store.run_dir(job) / "ranked.json"
    rows = json.loads(f.read_text())
    rows[0].update(check=True, value=40.0, tier="legendary", title="Was Unsure", why=["title differs"])
    f.write_text(json.dumps(rows))
    flow = app.state.flow
    v = flow.visits.get(visit(app))
    card = flow.visit_card(v)  # the list's top row, said to be unsure (pmg 2026-12-18)
    assert card["best"]["title"] == "Was Unsure" and card["best_note"] == "if right"
    c.post(f"/jobs/{job}/rate", content=f"rkey={key(rows[0])}&verdict=1", headers=FORM)
    card = flow.visit_card(v)
    assert card["best"]["title"] == "Was Unsure" and card["best_note"] == ""


def test_editions_with_one_name_are_told_apart_in_the_headline():
    eds = [{"id": "1", "name": "1959 Wing", "choice": "1959 US mono", "sold": 30.0},
           {"id": "2", "name": "1959 Wing", "choice": "1959 Canada mono", "sold": 5.0}]
    assert upside.short_names({"editions": eds}) == ["1959 US mono", "1959 Canada mono"]
    assert upside.short_names({"editions": EDITIONS}) == ["original", "reissue"]


def test_a_pressing_picked_stays_shown_when_pricing_again_closed_the_check():
    """White Nights (IMG_5962 1:00): pmg picked release 1453798; pricing the crate again
    closed its check, so no edition of the row was that release any more."""
    row = {"t": 60.5, "kind": "master", "id": 101259, "check_pressing": False, "editions": [],
           "pressing_ids": [], "value": 0.31, "source": "lowest asking price"}
    r = dict(row)
    recs = upside.rule([r], {"60.5": "1453798"}, lambda r: f"{r['t']:.1f}", None)
    assert recs[0]["pressing_ruled"] == "1453798" and recs[0]["pressing_ids"] == ["1453798"]
    assert upside.unshown(recs, {"60.5": "1453798"}, lambda r: f"{r['t']:.1f}") == []
    held = dict(row)
    upside.rule([held], {"60.5": "hold"}, lambda r: f"{r['t']:.1f}", None)
    assert "pressing_ruled" not in held
