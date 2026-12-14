"""Album grouping, price format, plain progress words and job titles."""
import sqlite3
from datetime import UTC
from types import SimpleNamespace

from crategoblin.price import rank
from crategoblin.price.album import same_title, siblings
from crategoblin.web.app import listed_as, title_of
from crategoblin.web.words import plain

CFG = {"title_ratio": 90, "artist_overlap": 0.6, "max_entries": 8, "fts_candidates": 300}


def _catalog(rows):
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE masters (master_id INTEGER PRIMARY KEY, artist TEXT, title TEXT)")
    con.execute("CREATE VIRTUAL TABLE masters_fts USING fts5(artist, title, "
                "content='masters', content_rowid='master_id', tokenize='unicode61 remove_diacritics 2')")
    con.executemany("INSERT INTO masters VALUES (?, ?, ?)", rows)
    con.execute("INSERT INTO masters_fts(masters_fts) VALUES ('rebuild')")
    return con


def test_duplicate_masters_of_one_album_are_one_group_whichever_is_named():
    con = _catalog([
        (574303, "Jacques Offenbach - Boston Pops Orchestra, Arthur Fiedler", "Gaîté Parisienne"),
        (1918161, "Jacques Offenbach - Arthur Fiedler, Boston Pops Orchestra", "Gaité Parisienne"),
        (2207944, "Boston Pops Orchestra, Arthur Fiedler", "Offenbach Gaite Parisienne Excerpts"),
        (5, "Jacques Offenbach", "Gaîté Parisienne"),                  # another conductor
        (6, "Boston Pops Orchestra, Arthur Fiedler", "Gaîté Parisienne / Les Patineurs"),
    ])
    group = {574303, 1918161, 2207944}
    for m in group:
        got = siblings(con, m, CFG)
        assert got[0] == m and set(got) == group


def test_compilations_are_never_grouped_by_title():
    con = _catalog([(1, "Various", "Carousel"), (2, "Various", "Carousel")])
    assert siblings(con, 1, CFG) == [1]


def test_different_volumes_and_numbers_are_different_albums():
    assert not same_title("the singing ranger", "the singing ranger volume 2", "", "", CFG)
    assert not same_title("20 solid gold hits", "30 solid gold hits", "", "", CFG)
    assert not same_title("best of hank thompson", "best of the best of hank thompson",
                          "hank thompson", "hank thompson", CFG)
    assert same_title("flower drum song", "the flower drum song", "", "", CFG)


def test_album_price_is_the_median_over_its_entries():
    prices = {"574303": 23.95, "1918161": 0.53, "2207944": 5.99}

    class FakeClient:
        def master(self, mid):
            return {"main_release": f"r{mid}", "lowest_price": None, "num_for_sale": 3}

        def marketplace_stats(self, rid):
            return {"lowest_price": {"value": prices[rid[1:]]}, "num_for_sale": 1}

        def get(self, path, params=None):  # /masters/<id>/versions: its one pressing
            return {"versions": [{"id": "r" + path.split("/")[2], "major_formats": ["Vinyl"]}]}

    con = _catalog([
        (574303, "Arthur Fiedler", "Gaîté Parisienne"),
        (1918161, "Arthur Fiedler", "Gaité Parisienne"),
        (2207944, "Arthur Fiedler", "Gaite Parisienne Excerpts"),
    ])
    for mid in prices:
        p = rank.Priced(0, "Arthur Fiedler", "Gaîté Parisienne", "master", mid)
        rank.lookup(FakeClient(), p, set(), con, CFG)
        assert (p.value, p.album_entries) == (5.99, 3)
        assert "median" in p.source


def test_fold_keeps_the_surer_then_more_seen_then_lower_id():
    a = rank.Priced(10, "X", "Y", "master", "900", value=24, conf=0.9)
    b = rank.Priced(11, "X", "Y", "master", "100", value=6, conf=0.9)
    assert min((a, b), key=rank._fold_order) is b
    a.sightings = 2
    assert min((a, b), key=rank._fold_order) is a
    b.conf = 0.95
    assert min((a, b), key=rank._fold_order) is b


def test_prices_are_whole_dollars():
    assert [rank.money(v) for v in (None, 0.25, 0.99, 5.99, 8.0, 11.4, 1234.5)] == \
        ["—", "<$1", "$1", "$6", "$8", "$11", "$1,234"]


def test_progress_lines_in_plain_words():
    assert plain("segments so far: 23") == "Finding records… 23 so far"
    assert plain("59 segments -> /x/predictions.json") == "Found 59 records"
    assert plain("ocr: 25/59") == "Naming 25 of 59"
    assert plain("named 37/45 crops (ocr 17, vlm 20) in 155.0s") == "Named 37 of 45"
    assert plain("priced 10/39 (0 requests)") == "Pricing 10 of 39"
    assert plain("[W:onnxruntime] CUDAExecutionProvider") is None


def test_job_title_from_filming_date():
    from datetime import datetime

    when = datetime(2026, 12, 11, 11, 54, tzinfo=UTC).timestamp()
    assert title_of(SimpleNamespace(name="IMG_5926.MOV", recorded=when)) == "Dec 11, 11:54 am"
    assert title_of(SimpleNamespace(name="IMG_5926.MOV", recorded=None)) == "IMG_5926.MOV"
    assert listed_as(SimpleNamespace(name="IMG_5926.MOV", recorded=when)) == "IMG_5926 · Dec 11, 11:54 am"
    assert listed_as(SimpleNamespace(name="IMG_5926.MOV", recorded=None)) == "IMG_5926"


def test_fold_uses_catalog_credits_when_shown_artists_differ():
    a = rank.Priced(47.0, "Arthur Fiedler, Boston Pops Orchestra", "Gaite Parisienne",
                    "master", "865334", value=5.22, conf=0.7)
    b = rank.Priced(47.9, "Jacques Offenbach", "Gaîté Parisienne", "master", "421598",
                    value=2.56, conf=1.0)
    credits = {"865334": "Jacques Offenbach / Gioacchino Rossini - Boston Pops Orchestra, "
                         "Arthur Fiedler",
               "421598": "Jacques Offenbach / Giacomo Meyerbeer - Boston Pops Orchestra, "
                         "Arthur Fiedler"}
    out = [a, b]
    rank.fold_neighbours(out, 2.0)
    assert len(out) == 2  # the names shown alone don't say it's one record
    rank.fold_neighbours(out, 2.0, lambda p: credits[p.id])
    assert out == [b]


def test_a_two_album_set_is_not_another_copy_of_one_album():
    con = _catalog([(23658, "The Monkees", "More Of The Monkees"),
                    (1644335, "The Monkees", "More Of The Monkees"),
                    (2415742, "The Monkees", "The Monkees / More Of The Monkees")])
    assert set(siblings(con, 23658, CFG)) == {23658, 1644335}


def test_a_record_still_being_priced_says_so():
    from crategoblin.web import market
    assert "pricing…" in market.price_html({"pending": True, "value": None})
    assert "Value unknown" in market.price_html({"value": None})
