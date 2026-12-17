"""A shop's stickers and sticky notes: the price, and notes such as Sealed or UK import."""
import json
import os
import time

import pytest

from crategoblin.identify import storenote as sn
from crategoblin.price import pressing, rank
from crategoblin.web.flow import is_find

FLIP = {"hourly_rate": 30.0, "minutes_per_record": 30, "fee_rate": 0.13, "default_shelf_price": 1.0}


def ln(text, x=0.6, y=0.5, conf=0.95, look=0):
    return {"text": text, "conf": conf, "look": look, "box": [x, y, x + 0.1, y + 0.02]}


@pytest.mark.parametrize("texts, price", [
    (["$12"], 12), (["VG+/NM-$8"], 8), (["$7.99"], 7.99), (["$12", "$12"], 12),
    (["$12", "$7"], None),          # the record behind shows its note too
    (["12"], None), (["h$"], None), (["1982"], None), (["$160"], None)])
def test_one_price_with_its_dollar_sign(texts, price):
    assert sn.price_of([ln(t) for t in texts], {}) == price


def test_a_high_price_needs_two_looks_and_a_blurred_one_is_left():
    assert sn.price_of([ln("$160"), ln("$160", look=1)], {}) == 160
    assert sn.price_of([ln("$12", conf=0.5)], {}) is None
    assert sn.unread([ln("VG+/NM-$")]) and not sn.unread([ln("GREATEST HITS")])


def test_notes_are_sure_beside_a_price_or_grade_only():
    got = sn.notes_of([ln("1982 PROMO COPY", y=0.45), ln("$8")], {})
    assert got == [{"note": "Promo", "sure": True}]
    assert sn.notes_of([ln("FOR PROMOTIONAL USE", y=0.2), ln("$8", y=0.7)], {}) == [
        {"note": "Promo", "sure": False}]
    assert sn.notes_of([ln("STILL SEALED")], {}) == [{"note": "Sealed", "sure": True}]
    assert not sn.notes_of([ln("GERMAN DANCES"), ln("$8")], {})


def test_an_import_note_names_its_country_over_two_lines():
    german = sn.notes_of([ln("GERMAN", y=0.5), ln("IMPORT", y=0.525), ln("VG+/NM-", y=0.55)], {})
    assert german == [{"note": "Import, Germany", "sure": True, "country": "Germany"}]
    for text in ("UK IMPORT", "UKIMPORT", "UK PRESSING"):
        assert sn.notes_of([ln(text), ln("$10")], {})[0]["country"] == "UK"


def test_a_records_pictures_are_settled_together():
    uk = {"note": "UK import", "sure": True, "country": "UK"}
    found = {"crop_0001_0002.2s.jpg": {"price": 10, "notes": [{**uk, "sure": False}]},
             "crop_0002_0003.0s.jpg": {"price": None, "notes": [uk]},
             "crop_0003_0009.0s.jpg": {"price": 6, "notes": [{"note": "Sealed", "sure": True}]}}
    e = {"t": 2.2, "merged_t": [3.0], "crop": "crop_0001_0002.2s.jpg"}
    sn.stamp([e], found)
    r = sn.settle(e["store"], list(e["store"]))
    assert r == {"store_price": 10, "store_notes": [uk], "store_unread": False,
                 "store_crop": "crop_0001_0002.2s.jpg"}
    assert sn.line(r) == "UK import" and sn.money(10.0) == "$10" and sn.money(7.99) == "$7.99"
    assert sn.settle(found, list(found))["store_price"] is None            # $10 and $6
    last = ["crop_0003_0009.0s.jpg"]
    assert not sn.settle(found, last, "Signed, Sealed & Delivered")["store_notes"]


def test_the_shops_price_is_the_shelf_price():
    def flip(store):
        p = rank.Priced(1.0, "A", "B", "release", "1", value=25.0)
        p.store_price, p.conf = store, 1.0
        rank.finalize([p], {"flip": FLIP, "tiers": {"gold": 10}, "confidence": {"min": 0.5},
                            "liquidity": {"cap": 1.0, "fast_min_want": 1, "fast_at": 1,
                                          "slow_at": -1, "weight": 0, "adjust_ranking": False}})
        return p.flip
    assert flip(None) and flip(5.0) and not flip(12.0)


def test_a_record_dearer_in_the_shop_than_online_is_no_money_find():
    r = {"tier": "gold", "value": 11.0}
    assert is_find(r, "gold") and is_find({**r, "store_price": 8}, "gold")
    assert not is_find({**r, "store_price": 12}, "gold")
    assert is_find({**r, "store_price": 12, "quest": True}, "gold")        # wanted all the same
    assert is_find({**r, "store_price": 12, "check_pressing": True}, "gold")


def test_notes_narrow_the_pressings():
    def q(i, country, fmt="LP, Album", have=1):
        return pressing.Pressing(id=str(i), year=1975, country=country, label="", catno="",
                                 fmt=fmt, have=have, want=0)
    all_ = [q(1, "US", have=900), q(2, "UK", have=50), q(3, "UK & Europe"), q(4, "US", "LP, Promo")]
    uk = {"note": "UK import", "sure": True, "country": "UK"}
    promo = {"note": "Promo", "sure": True}
    assert [p.id for p in pressing.noted(all_, [uk], {})[0]] == ["2", "3"]
    assert pressing.noted(all_, [promo], {}) == ([all_[3]], "Promo")
    # Borderline by Ry Cooder, a US copy stamped promo: the only "Promo" entry is Japanese
    us, abroad = {"home_countries": ["US"]}, [q(1, "US", have=900), q(5, "Japan", "LP, Promo")]
    assert pressing.noted(abroad, [promo], us) == ([], "")
    assert pressing.noted([*abroad, q(6, "US", "LP, Promo")], [promo], us)[0][0].id == "6"
    japan = {"note": "Import, Japan", "country": "Japan", "sure": True}
    assert pressing.noted(abroad, [japan, promo], us)[0] == [abroad[1]]
    assert pressing.noted(all_, [{**uk, "sure": False}], {}) == ([], "")
    assert pressing.noted(all_, [{**uk, "country": "Japan"}], {}) == ([], "")


def test_the_run_keeps_its_notes_apart_from_the_names(tmp_path):
    np, cv2 = pytest.importorskip("numpy"), pytest.importorskip("cv2")
    crop = "crop_0001_0002.2s.jpg"
    cv2.imwrite(str(tmp_path / crop), np.zeros((200, 100, 3), np.uint8))
    read = lambda f: [{"text": "$12", "conf": 0.9, "box": [0.5, 0.5, 0.6, 0.6]}]
    sn.read_run(tmp_path, [crop, "gone.jpg"], read, {})
    assert json.loads((tmp_path / sn.FILE).read_text()) == {
        crop: {"price": 12.0, "notes": [], "box": [0.5, 0.5, 0.6, 0.57]}}
    assert sn.load(tmp_path / "nowhere") == {}


def test_the_model_looks_closer_only_where_no_price_was_read(tmp_path):
    np, cv2 = pytest.importorskip("numpy"), pytest.importorskip("cv2")
    crops = [f"crop_000{i}_000{i}.0s.jpg" for i in range(5)]
    for i, c in enumerate(crops):
        cv2.imwrite(str(tmp_path / c), np.full((200, 100, 3), i * 40, np.uint8))
    shade = lambda f: round(float(cv2.imread(str(f)).mean()) / 40)
    text = {0: ["$12"], 1: [], 2: ["$4", "$5"], 3: [], 4: []}
    read = lambda f: [{"text": t, "conf": 0.9, "box": [0.5, 0.5, 0.6, 0.6]}
                      for t in text[shade(f)]]
    asked = []

    def ask(f, prompt):
        i = shade(f)
        asked.append(i)
        if i == 4:
            raise OSError("the model is away")
        if prompt == sn.PRESSED:
            return json.dumps({"pressing": "Pinckneyville pressing" if i == 1 else ""})
        says = "$8" if i == 1 or asked.count(3) == 1 else "$3"     # picture 3: two answers
        return json.dumps({"price": says, "box": [400, 400, 600, 600]})

    got = sn.read_run(tmp_path, crops, read, {"ask_workers": 1}, ask)
    assert {c: v["price"] for c, v in got.items()} == {crops[0]: 12, crops[1]: 8, crops[2]: None}
    assert got[crops[1]]["notes"] == [
        {"note": "Pinckneyville pressing", "sure": False, "plant": "Pinckneyville"}]
    assert asked.count(0) == 1 and 2 not in asked   # read already; two prices: whose is it?


@pytest.mark.parametrize("box, near, price", [
    ([400, 400, 600, 600], "$15", 15), ([400, 400, 600, 600], "$75", None),
    ([960, 400, 999, 600], "$15", None), ([], "$15", None)])
def test_a_price_is_read_again_where_it_stands(tmp_path, box, near, price):
    """Cut off by the picture's side, or read differently close by: no price."""
    np, cv2 = pytest.importorskip("numpy"), pytest.importorskip("cv2")
    f = tmp_path / "a.jpg"
    cv2.imwrite(str(f), np.full((200, 100, 3), 99, np.uint8))

    def ask(_, prompt):
        return json.dumps({"price": near if prompt == sn.CLOSE else "$15", "box": box,
                           "pressing": ""})
    got = sn.closer(ask, f, [], None, {})
    assert got[:2] == (price, []) and len(got[2]) == (price is not None)


def test_odd_cents_count_only_in_a_crate_priced_that_way():
    few = {"a": 3.98, "b": 10.0, "c": None}
    assert sn.whole_dollars(few, {}) == {"a": None, "b": 10.0, "c": None}
    many = {str(i): 7.99 for i in range(5)} | {"x": 10.0}
    assert sn.whole_dollars(many, {}) == many


def test_a_plant_on_the_note_picks_the_pressing_discogs_says_was_made_there():
    """Captain Fantastic, 2026-12-15: "Pinckneyville pressing" $16, not the rare brown vinyl."""
    def q(i, country="US"):
        return pressing.Pressing(id=str(i), year=1975, country=country, label="MCA", catno="",
                                 fmt="LP, Album", have=9, want=0)
    made = {"1": "", "2": "Pinckneyville", "3": "Gloversville", "4": "Pinckneyville"}
    all_ = [q(1), q(2), q(3), q(4, "Canada")]
    note = {"note": "Pinckneyvile Pressing", "sure": False, "plant": "Pinckneyvile"}
    got = pressing.noted(all_, [note], {"home_countries": ["US"]}, lambda x: made[x.id])
    assert [x.id for x in got[0]] == ["2"] and got[1] == "Pinckneyville pressing"
    assert note["sure"]
    other = {"note": "Teree Hanie Pressing", "sure": False, "plant": "Teree Hanie"}
    assert pressing.noted(all_, [other], {}, lambda x: made[x.id]) == ([], "")
    assert sn.line({"store_notes": [other]}) == ""     # nothing on Discogs says so: not shown


def test_the_closer_look_after_a_live_crate_fills_store_fields_only():
    rows = [{"t": 5.0, "crop": "a_0005.0s.jpg", "kind": "master", "id": "7", "title": "Borderline",
             "value": 2.0, "store_price": None, "store_notes": [], "store_unread": True},
            {"t": 9.0, "crop": "b_0009.0s.jpg", "kind": "read", "id": "t90", "title": "", "value": None}]
    preds = [{"t": 5.0, "crop": "a_0005.0s.jpg", "master_id": 7},
             {"t": 6.0, "crop": "c_0006.0s.jpg", "master_id": 7}]
    found = {"c_0006.0s.jpg": {"price": 8.0, "notes": [{"note": "Promo", "sure": True}]},
             "b_0009.0s.jpg": {"price": None, "notes": []}}
    assert sn.fill(rows, preds, found) == 1
    assert (rows[0]["store_price"], rows[0]["store_unread"], rows[0]["value"]) == (8.0, False, 2.0)
    assert sn.line(rows[0]) == "Promo"
    assert rows[1]["store_unread"] and rows[1]["title"] == ""


def test_live_naming_reads_stickers_without_the_model_and_the_rest_after_the_crate(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from crategoblin.web import live

    ran = []
    monkeypatch.setattr(live.subprocess, "run", lambda cmd, **kw: ran.append(cmd[3]))
    live.extras(SimpleNamespace(run_dir=lambda j: tmp_path))(SimpleNamespace(id="x", kind="lp"))
    assert ran == ["bins", "behind", "covercheck", "storenotes", "copies", "untitled", "likely", "keepers", "variants", "art"]
    ran.clear()
    live.extras(SimpleNamespace(run_dir=lambda j: tmp_path))(SimpleNamespace(id="x", kind="45"))
    assert ran[:6] == ["bins", "covercheck", "storenotes", "labelprint", "labelcheck", "onlabel"]


def test_every_command_after_a_live_crate_runs_its_function(monkeypatch, tmp_path):
    from crategoblin import cli

    for step in ("bins", "storenotes", "onlabel", "likely", "keepers", "variants", "art"):
        called = []
        monkeypatch.setattr(cli, f"cmd_{step}", lambda a, called=called: called.append(a) or 0)
        assert cli.main([step, str(tmp_path)]) == 0 and len(called) == 1, step


def test_a_price_beside_another_records_name_is_not_this_ones():
    """Basement Books, crate 8: the $16 of Tarkus, standing behind each Christmas record."""
    def note(*seen):
        return {"price": 16.0, "notes": [], "reach": 0.12, "near": 0.08,
                "beside": sn.beside(list(seen), sn.price_at(list(seen)))}
    palmer, price = ln("EMERSON, LAKE AND PALMER", y=0.30), ln("$16", y=0.34)
    title = ln("WINTER'S SOLSTICE", y=0.51)
    found = {"a.jpg": note(palmer, price, title), "b.jpg": {"price": 3.0, "notes": []}}
    winter = ("A Winter's Solstice", "Windham Hill Artists")
    crate = [("Emerson, Lake & Palmer", "Tarkus"), winter[::-1]]
    assert sn.settle(found, ["a.jpg"], *winter, crate) == {
        "store_price": None, "store_notes": [], "store_unread": True, "store_crop": ""}
    assert sn.settle(found, list(found), *winter, crate)["store_price"] == 3  # its own, elsewhere
    assert sn.settle(found, ["a.jpg"], *crate[0][::-1], crate)["store_price"] == 16
    assert sn.settle(found, ["a.jpg"], "Pictures", "Nobody Read", crate)["store_price"] == 16
    # the title at the top of its cover and its own note far below: no other record is named there
    assert sn.settle(found, ["a.jpg"], *winter, crate[1:])["store_price"] == 16
    assert sn.settle({"c.jpg": note(price, title)}, ["c.jpg"], *winter, crate)["store_price"] == 16
    old = {"a.jpg": {"price": 16.0, "notes": []}}                  # read before this was kept
    assert sn.settle(old, ["a.jpg"], *winter, crate)["store_price"] == 16


@pytest.mark.parametrize("word, text, there", [
    ("jethro", "JETHROTULL", True), ("spitfire", '"SPMFIRE', True), ("paul", "PAULA ABDUL", False),
    ("paul", "LES PAUL", True), ("grappelli", "GRAPPELLI", True), ("babys", "SINGLE", False)])
def test_a_name_is_found_where_the_reader_ran_words_together(word, text, there):
    assert sn._says(word, text) is there


def test_one_dollar_cut_by_the_pictures_side_is_not_read():
    cut = {**ln("$1"), "box": [0.96, 0.5, 0.999, 0.52]}
    assert sn.price_of([cut], {}) is None and sn.price_of([ln("$1")], {}) == 1
    assert sn.price_of([{**cut, "text": "$12"}], {}) == 12


def test_the_sticker_a_price_was_read_on(tmp_path):
    np, cv2 = pytest.importorskip("numpy"), pytest.importorskip("cv2")
    crop = "crop_0001_0014.7s.jpg"
    found = {crop: {"price": 5.0, "notes": [], "box": [0.5, 0.6, 0.6, 0.63]},
             "crop_0002_0020.0s.jpg": {"price": 5.0, "notes": []}}
    row = {"t": 14.7, "crop": "other.jpg", "store_price": 5.0}
    assert sn.sticker(row, found) == crop                            # by its moment
    assert sn.sticker({**row, "store_price": 8.0}, found) == ""      # corrected since
    assert sn.sticker({**row, "t": 20.0}, found) == ""               # its place is not known
    assert sn.settle(found, [crop])["store_crop"] == crop
    cv2.imwrite(str(tmp_path / crop), np.full((1920, 1080, 3), 99, np.uint8))
    for box in (found[crop]["box"], [0.97, 0.98, 1.0, 1.0], [0.0, 0.0, 0.05, 0.02]):
        sn.cut(tmp_path / crop, box, tmp_path / "out.jpg")
        assert cv2.imread(str(tmp_path / "out.jpg")).shape == (360, 480, 3)


def test_places_found_later_change_nothing_else(tmp_path):
    np, cv2 = pytest.importorskip("numpy"), pytest.importorskip("cv2")
    for n in "abc":
        cv2.imwrite(str(tmp_path / f"{n}.jpg"), np.zeros((200, 100, 3), np.uint8))
    had = {"a.jpg": {"price": 5.0, "notes": []}, "b.jpg": {"price": 7.0, "notes": []},
           "c.jpg": {"price": None, "notes": []}}
    read = [{"text": "$5", "conf": 0.9, "look": 0, "box": [0.1, 0.2, 0.3, 0.4]}]
    found = json.loads(json.dumps(had))
    assert sn.place(tmp_path, found, lambda f: read, {}) == 1  # b reads another price now
    assert {k: {x: y for x, y in v.items() if x != "box"} for k, v in found.items()} == had
    assert "box" in found["a.jpg"] and sn.load(tmp_path) == found


def test_a_corrected_price_is_looked_for_on_the_picture(tmp_path):
    """Put right by hand: the reader still says $5, the model is asked where the $8 stands."""
    np, cv2 = pytest.importorskip("numpy"), pytest.importorskip("cv2")
    cv2.imwrite(str(tmp_path / "a.jpg"), np.full((1920, 1080, 3), 99, np.uint8))
    read = [{"text": "$5", "conf": 0.9, "look": 0, "box": [0.1, 0.2, 0.3, 0.4]}]

    def place(near, pointed="$8"):
        found = {"a.jpg": {"price": 8.0, "notes": []}}
        said = {"tight around": {"price": pointed, "box": [500, 500, 600, 550]}}

        def ask(f, q):
            return json.dumps(next((a for k, a in said.items() if k in q), {"price": near}))
        n = sn.place(tmp_path, found, lambda f: read, {}, ask)
        return n, "box" in found["a.jpg"]
    assert place("$8") == (1, True)
    assert place("$5") == (0, False)               # read again close by: another sticker
    assert place("$8", pointed="") == (0, False)


def test_a_price_read_on_another_view_shows_that_views_sticker():
    box = [0.5, 0.6, 0.6, 0.63]
    found = {"crop_0001_0010.0s.jpg": {"price": 5.0, "notes": []},
             "crop_0002_0012.0s.jpg": {"price": 8.0, "notes": [], "box": box}}
    preds = [{"t": 10.0, "crop": "crop_0001_0010.0s.jpg", "master_id": 4, "merged_t": [12.0]}]
    row = {"t": 10.0, "kind": "master", "id": "4", "artist": "A", "title": "B",
           "crop": "crop_0001_0010.0s.jpg", "store_price": 8.0}
    assert sn.link([row], preds, found) == 1 and row["store_crop"] == "crop_0002_0012.0s.jpg"
    other = {**row, "store_price": 9.0, "store_crop": ""}
    assert sn.link([other], preds, found) == 0     # no view shows that price


def test_the_sticker_shows_by_the_price_on_the_sheet_and_the_review_card(tmp_path):
    np, cv2 = pytest.importorskip("numpy"), pytest.importorskip("cv2")
    from test_review_queue import ALICE, BOB, crate

    app, c, job, recs = crate(tmp_path)
    run, crop = app.state.store.run_dir(job), "crop_0001_0005.0s.jpg"
    cv2.imwrite(str(run / crop), np.full((1920, 1080, 3), 99, np.uint8))
    f, g = run / "ranked.json", run / sn.FILE
    f.write_text(json.dumps([{**recs[0], "crop": crop, "store_price": 5.0}, *recs[1:]]))
    g.write_text(json.dumps({crop: {"price": 5.0, "notes": [], "box": [0.5, 0.6, 0.6, 0.63]}}))
    os.utime(f, (time.time() + 5,) * 2)
    pic, pages = f"/jobs/{job}/sticker/{crop}", (f"/jobs/{job}/sheet?t=5.0", "/review")
    assert all(pic not in c.get(u, headers=ALICE).text for u in pages)      # off
    assert c.get(pic, headers=ALICE).status_code == 404
    app.state.flow.web["sticker_picture"] = True
    assert all(pic in c.get(u, headers=ALICE).text for u in pages)
    assert c.get(pic, headers=ALICE).headers["content-type"] == "image/jpeg"
    assert c.get(pic, headers=BOB).status_code == 404                       # not their crate
    assert c.get(f"/jobs/{job}/sticker/other.jpg", headers=ALICE).status_code == 404
