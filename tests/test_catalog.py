import sqlite3
from pathlib import Path

import pytest

from crategoblin.identify import catalog

FIX = Path(__file__).parent / "fixtures"
MASTERS, RELEASES = FIX / "discogs_masters.xml", FIX / "discogs_releases.xml"


def test_parse_masters():
    rows = {r[0]: r for r in catalog.parse_masters(MASTERS)}
    assert set(rows) == {100, 200, 300, 400}
    assert rows[100] == (100, "Herb Alpert & The Tijuana Brass", "S.R.O.", 1967, 1001)
    assert rows[200][1] == "Roger Williams"  # " (2)" disambiguation dropped
    assert rows[300][3] is None  # year 0 means unknown


def test_parse_releases_keeps_only_vinyl():
    rows = {r[0]: r for r in catalog.parse_releases(RELEASES)}
    assert set(rows) == {1001, 1003, 5001, 6001}  # 1002 is a CD
    assert rows[1001] == (1001, 100, "Herb Alpert & The Tijuana Brass", "S.R.O.",
                          "A&M Records", "SP-4119", "US", 1966, "LP")
    assert rows[6001][8] == "LP"  # vinyl with no size or single named: an LP-era album
    assert rows[5001][1] is None and rows[5001][4] == "Decca"  # no master; mixed formats
    assert rows[6001][2] == "Hank Thompson And His Brazos Valley Boys"


@pytest.fixture
def con(tmp_path):
    db = tmp_path / "catalog.db"
    counts = catalog.build(db, MASTERS, RELEASES, log=lambda s: None)
    assert counts == {"masters": 4, "releases": 4}
    c = catalog.connect(db)
    yield c
    c.close()


def test_build(con):
    assert con.execute("SELECT count(*) FROM masters").fetchone()[0] == 4
    assert con.execute("SELECT count(*) FROM releases").fetchone()[0] == 4
    meta = dict(con.execute("SELECT key, value FROM meta"))
    assert meta["releases_rows"] == "4" and meta["masters_dump"] == "discogs_masters.xml"
    hits = con.execute("SELECT rowid FROM releases_fts WHERE releases_fts MATCH 'sp'"
                       ).fetchall()
    assert hits == [(1001,)]  # catno is searchable


def test_build_leaves_no_temp_file(tmp_path):
    catalog.build(tmp_path / "c.db", MASTERS, None, log=lambda s: None)
    assert [p.name for p in tmp_path.iterdir()] == ["c.db"]


def test_search_finds_master(con):
    top = catalog.search(con, "Julian Bream Plays Bach", limit=3)[0]
    assert (top.kind, top.id, top.score) == ("master", 300, 100)


def test_search_falls_back_to_any_word(con):
    # "SRO" never matches "S.R.O." word for word; the any-word query still finds the artist.
    top = catalog.search(con, "Herb Alpert Tijuana Brass SRO", limit=3)[0]
    assert (top.kind, top.id, top.score) == ("master", 100, 100)


def test_normalize_closes_dotted_acronyms():
    assert catalog.normalize("S.R.O.") == "sro"
    assert catalog.normalize("Mr. Piano") == "mr piano"


def test_search_includes_masterless_vinyl(con):
    top = catalog.search(con, "Kitty Wells Singing on Sunday", limit=3)[0]
    assert (top.kind, top.id) == ("release", 5001)
    top = catalog.search(con, "Hank Thompson Breakin In Another Heart", limit=3)[0]
    assert (top.kind, top.id) == ("release", 6001)


def test_search_ignores_punctuation_only_query(con):
    assert catalog.search(con, "!!!") == []


def test_connect_missing(tmp_path):
    with pytest.raises(FileNotFoundError):
        catalog.connect(tmp_path / "nope.db")


def test_fts5_available():
    sqlite3.connect(":memory:").execute("CREATE VIRTUAL TABLE t USING fts5(x)")


def test_search_maps_release_hits_to_their_master(con):
    # The catalogue number is only on the release; the hit comes back as its master, once.
    hits = catalog.search(con, "SP-4119", limit=3)
    assert [(c.kind, c.id) for c in hits] == [("master", 100)]
    assert hits[0].title == "S.R.O."


def test_search_keeps_a_pressings_own_title(con):
    # a pressing issued under another title stays findable by that title, as its master
    top = catalog.search(con, "Herb Alpert Mame And Other Hits", limit=3)[0]
    assert (top.kind, top.id, top.title) == ("master", 100, "Mame And Other Hits")
