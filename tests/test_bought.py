"""Bought: saved on a record, gone from the store's lists, kept in My records. Offline."""
import json

import pytest

pytest.importorskip("jwt")

from crategoblin.web import bought
from test_accounts import ALICE, BOB
from test_review_queue import crate


def rows(page):
    return page.count('class="rec find')


def visit_url(app, job):
    return "/visits/" + app.state.flow.visit_of(app.state.store.get(job)).id


def setup(tmp_path):
    app, c, job, recs = crate(tmp_path)
    r = next(r for r in recs if not r["check"] and r.get("value") and r.get("title"))
    return app, c, job, r, f"{r['t']:.1f}"


def test_price_paid():
    assert [bought.parse_price(s, 100) for s in ("", "$0.50", ".5", "0,50", " 1 ")] == [
        None, .5, .5, .5, 1.0]
    for bad in ("free", "-1", "101", "nan", "1,000.5"):
        with pytest.raises(ValueError):
            bought.parse_price(bad, 100)


def test_usual_price_by_store_and_kind(tmp_path):
    app, *_ = crate(tmp_path)
    b = bought.Bought(app.state.store, {"usual": [{"store": "Corner Thrift", "lp": 1.0, "s45": .5}]})
    assert b.usual("a", "Corner Thrift 45’s", "45") == .5 and b.usual("a", "corner thrift", "lp") == 1.0
    assert b.usual("a", "Other", "lp") is None and b.usual("a", "", "lp") is None


def test_bought_leaves_the_store_and_joins_my_records_until_undone(tmp_path):
    app, c, job, r, k = setup(tmp_path)
    pages = ("/finds", visit_url(app, job))
    before = [rows(c.get(u, headers=ALICE).text) for u in pages]
    sheet = c.get(f"/jobs/{job}/sheet?t={k}", headers=ALICE).text
    assert 'name="price"' in sheet and "Bought by you" not in sheet
    got = c.post(f"/jobs/{job}/bought", data={"rkey": k, "price": "0.50"}, headers=ALICE)
    assert got.json()["bought"].startswith("Bought by you, $0.50, ")
    assert [rows(c.get(u, headers=ALICE).text) for u in pages] == [n - 1 for n in before]
    assert 'href="/mine"' in c.get("/finds", headers=ALICE).text
    sheet = c.get(f"/jobs/{job}/sheet?t={k}", headers=ALICE).text
    assert "Bought by you, $0.50" in sheet and 'name="undo"' in sheet and 'name="price"' not in sheet
    mine = c.get("/mine", headers=ALICE).text
    assert rows(mine) == 1 and "Paid $0.50" in mine and "<dd>$0.50</dd>" in mine
    hit = c.get("/search", params={"q": r["title"]}, headers=ALICE).text
    assert "Bought by you, $0.50" in hit and "rec find bought" in hit
    c.post(f"/jobs/{job}/bought", data={"rkey": k, "undo": "1"}, headers=ALICE)
    assert [rows(c.get(u, headers=ALICE).text) for u in pages] == before
    assert rows(c.get("/mine", headers=ALICE).text) == 0


def test_refused_and_private(tmp_path):
    _, c, job, _, k = setup(tmp_path)
    say = lambda who, **f: c.post(f"/jobs/{job}/bought", data=f, headers=who).status_code
    assert say(ALICE, rkey=k, price="lots") == 400 and say(ALICE, rkey="999.0") == 404
    assert say(BOB, rkey=k, price="1") == 404
    assert say(ALICE, rkey=k) == 200  # no price said
    assert "Price not said" in c.get("/mine", headers=ALICE).text
    assert rows(c.get("/mine", headers=BOB).text) == 0


def test_kept_when_its_moment_is_gone(tmp_path):
    app, c, job, r, k = setup(tmp_path)
    c.post(f"/jobs/{job}/bought", data={"rkey": k, "price": "1"}, headers=ALICE)
    f = app.state.store.run_dir(job) / "ranked.json"
    f.write_text(json.dumps([x for x in json.loads(f.read_text()) if f"{x['t']:.1f}" != k]))
    mine = c.get("/mine", headers=ALICE).text
    assert r["title"].split()[0] in mine and "Paid $1.00" in mine


def test_totals_count_only_what_is_known():
    got = bought.totals([{"b": {"price": .5}, "worth": 10.0}, {"b": {"price": None}, "worth": None}])
    assert got == {"n": 2, "paid": .5, "n_paid": 1, "worth": 10.0, "n_worth": 1}
    assert bought.worth({"value": 50, "thin": True}) is bought.worth({"value": 5, "check": True}) is None


def test_a_record_with_no_copy_for_sale_is_worth_the_lowest_suggestion(tmp_path):
    app, c, job, _, k = setup(tmp_path)
    f = app.state.store.run_dir(job) / "ranked.json"
    recs = json.loads(f.read_text())
    for x in recs:
        if f"{x['t']:.1f}" == k:
            x.update(value=None, pressing_ids=["11", "12"], pressing="pressing identified from F1")
    f.write_text(json.dumps(recs))

    class Cached:
        def get(self, path, max_age_days=None):
            v = {"11": 15.81, "12": 2.79}[path.rsplit("/", 1)[1]]
            return {"Very Good (VG)": {"currency": "USD", "value": v}}

    app.state.flow.fixes.cached, app.state.flow.fixes.client = Cached(), None
    app.state.flow.fixes.tracks = lambda *a: []
    c.post(f"/jobs/{job}/bought", data={"rkey": k, "price": ".5"}, headers=ALICE)
    mine = c.get("/mine", headers=ALICE).text
    assert "suggested $2.79 to $16" in mine.replace(".00", "") or "suggested $3 to $16" in mine
    assert "<dd>$2.79</dd>" in mine and "all priced" in mine


def test_which_pressings_a_record_is():
    assert bought.pressings({"kind": "master", "id": "5"}) == []
    assert bought.pressings({"kind": "release", "id": "5"}) == ["5"]
    assert bought.pressings({"kind": "master", "id": "5", "pressing_ids": [7]}) == ["7"]
    assert bought.pressings({"kind": "release", "id": "5", "check": True}) == []


def test_suggestions_are_asked_for_only_when_fetching(tmp_path):
    app, *_ = crate(tmp_path)
    asked = []

    class Api:
        def price_suggestions(self, rid):
            asked.append(rid)
            return {}

    fx = app.state.flow.fixes
    fx.client, fx.cached = Api(), None
    assert fx.suggested(["11"], "VG") is None and asked == []
    fx.suggested(["11", "12"], "VG", fetch=True)
    assert asked == ["11", "12"]


def test_my_records_says_so_when_every_disc_of_a_set_is_there(tmp_path):
    app, c, job, recs = crate(tmp_path)
    f = app.state.flow
    two = [r for r in recs if not r["check"] and r.get("title")][:2]
    said = dict(zip([r["t"] for r in two], ("2-182 | (F3-182)", "1-182 | (F4-182)"), strict=True))
    load = f._load
    f._load = lambda j: [{**r, "set": {}, "text": said.get(r["t"], "")} for r in load(j)]
    app.state.store.update(job, kind="45")
    for n, r in enumerate(two):
        c.post(f"/jobs/{job}/bought", data={"rkey": f"{r['t']:.1f}"}, headers=ALICE)
        page = c.get("/mine", headers=ALICE).text
        assert page.count("Set complete: you have both discs") == 2 * n
        assert page.count("Set incomplete: missing disc 1") == 1 - n
