"""A printed catalog number outranks a text match (identify/printed.py), offline."""
import sqlite3

import pytest

from crategoblin import config
from crategoblin.identify import printed

CFG = {"printed_title_ratio": 90}


@pytest.fixture
def con():
    c = sqlite3.connect(":memory:")
    c.executescript("""
        CREATE TABLE masters (master_id INTEGER PRIMARY KEY, artist TEXT, title TEXT, year INTEGER);
        CREATE TABLE releases (release_id INTEGER PRIMARY KEY, master_id INTEGER, artist TEXT,
            title TEXT, label TEXT, catno TEXT, country TEXT, year INTEGER);
        CREATE VIRTUAL TABLE releases_fts USING fts5(artist, title, label, catno);
    """)
    both = "Jacques Offenbach / Giacomo Meyerbeer - Boston Pops Orchestra, Arthur Fiedler"
    masters = [(1, both, "Gaîté Parisienne / Les Patineurs", 1955),
               (2, "Arthur Fiedler, Boston Pops Orchestra", "Gaite Parisienne", 1978),
               (3, "Ray Conniff", "'S Continental", 1962)]
    rows = [(11, 1, both, "Gaîté Parisienne / Les Patineurs", "RCA Victor Red Seal", "LM-1817"),
            (12, 1, "Jacques Offenbach", "Gaîté Parisienne", "RCA Victor Red Seal", "LM-1817"),
            (21, 2, "Arthur Fiedler", "Gaite Parisienne", "RCA Gold Seal", "AGL1-2701"),
            (31, 3, "Ray Conniff", "'S Continental", "Columbia", "CS 8576")]
    c.executemany("INSERT INTO masters VALUES (?,?,?,?)", masters)
    for r in rows:
        c.execute("INSERT INTO releases VALUES (?,?,?,?,?,?,'US',NULL)", r)
        c.execute("INSERT INTO releases_fts (rowid, artist, title, label, catno) "
                  "VALUES (?,?,?,?,?)", (r[0], *r[2:]))
    return c


def named(**kw):
    return {"t": 47.0, "method": "ocr", "artist": "Arthur Fiedler, Boston Pops Orchestra",
            "title": "Gaite Parisienne", "year": 1978, "master_id": "2",
            "ocr_text": "RCAVICTOR | LM-1817 | GAITE PARISIENNE | DOSTON POPS ORCHESTRA", **kw}


def test_the_printed_number_outranks_a_text_match_of_the_same_title(con):
    e = named()
    assert printed.settle(con, [e], CFG) == 1
    assert e["master_id"] == "1" and e["title"] == "Gaîté Parisienne / Les Patineurs"
    assert e["catno_overruled"].endswith("Gaite Parisienne")


@pytest.mark.parametrize("kept", [
    {"master_id": "1"},                                                  # already that record
    {"ocr_text": "RCAVICTOR | GAITE PARISIENNE"},                        # no number printed
    {"ocr_text": "GAITE PARISIENNE | LM-1817 | DECCA"},                  # another label
    {"ocr_text": "COLUMBIA | CS 8576 | GAITE PARISIENNE"},               # the sleeve behind
    {"ocr_text": "RCAVICTOR | LM-1617 | GAITE PARISIENNE"},              # one digit off
])
def test_a_name_stays_when_the_number_settles_nothing(con, kept):
    e = named(**kept)
    before = dict(e)
    assert printed.settle(con, [e], CFG) == 0 and e == before


def test_on_for_lps_and_off_for_45s():
    cfg = config.load()
    assert cfg["identify"]["printed_catno"]
    assert not config.for_kind(cfg, "45")["identify"]["printed_catno"]
