"""The cover check, offline: drawn covers, a small catalog, a stubbed Discogs."""
import json
import sqlite3
from pathlib import Path

import cv2
import numpy as np
import pytest

from crategoblin import config
from crategoblin.identify import covercheck as cc

CFG = {"points": 20, "spread": 0.02, "lead": 2.0, "albums": 5}


def cover(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    im = np.full((600, 600, 3), 235, np.uint8)
    for _ in range(90):
        x, y, r = rng.integers(20, 580, 2).tolist() + [int(rng.integers(8, 45))]
        color = rng.integers(0, 220, 3).tolist()
        if rng.random() < .5:
            cv2.circle(im, (x, y), r, color, -1)
        else:
            cv2.rectangle(im, (x, y), (x + r, y + r // 2 + 4), color, -1)
    return im


def photo(im: np.ndarray, shown: float = 1.0) -> np.ndarray:
    """The cover held a little turned in a crate; `shown`: its upper part, the rest hidden."""
    out = np.full((1024, 576, 3), 120, np.uint8)
    src = np.float32([[0, 0], [600, 0], [600, 600], [0, 600]])
    dst = np.float32([[60, 300], [520, 330], [510, 780], [50, 760]])
    m = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(im, m, (576, 1024))
    mask = cv2.warpPerspective(np.full((600, 600), 255, np.uint8), m, (576, 1024)) > 0
    out[mask] = warped[mask]
    out[int(300 + 470 * shown):] = 90
    return out


def save(p: Path, im: np.ndarray) -> Path:
    cv2.imwrite(str(p), im)
    return p


def feats(p: Path, side: int = 600):
    return cc.features(p, side, {})


def test_the_right_cover_matches_and_another_does_not(tmp_path):
    seen = feats(save(tmp_path / "p.jpg", photo(cover(1))), 1024)
    right = cc.match(seen, feats(save(tmp_path / "a.jpg", cover(1))), {})
    wrong = cc.match(seen, feats(save(tmp_path / "b.jpg", cover(2))), {})
    assert cc.sure(right, CFG) and not cc.sure(wrong, CFG)
    half = feats(save(tmp_path / "h.jpg", photo(cover(1), 0.55)), 1024)
    assert cc.match(half, feats(tmp_path / "a.jpg"), {}).points >= 20


def test_two_covers_that_look_alike_settle_nothing():
    def m(points, title, centre=True):
        return cc.Match(points, .3, centre, .3), ("master", title, "A", title)

    none = m(0, "Read")
    assert cc.choose([none, m(80, "Blue"), m(30, "Red")], CFG)[1][3] == "Blue"
    assert cc.choose([none, m(80, "Blue"), m(50, "Red")], CFG) is None
    assert cc.choose([none, m(80, "Blue"), m(70, "Blue")], CFG)[1][3] == "Blue"  # entered twice
    assert cc.choose([m(50, "Read"), m(80, "Blue")], CFG)[1][3] == "Read"  # the name read wins
    assert cc.choose([none, m(80, "Behind", centre=False)], CFG) is None


@pytest.fixture
def catalog():
    con = sqlite3.connect(":memory:", check_same_thread=False)
    con.executescript("""
        create table masters (master_id integer primary key, artist, title, year, fmts);
        create table releases (release_id integer primary key, master_id, artist, title, fmt);
        create virtual table masters_fts using fts5(artist, title, content='masters',
            content_rowid='master_id');
        create virtual table releases_fts using fts5(artist, title, content='releases',
            content_rowid='release_id');
        insert into masters values (1,'The Comets','The Comets',1970,'LP'),
            (2,'The Comets','Second Orbit',1972,'LP'), (3,'The Comets','A Single',1971,'7"'),
            (4,'Comets On Fire','Blue',1990,'LP');
        insert into releases values (11,1,'The Comets','The Comets','LP'),
            (12,2,'The Comets','Second Orbit','LP'), (13,2,'The Comets','Second Orbit','LP'),
            (14,null,'The Comets','Live Promo','LP');
        insert into masters_fts(masters_fts) values ('rebuild');
        insert into releases_fts(releases_fts) values ('rebuild');""")
    return con


def test_an_acts_albums_the_title_read_first_then_most_pressed(catalog):
    got = cc.albums(catalog, "The Comets", {"LP"}, 5)
    assert [g[3] for g in got][:2] == ["Second Orbit", "The Comets"]
    assert "A Single" not in [g[3] for g in got] and "Blue" not in [g[3] for g in got]
    assert cc.albums(catalog, "The Comets", {"LP"}, 5, "live promo copy")[0][3] == "Live Promo"
    assert cc.albums(catalog, "Various", {"LP"}, 5) == []


class Discogs:
    def __init__(self):
        self.asked = []

    def master(self, i):
        self.asked.append(("master", str(i)))
        return {"images": [{"type": "primary", "uri": f"img:{i}"}]}

    def release(self, i):
        self.asked.append(("release", str(i)))
        return {}


def fetch(url):
    return cv2.imencode(".jpg", cover(int(url.split(":")[1])))[1].tobytes()


def crate(tmp_path, shown: int, title="The Comets", mid=1):
    run = tmp_path / "jobs" / "j1" / "run"
    run.mkdir(parents=True)
    save(run / "crop_0001_0002.0s.jpg", photo(cover(shown)))
    row = {"t": 2.04, "crop": "crop_0001_0002.0s.jpg", "kind": "master", "id": mid, "check": True,
           "artist": "The Comets", "title": title, "why": ["no title read"], "store_price": 6.0}
    (run / "ranked.json").write_text(json.dumps([row]))
    (run / "predictions_vlm.json").write_text(json.dumps([{
        "t": 2.04, "crop": row["crop"], "artist": "The Comets", "title": title, "master_id": mid,
        "method": "vlm", "vlm_read": {"artist": "THE COMETS", "title": ""}}]))
    return run


def settle(run, con, tmp_path, client):
    return cc.settle(run, con, client, {"LP"}, CFG, tmp_path / "covers", fetch, lambda s: None)


def test_the_name_read_is_made_sure_with_one_request(tmp_path, catalog):
    run, client = crate(tmp_path, 1), Discogs()
    got = settle(run, catalog, tmp_path, client)
    assert got[0]["master_id"] == 1 and got[0]["cover_ok"] >= 60
    assert client.asked == [("master", "1")]
    assert json.loads((run / cc.FILE).read_text())["2.0"]["same"] is True


def test_the_cover_picks_the_right_album_and_the_row_keeps_its_place(tmp_path, catalog):
    run = crate(tmp_path, 2)
    got = settle(run, catalog, tmp_path, Discogs())
    assert (got[0]["master_id"], got[0]["title"]) == (2, "Second Orbit")
    priced = [{"t": 2.04, "kind": "master", "id": "2", "title": "Second Orbit", "check": False,
               "value": 12.0, "score": 12.0, "store_price": None}]
    assert cc.put_back(run, priced, got) == 1
    cc.remember(run, got)
    kept = json.loads((run / "predictions_vlm.json").read_text())[0]
    assert (kept["master_id"], kept["t"], "row" in kept) == (2, 2.04, False) and kept["cover_ok"]
    row = json.loads((run / "ranked.json").read_text())[0]
    assert (row["title"], row["check"], row["store_price"], row["t"]) == ("Second Orbit", False,
                                                                          6.0, 2.04)


def test_a_cover_nobody_knows_changes_nothing(tmp_path, catalog):
    assert settle(crate(tmp_path, 9), catalog, tmp_path, Discogs()) == []


def test_a_row_the_owner_ruled_on_is_left_alone(tmp_path, catalog):
    run = crate(tmp_path, 2)
    got = settle(run, catalog, tmp_path, Discogs())
    with sqlite3.connect(tmp_path / "jobs.db") as db:
        db.execute("create table ratings (job, rkey)")
        db.execute("insert into ratings values ('j1', '2.0')")
    priced = [{"kind": "master", "id": "2", "title": "Second Orbit", "check": False, "t": 2.04}]
    assert cc.put_back(run, priced, got) == 0
    assert settle(run, catalog, tmp_path, Discogs()) == []


def test_a_matched_cover_leaves_no_doubt_about_the_name():
    from crategoblin.price.confidence import confidence
    assert confidence({"cover_ok": 80, "method": "vlm"}, 1, {"penalty": {}}) == (1.0, [])


def test_a_cover_that_shows_only_along_the_top_is_the_record_behind():
    assert not cc.sure(cc.Match(27, .16, True, .17, .32), {})
    assert cc.sure(cc.Match(27, .16, True, .17, .43), {})


def test_singles_are_left_to_their_labels():
    cfg = config.load()
    assert not config.for_kind({**cfg, "cover_check": {**cfg["cover_check"], "enabled": True}},
                               "45")["cover_check"]["enabled"]


def test_a_row_without_its_own_reading_is_compared_by_the_name_it_shows(tmp_path, catalog):
    run = crate(tmp_path, 2)
    (run / "predictions_vlm.json").write_text("[]")  # kept from an earlier reading
    row = json.loads((run / "ranked.json").read_text())[0]
    (run / "ranked.json").write_text(json.dumps([{**row, "kind": "read", "id": None}]))
    assert settle(run, catalog, tmp_path, Discogs())[0]["master_id"] == 2


def test_a_title_read_is_looked_up_whoever_it_is_filed_under(monkeypatch):
    from crategoblin.identify import catalog

    found = catalog.Candidate("master", 7, "Dick Example", "Long Road Home", 1974, 90.0)
    monkeypatch.setattr(catalog, "search", lambda con, q, *a: [found] if q == "Long Road Home"
                        else [])
    monkeypatch.setattr(catalog, "by_catno", lambda con, n, *a: [catalog.Candidate(
        "release", 9, "Two Guitars", "Side By Side", 1976, 100.0)] if n == "APL1-1167" else [])
    monkeypatch.setattr(cc, "albums", lambda *a: [])
    e = {"claude_read": {"artist": "Richard Example", "title": "Long Road Home"},
         "ocr_text": "RCA | STEREO APL1-1167"}
    assert [c[:2] for c in cc.candidates(None, e, {"LP"}, {})] == [("master", "7"),
                                                                  ("release", "9")]


def test_an_album_found_by_a_pressing_carries_its_own_name(catalog):
    assert cc.own_name(catalog, "2")[1] == "Second Orbit"
    assert cc.own_name(catalog, "999999") is None


def test_a_record_read_from_under_another_takes_in_its_unsure_second_view(tmp_path):
    run = tmp_path / "jobs" / "j1" / "run"
    run.mkdir(parents=True)
    second = {"t": 8.0, "crop": "b.jpg", "kind": "master", "id": "2", "check": True}
    far = {**second, "t": 60.0, "crop": "c.jpg"}
    (run / "ranked.json").write_text(json.dumps(
        [{"t": 7.5, "crop": "a.jpg", "kind": "master", "id": "1", "check": False}, second, far]))
    e = {"t": 7.5, "row": "7.5", "crop": "a.jpg", "master_id": 2, "behind": "x", "join": 10.0}
    new = {"kind": "master", "id": "2", "title": "Second Orbit", "check": False, "score": 1.0}
    assert cc.put_back(run, [new], [e]) == 1
    rows = {r["t"]: r for r in json.loads((run / "ranked.json").read_text())}
    assert set(rows) == {7.5, 7.6, 60.0} and rows[7.5]["sightings"] == 2
    assert rows[7.6]["id"] == "1"  # the one behind, listed nowhere else


def test_the_rarest_words_find_an_entry_whatever_field_they_are_in(tmp_path):
    """"SHURE / TEST / RECORD" is a label and half a title by "No Artist"; a title half in
    another spelling still shares its rare words."""
    from crategoblin.identify import catalog

    con = sqlite3.connect(tmp_path / "c.db")
    con.executescript(catalog.SCHEMA)
    con.executemany("INSERT INTO masters VALUES (?,?,?,?,?,?)", [
        (1, "No Artist", "Valle De La Locomotora De Vapor", 1964, 11, "LP"),
        (2, "Someone", "Vapor Trails", 1990, 12, "LP")])
    con.executemany("INSERT INTO releases VALUES (?,?,?,?,?,?,?,?,?)", [
        (11, 1, "No Artist", "Valle De La Locomotora De Vapor", "Mobile Fidelity", "MF 14", "US",
         1964, "LP"),
        (12, None, "No Artist", "An Audio Obstacle Course", "Shure", "TTR 101 Test", "US", 1967,
         "LP")])
    for t in ("masters", "releases"):
        con.execute(f"INSERT INTO {t}_fts({t}_fts) VALUES ('rebuild')")
    con.commit()
    con.close()
    cat = catalog.connect(tmp_path / "c.db", ["LP"])

    def ids(*texts, **kw):
        return [(c.kind, c.id) for c in catalog.by_words(cat, texts, **kw)]

    assert ids("VALLE DEL LOCOMOTORA DE VAPOR") == [("master", 1)]  # its pressing, as the album
    assert ids("SHURE", "TEST", "RECORD") == [("release", 12)]
    assert ids("SHURE", "TEST", leave=["Test"]) == []  # a divider's tab behind it
    assert ids("VAPOR", "STEREO") == []  # one word says nothing


def test_an_album_found_by_its_print_alone(tmp_path, catalog):
    """Named by it, unless the crate lists that album anyway: then it stands behind this one."""
    run = crate(tmp_path, 4, title="", mid=None)
    row = json.loads((run / "ranked.json").read_text())[0] | {"kind": "read", "artist": "",
                                                               "id": "t20"}
    (run / "ranked.json").write_text(json.dumps([row]))
    (run / "predictions_vlm.json").write_text(json.dumps([{
        "t": 2.04, "crop": row["crop"], "ocr_text": "COMETS | BURNING FIRE"}]))

    def names(**kw):
        got = cc.settle(run, catalog, Discogs(), {"LP"}, {**CFG, "by_words": 8, **kw},
                        tmp_path / "covers", fetch, lambda s: None)
        return [e["master_id"] for e in got]

    assert names() == [4] and names(by_words=0) == [] and names(by_words_points=9999) == []
    other = {**row, "t": 9.0, "kind": "master", "id": "4", "check": False, "crop": "x.jpg"}
    (run / "ranked.json").write_text(json.dumps([row, other]))
    assert names() == []


def test_a_jacket_every_record_of_a_series_shares_names_none_of_them():
    e = {"ocr_text": "Music | Treasures | of the | World", "vlm_read": {
        "artist": "Various", "title": "Music Treasures of the World"}}
    assert not cc.names_it(e, ("release", "1", "Various", "Prokofiev/Wagner/Brahms"))
    assert cc.names_it(e, ("release", "2", "Various", "The World's Great Music Treasures"))
    seven = {"ocr_text": "steveWINWOODjimCAPALDI", "vlm_read": {"artist": "Steve Winwood",
                                                                  "title": "Welcome to the"}}
    assert cc.names_it(seven, ("master", "3", "Traffic", "Welcome To The Canteen"))


def test_the_record_behind_keeps_a_row_when_the_one_in_front_takes_its_picture(tmp_path):
    """Crate 8: Ruben & The Jets stood at the back and was never looked at by itself."""
    run = tmp_path / "jobs" / "j1" / "run"
    run.mkdir(parents=True)
    (run / "a.jpg").write_bytes(b"picture")
    back = {"t": 7.5, "crop": "a.jpg", "kind": "master", "id": "1", "title": "Back", "check": False,
            "value": 9.0, "store_price": 20.0}
    (run / "ranked.json").write_text(json.dumps([back]))
    e = {"t": 7.5, "row": "7.5", "crop": "a.jpg", "master_id": 2, "behind": "x", "join": 10.0}
    new = {"kind": "master", "id": "2", "title": "Front", "check": False, "score": 1.0}
    assert cc.put_back(run, [new], [e]) == 1
    rows = {r["t"]: r for r in json.loads((run / "ranked.json").read_text())}
    assert (rows[7.5]["title"], rows[7.5]["store_price"]) == ("Front", 20.0)
    assert (rows[7.6]["title"], rows[7.6]["value"], "store_price" in rows[7.6]) == (
        "Back", 9.0, False)
    assert (run / rows[7.6]["crop"]).read_bytes() == b"picture"
    # listed elsewhere already: not twice
    (run / "ranked.json").write_text(json.dumps([back, {**back, "t": 90.0, "crop": "b.jpg"}]))
    cc.put_back(run, [new], [e])
    assert [r["t"] for r in json.loads((run / "ranked.json").read_text())
            if r["title"] == "Back"] == [90.0]
    # a wrong name put right (scripts/rollout.py) is gone for good
    (run / "ranked.json").write_text(json.dumps([back]))
    cc.put_back(run, [new], [{**e, "behind": True}])
    assert [r["title"] for r in json.loads((run / "ranked.json").read_text())] == ["Front"]


def test_an_uploaded_videos_predictions_keep_the_record_behind_too(tmp_path):
    (tmp_path / "a.jpg").write_bytes(b"picture")
    front = {"crop": "a.jpg", "t": 7.5, "title": "Front", "master_id": 2, "behind": "x"}
    was = {"crop": "a.jpg", "t": 7.5, "title": "Back", "master_id": 1}
    preds = [front]
    cc.stand_apart(tmp_path, preds, [was])
    assert [(p["title"], p["t"], p["crop"]) for p in preds] == [
        ("Front", 7.5, "a.jpg"), ("Back", 7.6, "behind_a.jpg")]
    cc.stand_apart(tmp_path, preds, [was])
    assert len(preds) == 2


def test_other_pictures_are_looked_at_only_when_switched_on_and_never_a_discs(tmp_path):
    label = np.full((600, 600, 3), 15, np.uint8)
    cv2.circle(label, (300, 300), 285, (60, 60, 200), -1)
    cv2.circle(label, (300, 300), 12, (250, 250, 250), -1)
    pics = {"first": cover(5), "sleeve": cover(1), "label": label}

    class Client:
        def master(self, rid):
            return {"images": [{"uri": u, "type": "secondary"} for u in pics]}

    asked = []

    def get(url):
        asked.append(url)
        return cv2.imencode(".jpg", pics[url])[1].tobytes()

    p, name = save(tmp_path / "p.jpg", photo(cover(1))), ("master", "7", "A", "B")
    assert cc.check(p, [name], cc.Covers(Client(), tmp_path / "x", CFG, get), CFG) is None
    assert asked == ["first"]
    on = {**CFG, "all_pictures": True}
    covers = cc.Covers(Client(), tmp_path / "x", on, get)
    assert cc.check(p, [name], covers, on)[1] == name
    assert [f.name for f in covers.others("master", "7")] == ["master-7-1.jpg"]


def test_a_strip_is_an_albums_when_no_other_album_of_the_act_has_it(tmp_path):
    p = save(tmp_path / "p.jpg", photo(cover(1), 0.55))
    name, other = ("master", "1", "A", "A"), ("master", "2", "A", "B")
    assert not cc.strip_of(p, name, [other], tmp_path, CFG)   # its cover was never fetched
    save(tmp_path / "master-1.jpg", cover(1))
    save(tmp_path / "master-2.jpg", cover(2))
    assert cc.strip_of(p, name, [other, ("master", "3", "A", "C")], tmp_path, CFG)
    assert not cc.strip_of(p, other, [name], tmp_path, CFG)
    save(tmp_path / "master-2.jpg", cover(1))                  # one look for both
    assert not cc.strip_of(p, name, [other], tmp_path, CFG)


def test_a_second_look_is_compared_with_the_sure_record_beside_it(tmp_path, catalog):
    """Its act misread, its title hidden: only the neighbour's cover can settle it."""
    run = crate(tmp_path, 2, title="Blue", mid=4)
    row = json.loads((run / "ranked.json").read_text())[0]
    by = {"t": 4.0, "crop": "b.jpg", "kind": "master", "id": "2", "check": False,
          "artist": "The Comets", "title": "Second Orbit"}
    (run / "ranked.json").write_text(json.dumps([{**row, "artist": "Com It"}, by]))
    e = json.loads((run / "predictions_vlm.json").read_text())[0]

    def told(seconds, reach=0.47, **read):
        (run / "predictions_vlm.json").write_text(json.dumps([
            {**e, "vlm_read": {"artist": "COM IT", "title": "", **read}, "ocr_text": "ORBIT"}]))
        return [g["title"] for g in cc.settle(
            run, catalog, Discogs(), {"LP"}, {**CFG, "second_look_seconds": seconds,
                                                "second_look_reach": reach},
            tmp_path / "covers", fetch, lambda s: None)]
    assert told(0) == [] and told(1) == []       # off; too far away
    assert told(6) == ["Second Orbit"]
    assert told(6, title="BLUE") == []           # it says itself what it is
    assert told(6, reach=1.1) == []              # its cover ends higher up: it stands behind
    far, views = {**by, "t": 12.0}, [{"t": 12.0, "master_id": 2, "merged_t": [4.0]}]
    assert cc.beside(row, [far], 6) == []
    assert cc.beside(row, [far], 6, views)[0][1] == "2"  # by its other view


def test_the_number_on_the_cover_tells_an_acts_albums_apart(tmp_path):
    from crategoblin.identify import catalog

    con = sqlite3.connect(tmp_path / "c.db")
    con.executescript(catalog.SCHEMA)
    con.executemany("INSERT INTO masters VALUES (?,?,?,?,?,?)", [
        (1, "Ann Example", "The Examples", 1981, 11, "LP"),
        (2, "Ann Example And The Examples", "Second One", 1982, 12, "LP"),
        (3, "Somebody Else", "Other", 1982, 13, "LP")])
    con.executemany("INSERT INTO releases VALUES (?,?,?,?,?,?,?,?,?)", [
        (11, 1, "Ann Example", "The Examples", "X", "5E-524", "US", 1981, "LP"),
        (12, 2, "Ann Example And The Examples", "Second One", "X", "60178", "US", 1982, "LP"),
        (13, 3, "Somebody Else", "Other", "Y", "70001", "US", 1982, "LP")])
    for t in ("masters", "releases"):
        con.execute(f"INSERT INTO {t}_fts({t}_fts) VALUES ('rebuild')")
    con.commit()
    con.close()
    cat = catalog.connect(tmp_path / "c.db", ["LP"])
    e = {"artist": "Ann Example", "title": "The Examples", "master_id": 1, "crop": "a.jpg",
         "t": 2.0, "vlm_read": {"artist": "Ann Example", "title": "and The Examples"}}

    def told(text):
        hit = cc.numbered(cat, {**e, "ocr_text": text}, {"LP"}, {})
        return hit and hit[3]
    assert told("STEREO | 60178") == "Second One"
    assert told("STEREO | 60178 | 5E-524") is None    # its own number is there too
    assert told("STEREO | 70001") is None             # another act's
    assert told("1982 | $7") is None
    row = {"t": 2.0, "crop": "a.jpg", "kind": "master", "id": "1", "artist": "Ann Example",
           "title": "The Examples", "check": False}
    preds = {"a.jpg": {**e, "ocr_text": "60178"}}
    got = cc.by_number(cat, [row], preds, set(), {"LP"}, {}, None)
    assert [(g["master_id"], g["row"]) for g in got] == [(2, "2.0")]
    assert cc.by_number(cat, [row], preds, {"2.0"}, {"LP"}, {}, None) == []  # ruled on
    new = {"kind": "master", "id": "2", "title": "Second One", "check": False, "score": 1.0}
    run = tmp_path / "jobs" / "j1" / "run"
    run.mkdir(parents=True)
    (run / "ranked.json").write_text(json.dumps([row]))
    assert cc.put_back(run, [new], got) == 1          # a sure row too
    assert json.loads((run / "ranked.json").read_text())[0]["title"] == "Second One"


def test_the_act_read_may_be_a_title(tmp_path):
    from crategoblin.identify import catalog

    con = sqlite3.connect(tmp_path / "c.db")
    con.executescript(catalog.SCHEMA)
    con.execute("INSERT INTO masters VALUES (1,'The Others','Cruising With Annie & The Ex',1968,"
                "11,'LP')")
    con.execute("INSERT INTO masters_fts(masters_fts) VALUES ('rebuild')")
    con.commit()
    con.close()
    cat = catalog.connect(tmp_path / "c.db", ["LP"])
    e = {"artist": "Annie & The", "vlm_read": {"artist": "Annie & The", "title": ""}}
    assert ("master", "1") in [n[:2] for n in cc.candidates(cat, e, {"LP"},
                                                            {"act_as_title": True})]
    assert cc.candidates(cat, {**e, "vlm_read": {"artist": "Annie & The", "title": "So"}}, {"LP"},
                         {"act_as_title": True, "title_matches": 0}) == []


def test_a_kept_row_counts_its_title_as_read():
    name = ("master", "1", "Peter Example", "Lonely Hearts Soundtrack")
    e = {"artist": "The Others", "title": "Lonely Hearts"}
    assert cc.names_it(e, name)
    assert not cc.names_it({**e, "vlm_read": {"artist": "The Others", "title": ""}}, name)


def test_the_same_copy_is_told_by_its_own_photo(tmp_path):
    """Few points on the cover: two albums of one act share a logo. The other photo settles it."""
    def shelf(im, seed):
        rng = np.random.default_rng(seed)
        for _ in range(60):  # the same crate around both
            x, y = int(rng.integers(0, 560)), int(rng.integers(800, 1010))
            cv2.circle(im, (x, y), 9, rng.integers(0, 255, 3).tolist(), -1)
        return im
    flat = save(tmp_path / "c.jpg", cover(1))
    first = save(tmp_path / "1.jpg", shelf(photo(cover(1)), 5))
    again = save(tmp_path / "2.jpg", shelf(photo(cover(1), 0.6), 5))
    other = save(tmp_path / "3.jpg", shelf(photo(cover(2)), 5))
    assert cc.same_copy(again, first, flat, CFG)
    assert not cc.same_copy(other, first, flat, CFG)      # the crate around does not count
    assert not cc.same_copy(again, other, flat, CFG)      # that photo does not show the cover


def test_a_second_look_is_told_by_the_photo_when_only_the_act_was_read(tmp_path, catalog):
    """A self-titled guess beside the sure album of that act: its photo shows the same record."""
    run = crate(tmp_path, 2, title="The Comets", mid=1)
    row = json.loads((run / "ranked.json").read_text())[0]
    by = {"t": 4.0, "crop": "b.jpg", "kind": "master", "id": "2", "check": False,
          "artist": "The Comets", "title": "Second Orbit"}
    (run / "ranked.json").write_text(json.dumps([row, by]))
    save(run / "b.jpg", photo(cover(2)))

    def told(share, seconds=5, by=by):
        (run / "ranked.json").write_text(json.dumps([row, by]))
        # the cover itself is out of reach here (points): only the other photo can tell
        return [g["title"] for g in cc.settle(
            run, catalog, Discogs(), {"LP"}, {**CFG, "points": 10 ** 6, "again_share": share,
                                                "again_seconds": seconds},
            tmp_path / "covers", fetch, lambda s: None)]
    assert told(0) == []                                  # off
    assert told(0.25) == ["Second Orbit"]
    assert told(0.25, seconds=1) == []                    # too far apart
    assert told(0.25, by={**by, "artist": "Someone Else"}) == []  # another act's record
    save(run / "b.jpg", photo(cover(3)))                  # that photo shows another cover
    assert told(0.25) == []


def test_a_wider_search_only_proposes_and_the_cover_decides(tmp_path, catalog, monkeypatch):
    """The words were misread: nothing to compare until Fix match's search is asked."""
    run = crate(tmp_path, 4, title="", mid=None)
    row = json.loads((run / "ranked.json").read_text())[0] | {"kind": "read", "artist": "", "id": "t"}
    (run / "ranked.json").write_text(json.dumps([row]))
    (run / "predictions_vlm.json").write_text(json.dumps([{
        "t": 2.04, "crop": row["crop"], "vlm_read": {"artist": "", "title": "BURNING FLRE"}}]))
    monkeypatch.setattr(cc, "own_name", lambda *_: None)
    monkeypatch.setattr(cc, "candidates", lambda *_: [])  # the words lead to no album
    asked = []

    def told(points, *albums):
        def propose(reads, _text):
            asked.append(reads)
            return list(albums)
        return [g["master_id"] for g in cc.settle(
            run, catalog, Discogs(), {"LP"}, {**CFG, "loose_points": points}, tmp_path / "covers",
            fetch, lambda s: None, propose=propose)]
    right, wrong = ("master", "4", "Other", "Burning Fire"), ("master", "2", "Other", "Burning Out")
    assert told(20, wrong, right) == [4] and asked[0] == [("", "BURNING FLRE")]
    assert told(20, wrong) == []
    assert told(5000, right) == []                                    # too few points agree
    assert told(20, ("master", "4", "Other", "Nothing Alike")) == []  # no word of it was read
    series = ("master", "4", "Other", "Burning Fire: Nutcracker Suite And Favorite Waltzes")
    assert told(20, series) == []                   # one jacket, many records
    (run / "ranked.json").write_text(json.dumps([row | {
        "kind": "master", "id": "1", "artist": "Band", "title": "Piano Panorama"}]))
    assert told(20, right) == []                    # the row's own record may stand behind this one
    (run / "ranked.json").write_text(json.dumps([row | {
        "kind": "master", "id": "1", "artist": "Band", "title": "Burning Fire"}]))
    assert told(20, right) == [4]                   # the same title, another act's


def test_a_few_points_on_its_own_cover_end_the_doubt_about_a_name_read(tmp_path):
    for n in range(1, 6):
        save(tmp_path / f"master-{n}.jpg", cover(n))
    p = save(tmp_path / "p.jpg", photo(cover(1), 0.6))
    names = [("master", str(n), "The Comets", f"No. {n}") for n in range(1, 6)]
    on = {**CFG, "few_points": 8}
    assert cc.few(p, names, tmp_path, on).points >= 8
    assert cc.few(p, names, tmp_path, CFG) is None                   # off
    assert cc.few(p, [names[1], names[0], *names[2:]], tmp_path, on) is None  # another's cover
    assert cc.few(p, names[:3], tmp_path, on) is None                # too few to tell it from
    top = save(tmp_path / "t.jpg", photo(cover(1), 0.3))
    assert cc.few(top, names, tmp_path, on) is None                  # it stands behind


def test_a_neighbour_undoes_nothing_the_first_look_settles(tmp_path, catalog, monkeypatch):
    """One picture on two entries: the closer to what was read wins, neighbours or not."""
    run = crate(tmp_path, 2, title="", mid=None)
    row = json.loads((run / "ranked.json").read_text())[0] | {"kind": "read", "artist": "", "id": "t"}
    by = {"t": 4.0, "crop": "b.jpg", "kind": "master", "id": "3", "check": False,
          "artist": "Others", "title": "Elsewhere"}
    (run / "ranked.json").write_text(json.dumps([row, by]))
    (run / "predictions_vlm.json").write_text(json.dumps([{
        "t": 2.04, "crop": row["crop"], "vlm_read": {"artist": "", "title": "ORBIT"}}]))

    class Twice(Discogs):
        def master(self, i):
            return super().master(2 if str(i) == "7" else i)
    entries = [("master", "2", "X", "Second Orbit"), ("master", "7", "X", "Orbit And Others")]
    monkeypatch.setattr(cc, "own_name", lambda *_: None)
    monkeypatch.setattr(cc, "candidates", lambda _c, _e, _k, _cfg, near=(): [*near, *entries])
    for seconds in (0, 6):
        got = cc.settle(run, catalog, Twice(), {"LP"}, {**CFG, "second_look_seconds": seconds},
                        tmp_path / "covers", fetch, lambda s: None)
        assert [g["master_id"] for g in got] == [2]


def test_an_act_read_without_a_title_is_compared_with_every_album_of_it(tmp_path, catalog, monkeypatch):
    monkeypatch.setattr("crategoblin.identify.catalog.search", lambda *a, **k: [])
    run = crate(tmp_path, 14, title="", mid=None)  # its cover: Live Promo, far down the list
    row = json.loads((run / "ranked.json").read_text())[0] | {"kind": "read", "id": "t"}

    class Shop(Discogs):
        release = Discogs.master

    def named(**cfg):
        got = cc.settle(run, catalog, Shop(), {"LP"}, {**CFG, "albums": 1, **cfg},
                        tmp_path / "covers", fetch, lambda s: None)
        return [g["release_id"] for g in got]

    def rows(*more, **row_is):
        (run / "ranked.json").write_text(json.dumps([row | row_is, *more]))
    rows()
    assert named() == []
    assert named(every_album=70) == [14]
    assert named(every_album=70, every_points=5000) == []
    assert named(every_album=70, every_reach=0.99) == []
    rows({**row, "t": 30.0, "kind": "release", "id": "14", "title": "Live Promo", "check": False})
    assert named(every_album=70) == []  # the crate has it: it stands behind this one
    rows(kind="master", id="2", title="Second Orbit")
    read = json.loads((run / "predictions_vlm.json").read_text())
    read[0]["vlm_read"]["title"] = "SECOND ORBIT"
    (run / "predictions_vlm.json").write_text(json.dumps(read))
    assert named(every_album=70) == []  # its title was read: another album stands behind


def test_an_acts_shared_albums_and_a_misspelt_act(catalog):
    catalog.execute("insert into masters values (5,'Franz Liszt, Anna Bach','Sonata',1960,'LP')")
    catalog.execute("insert into masters_fts(masters_fts) values ('rebuild')")

    def got(act, **kw):
        return [a[3] for a in cc.albums(catalog, act, {"LP"}, 9, **kw)]
    assert got("Anna Bach") == [] and got("Anna Bach", parts=True) == ["Sonata"]
    assert got("The Comits") == []
    assert set(got("The Comits", parts=True)) == {"Second Orbit", "The Comets", "Live Promo"}


def test_a_title_read_is_compared_with_the_covers_of_its_pressings(tmp_path, catalog, monkeypatch):
    """The album's own picture is another country's cover; the US pressing has this one."""
    monkeypatch.setattr("crategoblin.identify.catalog.search", lambda *a, **k: [])
    catalog.execute("alter table releases add column country")
    catalog.execute("update releases set country = 'US' where release_id = 13")
    run = crate(tmp_path, 13, title="Second Orbit", mid=2)
    read = json.loads((run / "predictions_vlm.json").read_text())
    read[0]["vlm_read"]["title"] = "SECOND ORBIT"
    (run / "predictions_vlm.json").write_text(json.dumps(read))
    client = Discogs()
    client.release = client.master

    def named(**cfg):
        got = cc.settle(run, catalog, client, {"LP"}, {**CFG, **cfg}, tmp_path / "covers", fetch,
                        lambda s: None)
        return [(g["master_id"], g["release_id"], g["title"]) for g in got]
    assert named() == []
    assert named(pressings=1) == [(2, None, "Second Orbit")]   # the US one comes first
    assert named(pressings=8, pressing_points=5000) == []
    assert named(pressings=8, pressing_reach=0.99) == []       # it stands behind
    rows = json.loads((run / "ranked.json").read_text())
    for far, want in ((2.0, 1), (50.0, 0)):  # already listed: a second look only seconds apart
        (run / "ranked.json").write_text(json.dumps([*rows, {
            **rows[0], "id": "2", "t": 2.04 + far, "crop": "x.jpg", "check": False}]))
        assert len(named(pressings=8, second_look_seconds=6)) == want
    orbit = [("release", "13", "", ""), ("master", "2", "The Comets", "Second Orbit"),
             ("master", "2", "The Comets", "2nd Orbit")]
    assert [p[1] for p in cc.pressings(catalog, {"title": "Second Orbit"}, orbit, {"LP"}, 8)
            ] == ["12"]                                        # none is compared twice
    assert cc.pressings(catalog, {"title": "Blue"}, [("master", "2", "The Comets", "Second Orbit")],
                        {"LP"}, 8) == []                               # its title was not read
