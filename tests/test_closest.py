""""Name it" when no catalog entry fits the whole guess (web/closest.py), offline."""
import csv
import os
import sqlite3
from pathlib import Path

import pytest

from crategoblin import config
from crategoblin.web.fixes import Fixes
from test_fixes import TIERS, FakeRel

ROOT = Path(__file__).parent.parent
ROWS = [
    (1, 0, "The Jimmy Joyce Singers", "Songs Of The Presidency", "Bowmar", "B589S", "US", 1971, "LP"),
    (2, 20, "Various", "Immortal Performances", "Longines Symphonette Society", "LPS-100", "US", None, "LP"),
    (3, 30, "Lily Pons", "Immortal Performances", "RCA", "VIC-1473", "US", None, "LP"),
    (4, 40, "Various", "Singing The Blues", "Tops Records", "45-R297-49", "US", 1956, '7"'),
    (5, 50, "George Hamilton IV", "A Rose And A Baby Ruth", "Colonial", "420", "US", 1956, '7"'),
    (6, 60, "Dave Burgess", "Who's Gonna Cry", "Challenge", "59045", "US", 1959, '7"'),
]


def made(tmp_path, rows):
    db = tmp_path / "kinds.db"
    c = sqlite3.connect(db)
    c.executescript("""create table masters (master_id integer primary key, artist text, title text,
        year integer, main_release_id integer, fmts text);
      create table releases (release_id integer primary key, master_id integer, artist text,
        title text, label text, catno text, country text, year integer, fmt text);
      create virtual table releases_fts using fts5(artist, title, label, catno, content='releases',
        content_rowid='release_id', tokenize='unicode61 remove_diacritics 2');""")
    c.executemany("insert into releases values (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    c.execute("insert into releases_fts(releases_fts) values ('rebuild')")
    c.commit()
    s = sqlite3.connect(tmp_path / "sides.db")
    s.executescript("""create table sides (release_id integer primary key, tracks text);
      create virtual table sides_fts using fts5(tracks, content='sides', content_rowid='release_id');""")
    s.execute("insert into sides values (4, 'Singing The Blues / A Rose And A Baby Ruth')")
    s.execute("insert into sides_fts(sides_fts) values ('rebuild')")
    s.commit()
    cfg = {"tiers": TIERS, "catalog": {"sides_db": "sides.db"},
           "name_search": config.load()["name_search"]}
    return Fixes(cfg, tmp_path, client=FakeRel({}), cached=FakeRel({}), catalog=db, kinds=db)


@pytest.fixture
def fx(tmp_path):
    return made(tmp_path, ROWS)


def first(groups):
    return groups[0]["results"][0] if groups else {}


def test_a_word_read_wrong_and_a_label_read_as_the_artist(fx):
    assert fx.search("Bowmar - Songs of the Residency") == []
    got = fx.closest("Bowmar", "Songs of the Residency")
    assert first(got)["ref"] == "r1" and got[0]["head"].startswith("Nothing fits the whole guess.")
    assert first(fx.closest("The Longines Symphonette Society", "Immortal Performances"))["ref"] == "m20"


def test_a_song_on_a_45_and_its_number_say_why(fx):
    got = first(fx.closest("Dave Burgess", "A Rose and a Baby Ruth", "45-R297-49", "TOPS", "45"))
    assert (got["ref"], got["why"]) == ("m40", "same catalog number")
    both = fx.closest("Tops", "A Rose and a Baby Ruth", "", "", "45")[0]["results"]
    assert {"m40": "has this song", "m50": ""}.items() <= {c["ref"]: c["why"] for c in both}.items()


def test_nothing_close_falls_back_to_the_artist_and_odd_text_is_safe(fx):
    got = fx.closest("Dave Burgess", "Zzyzx Qwop")
    assert [g["head"] for g in got] == ["Nothing fits the whole guess. The closest:"] or \
        got[-1]["head"].endswith("By the artist only:")
    assert any(c["ref"] == "m60" for g in got for c in g["results"])
    assert fx.closest("", "") == [] and fx.closest('"', '" OR * (') == []
    assert fx.closest("Unreadable", "Zzyzx") == []


def test_listed_once_and_off_by_config(fx, tmp_path):
    got = [c["ref"] for g in fx.closest("Lily Pons", "Immortal Performances") for c in g["results"]]
    assert len(got) == len(set(got)) and got[0] == "m30"
    fx.near = None
    assert [g["head"][-19:] for g in fx.closest("Bowmar", "Songs of the Residency")] == [
        "By the artist only:"]  # as before this search


def test_confirmed_records_on_the_real_catalog():
    """eval/name-search.csv: readings that fit no entry as a whole, with the confirmed record.
    "new": not used to build the search; "old_search_shows": what the first version listed."""
    root = Path(os.environ.get("CG_DATA_ROOT", ROOT))
    cfg = config.load()
    if not (root / cfg["catalog"]["db_path"]).exists() or not (root / cfg["catalog"]["sides_db"]).exists():
        pytest.skip("the full catalog is not here")
    fx = Fixes({**cfg, "discogs": {}}, root, client=FakeRel({}), cached=FakeRel({}))
    shown, lost = {"new": 0, "tuned": 0}, []
    for r in csv.DictReader((ROOT / "eval" / "name-search.csv").read_text().splitlines()):
        e = fx.entry(r["ref"], r["kind"])
        ok = {r["ref"], f"m{e['master_id']}"}
        hit = any(c["ref"] in ok for g in fx.closest(r["artist"], r["title"], r["catno"], r["label"],
                                                     r["kind"]) for c in g["results"])
        shown[r["set"]] += hit
        if r["old_search_shows"] == "1" and not hit:
            lost.append(r["title"])
    print(shown)
    assert lost == [] and shown["new"] >= 27 and shown["tuned"] >= 15


def test_the_entry_the_cover_spells_out_is_suggested(tmp_path):
    rows = [(1, 10, "Willie Nelson", "Classic Willie Nelson", "RCA", "1", "US", 1980, "LP"),
            (2, 20, "Willie Nelson", "American Classic", "Blue Note", "2", "US", 2009, "LP"),
            (3, 30, "No Artist", "Valle De La Locomotora De Vapor (Valley Of The Steam Locomotives)",
             "Mobile Fidelity", "MF-14", "US", 1964, "LP"),
            (4, 40, "The Dance Band", "Latin Dance Set (Part 3)", "RCA", "4", "US", 1955, "LP")]
    fx = made(tmp_path, rows)

    def ref(*a, text=""):
        return (fx.best(*a, text=text) or {}).get("ref")
    assert ref("Willie Nelson", "Classic", text="Oldies Classic llieNelson") == "m10"
    assert ref("", "Valle del Locomotora de Vapor", text="EARLY (1964) MOBILE FIDELITY") == "m30"
    assert fx._spelled("The Dance Band", "Latin Dance Set, Part 2", "", "", "lp", "") is None  # part 3
    assert ref("", "", text="Willie Nelson Classic") is None  # no title read: nothing to go by
