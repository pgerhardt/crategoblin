"""Naming a 45 by the number and a song printed on its label (identify/labelprint.py). Offline; the
labels are those of IMG_5964 and IMG_5965 (Hillcrest, 2026-12-15)."""
import json
import sqlite3

import pytest

from crategoblin.identify import labelprint
from crategoblin.price.confidence import confidence

RELEASES = [
    (4317486, 525260, "Various", "Singing The Blues / A Rose And A Baby Ruth", "Tops Records",
     "45-R297-49", "US", "Singing The Blues / A Rose And A Baby Ruth / Garden Of Eden"),
    (3273337, 710530, "Unknown Artist", "Snow White & The 7 Dwarfs / Tunes For Little People",
     "Cricket", "C-29", "US", "Snow White & The 7 Dwarfs / Tunes For Little People"),
    (12263536, 0, "Unknown Artist", "It's Marmaduke", "Kid Stuff Records", "KSR 978", "US",
     "It's Marmaduke"),
    (26039035, 0, "Anita Bryant / Jack Scott", "In My Little Corner Of The World / My True Love",
     "Oldies 45", "OL 88", "US", "In My Little Corner Of The World / My True Love"),
    (7610303, 3321928, "Anita Bryant / Sarah McLawler",
     "In My Little Corner Of The World / Babe In The Woods", "Oldies 45", "OL 88", "US",
     "In My Own Little Corner Of The World / Babe In The Woods"),
    (1780911, 608443, "Gary Lewis & The Playboys", "Where Will The Words Come From", "Liberty",
     "55933", "US", "Where Will The Words Come From / May The Best Man Win"),
    (1, 2, "Somebody", "Tunes For Little People", "Golden", "C-29", "US", "Tunes For Big People"),
]


@pytest.fixture
def dbs():
    con, sides = sqlite3.connect(":memory:"), sqlite3.connect(":memory:")
    con.execute("create table releases (release_id integer primary key, master_id, artist, title, "
                "label, catno, country, year, fmt)")
    con.execute("create table masters (master_id integer primary key, artist, title)")
    con.execute("create virtual table releases_fts using fts5(artist, title, label, catno, "
                "content='releases', content_rowid='release_id', tokenize='unicode61')")
    sides.execute("create table sides (release_id integer primary key, tracks)")
    sides.execute("create virtual table sides_fts using fts5(tracks, content='sides', "
                  "content_rowid='release_id', tokenize='unicode61')")
    for rid, mid, artist, title, label, catno, country, tracks in RELEASES:
        con.execute("insert into releases values (?,?,?,?,?,?,?,?,?)",
                    (rid, mid, artist, title, label, catno, country, 1960, '7"'))
        sides.execute("insert into sides values (?, ?)", (rid, tracks))
        if mid:
            con.execute("insert into masters values (?,?,?)", (mid, artist, title))
    con.execute("insert into releases_fts(releases_fts) values ('rebuild')")
    sides.execute("insert into sides_fts(sides_fts) values ('rebuild')")
    return con, sides


def found(dbs, text, **read):
    got = labelprint.find(*dbs, {"ocr_text": text, "vlm_read": read}, {})
    return got and got[0].id


def test_the_number_and_a_song_name_it_whatever_the_act(dbs):
    assert found(dbs, "45 RPM | 45-R297 | DAVE BURGESS | SINGING THE BLUES | 49 | "
                      "ROSE AND A BABY RUTH") == 4317486
    # side B of C-29; "It's Marmaduke" shows through the centre hole, its number does not
    assert found(dbs, "IT'S MARMADUKE | C-29B | TUNES FOR LITTLE PEOPLE | LITTLE BO PEEP",
                 label="Cricket") == 3273337
    assert found(dbs, "RECORDS | KSR 978 | IT'S MARMADUKE", label="Kid Stuff Records") == 12263536


def test_one_of_the_two_alone_names_nothing(dbs):
    assert found(dbs, "KSR 978 | SIDE TWO", label="Kid Stuff Records") is None
    assert found(dbs, "IT'S MARMADUKE", title="It's Marmaduke", label="Kid Stuff Records") is None
    assert found(dbs, "KSR 978 | IT'S MARMADUKE") is None  # nor both, with nothing else


def test_two_records_that_fit_as_well_settle_nothing(dbs):
    """Oldies 45 OL 88, IMG_5965 0:16: the other side is another song on each entry."""
    assert found(dbs, "ANITA BRYANT | IN MY LITTLE CORNER OF THE WORLD", catalog_number="OL 88",
                 label="Oldies 45") is None


def test_a_long_title_and_the_company_do_without_a_number(dbs):
    text = "THE WORDS COME FROM | WHERE WILL | LIBERTY RECORDS.INC."
    assert found(dbs, text, title="Where Will The Words Come From", label="Liberty") == 1780911
    # a title the model saw and the other reader did not is not printed for certain
    assert found(dbs, "LIBERTY", title="Where Will The Words Come From", label="Liberty") is None


def test_a_row_is_settled_and_one_the_owner_answered_is_not(dbs, tmp_path):
    run = tmp_path / "jobs" / "j" / "run"
    run.mkdir(parents=True)
    text = "KSR 978 | IT'S MARMADUKE"
    preds = [{"t": t, "crop": f"{t}.jpg", "ocr_text": text, "unnamed": "show",
              "vlm_read": {"label": "Kid Stuff Records"}} for t in (17.7, 30.0)]
    (run / "predictions_vlm.json").write_text(json.dumps(preds))
    (run / "ranked.json").write_text(json.dumps([
        {"kind": "read", "id": "x", "t": p["t"], "crop": p["crop"], "check": True} for p in preds]))
    (run / "ruled.json").write_text(json.dumps([{"t": 30.0}]))
    (e,) = labelprint.settle(run, *dbs, {})
    assert (e["release_id"], e["t"], e["print_ok"]) == (12263536, 17.7, "KSR 978")
    assert "unnamed" not in e and confidence(e, 1, {"penalty": {}}) == (1.0, [])
