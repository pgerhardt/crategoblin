"""My records: added by hand, changed, removed and brought back; Discogs beside it. Offline."""
import re

import pytest

pytest.importorskip("jwt")

from crategoblin.price import foryou
from crategoblin.web import bought, mine
from test_accounts import ALICE, BOB
from test_bought import setup

ENTRY = {"pick": "r11", "release_id": "11", "master_id": "5", "artist": "Acts (2)", "title": "Songs",
         "label": "Verve", "catno": "V-1", "year": "1956", "country": "US", "fmt": "LP"}


class Catalog:
    """Stands in for the local Discogs catalog and the prices kept of it."""
    client = None

    def __init__(self, real, price):
        self._cand, self._price = real._cand, price
        self.apply = real.apply

    def entry(self, ref, kind="lp"):
        return {"r11": ENTRY, "m5": {**ENTRY, "pick": "m5", "pressings": 3}}.get(ref)

    def loose(self, q, kind="lp"):
        return ([self._cand(self.entry("m5"), True)], {}) if "song" in q.lower() else ([], {})

    def price(self, rid, fetch):
        return self._price

    def suggested(self, ids, grade, fetch=False):
        return (3.0, 3.0)

    def tracks(self, *a):
        return []


def added(c, **f):
    r = c.post("/mine/add", data=f, headers=ALICE, follow_redirects=False)
    assert r.status_code == 303, r.text
    return r.headers["location"].partition("added=")[2]


def test_parse_day():
    assert bought.parse_day("") == 0 and bought.parse_day("2020-02-03") > 0
    for bad in ("2999-01-01", "1800-01-01", "yesterday"):
        with pytest.raises(ValueError):
            bought.parse_day(bad)


def test_add_change_remove_and_undo(tmp_path):
    app, c, *_ = setup(tmp_path)
    app.state.flow.fixes = Catalog(app.state.flow.fixes, {"value": 12.5, "for_sale": 9, "have": 900, "want": 5})
    page = c.get("/mine/add", params={"q": "songs"}, headers=ALICE).text
    assert "/mine/add?ref=m5" in page and "3 pressings" in page
    assert "pressing not said" in c.get("/mine/add?ref=m5", headers=ALICE).text
    k = added(c, ref="r11", price="4", day="2020-02-03", store="Garage sale")
    page = c.get(f"/mine?added={k}", headers=ALICE).text
    for said in ("Added Songs", "Paid $4.00, Feb 3, 2020", "Garage sale", "Verve V-1 · 1956",
                 "<dd>$12.50</dd>", "<dd>$4.00</dd>"):
        assert said in page, said
    assert "Songs" not in c.get("/mine", headers=BOB).text     # each person's own
    assert c.get(f"/mine/own/{k}", headers=BOB).status_code == 404
    assert c.post(f"/mine/own/{k}/remove", headers=BOB).status_code == 404
    assert 'value="2020-02-03"' in c.get(f"/mine/own/{k}", headers=ALICE).text
    c.post(f"/mine/own/{k}", data={"price": "", "day": "", "store": "A friend"}, headers=ALICE)
    page = c.get("/mine", headers=ALICE).text
    assert "Price not said</span> · A friend" in page
    assert c.post(f"/mine/own/{k}", data={"price": "lots"}, headers=ALICE).status_code == 400
    gone = c.post(f"/mine/own/{k}/remove", headers=ALICE).text
    assert "Removed Songs" in gone and "A friend" not in gone
    assert "A friend" in c.post(f"/mine/own/{k}/back", headers=ALICE).text
    assert c.post(f"/mine/own/{k}/back", headers=ALICE).status_code == 404  # it is there


def test_one_sellers_price_is_not_its_worth_and_a_typed_name_has_none(tmp_path):
    app, c, *_ = setup(tmp_path)
    app.state.flow.fixes = Catalog(app.state.flow.fixes, {"value": 90.0, "for_sale": 1, "have": 900, "want": 5})
    added(c, ref="r11")
    page = c.get("/mine", headers=ALICE).text
    assert "<dd>$3.00</dd>" in page and "suggested" in page and "$90" not in page
    added(c, name="Some Band - Their Demo")
    page = c.get("/mine", headers=ALICE).text
    assert "Their Demo" in page and "Some Band" in page and "Value unknown" in page
    assert c.post("/mine/add", data={"name": " "}, headers=ALICE).status_code == 400


def test_a_crates_purchase_can_be_changed_and_brought_back(tmp_path):
    _app, c, job, _r, k = setup(tmp_path)
    c.post(f"/jobs/{job}/bought", data={"rkey": k, "price": "1"}, headers=ALICE)
    sheet = c.get(f"/jobs/{job}/sheet?t={k}", headers=ALICE).text
    assert f'href="/mine/{job}/{k}"' in sheet
    assert sheet.index("sh-bought") < sheet.index("<h3>Find it</h3>")
    page = c.get(f"/mine/{job}/{k}", headers=ALICE).text
    day = re.search(r'name="day" value="([^"]+)"', page)[1]
    c.post(f"/mine/{job}/{k}", data={"price": "2", "day": day, "store": "There"}, headers=ALICE)
    assert "Paid $2.00" in c.get("/mine", headers=ALICE).text
    c.post(f"/mine/{job}/{k}/remove", headers=ALICE)
    assert "Paid $2.00" not in c.get("/mine", headers=ALICE).text
    assert "Bought by you" not in c.get(f"/jobs/{job}/sheet?t={k}", headers=ALICE).text
    c.post(f"/mine/{job}/{k}/back", headers=ALICE)
    assert "Bought by you, $2.00" in c.get(f"/jobs/{job}/sheet?t={k}", headers=ALICE).text


def test_my_records_is_one_tap_from_every_page(tmp_path):
    app, c, job, *_ = setup(tmp_path)
    vid = app.state.flow.visit_of(app.state.store.get(job)).id
    for u in ("/visits", "/finds", "/review", "/dig", "/favorites", "/settings", "/upload", "/unknown",
              "/search?q=a", f"/visits/{vid}", f"/jobs/{job}/results", f"/jobs/{job}/review",
              "/mine/add"):
        r = c.get(u, headers=ALICE)
        assert r.status_code == 200 and 'href="/mine"' in r.text, u


def test_the_discogs_collection_is_listed_apart_once():
    def entry(i, m, title):
        return {"id": i, "basic_information": {"id": i, "master_id": m, "title": title, "year": 1970,
                "artists": [{"name": "Band (3)"}], "labels": [{"name": "Sire", "catno": "S 1"}]}}
    have = [entry(1, 10, "A"), entry(2, 10, "A again"), entry(3, 30, "B"), entry(4, 0, "C")]
    rows = [{"kind": "release", "id": "2"}, {"kind": "master", "id": "30"}, {"kind": "", "id": ""}]
    left = mine.apart(have, rows, lambda i: "")
    assert [e["title"] for e in left] == ["A", "C"]            # the pressing itself, then the album
    assert left[0]["artist"] == "Band" and left[0]["line"] == "Sire S 1 · 1970"


def test_you_own_this():
    prof = foryou.Profile.build([{"id": 7, "basic_information": {"master_id": 70}}])
    rows = {1: {"kind": "master", "id": "50", "unsure": 0}, 2: {"kind": "release", "id": "9", "unsure": 1}}
    y = mine.Yours(rows, {"8": "70"}.get, prof)
    assert y.note({"kind": "release", "id": "7"}) == "You own this"
    assert y.note({"kind": "release", "id": "8"}) == "You own this album"
    assert y.note({"kind": "master", "id": "50"}) == "You own this album"
    assert y.note({"kind": "master", "id": "50", "check": True}) == ""      # an unsure name says nothing
    assert y.note({"kind": "release", "id": "9"}) == ""                     # nor does an unsure purchase
    assert y.note({"kind": "master", "id": "50", "renamed": True}) == ""
