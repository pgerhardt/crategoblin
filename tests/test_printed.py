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
        CREATE VIRTUAL TABLE masters_fts USING fts5(artist, title);
        CREATE VIRTUAL TABLE releases_fts USING fts5(artist, title, label, catno);
    """)
    both = "Jacques Offenbach / Giacomo Meyerbeer - Boston Pops Orchestra, Arthur Fiedler"
    masters = [(1, both, "Gaîté Parisienne / Les Patineurs", 1955),
               (2, "Arthur Fiedler, Boston Pops Orchestra", "Gaite Parisienne", 1978),
               (3, "Ray Conniff", "'S Continental", 1962),
               (4, "Horst Jankowski", "The Genius Of Jankowski!", 1964),
               (5, "Horst Jankowski Featuring Die Jankowski Singers",
                "More Genius Of Jankowski", 1965)]
    rows = [(11, 1, both, "Gaîté Parisienne / Les Patineurs", "RCA Victor Red Seal", "LM-1817"),
            (12, 1, "Jacques Offenbach", "Gaîté Parisienne", "RCA Victor Red Seal", "LM-1817"),
            (21, 2, "Arthur Fiedler", "Gaite Parisienne", "RCA Gold Seal", "AGL1-2701"),
            (31, 3, "Ray Conniff", "'S Continental", "Columbia", "CS 8576"),
            (41, 4, "Horst Jankowski", "The Genius Of Jankowski!", "Mercury", "SR 60993"),
            (51, 5, "Horst Jankowski", "More Genius Of Jankowski", "Mercury", "SR 61054"),
            (52, 5, "Horst Jankowski Featuring Die Jankowski Singers",
             "The Genius Of Jankowski", "Philips", "PDS-209"),
            (61, None, "Someone", "Elsewhere", "RCA Victor", "LSP-1817")]
    c.executemany("INSERT INTO masters VALUES (?,?,?,?)", masters)
    c.executemany("INSERT INTO masters_fts (rowid, artist, title) VALUES (?,?,?)",
                  [m[:3] for m in masters])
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


def line(text, x0, x1):
    return {"text": text, "box": [x0, 0.4, x1, 0.42]}


def test_a_number_cut_off_at_the_frame_edge_is_not_used(con):
    e = named(crop="c.jpg")
    assert printed.settle(con, [e], CFG, {"c.jpg": [line("LM-1817", 0.93, 0.998)]}) == 0
    # at the left edge only letters in front can be missing: here no such number exists
    assert printed.settle(con, [e], CFG, {"c.jpg": [line("LM-1817", 0.002, 0.06)]}) == 1


def test_a_number_that_begins_several_longer_ones_on_the_label_is_not_used(con):
    for i, n in ((71, "LM-18171"), (72, "LM-18172")):
        con.execute("INSERT INTO releases VALUES (?,NULL,'X','Y','RCA Victor',?,'US',NULL)", (i, n))
        con.execute("INSERT INTO releases_fts (rowid, artist, title, label, catno) "
                    "VALUES (?,'X','Y','RCA Victor',?)", (i, n))
    assert printed.settle(con, [named()], CFG) == 0


def jankowski(**kw):
    return named(artist="Horst Jankowski", title="The Genius Of Jankowski!", master_id="4",
                 ocr_text="MERCURY | STEREO | THE GENIUS OF JANKOWSKI!", **kw)


def test_the_genius_of_jankowski_is_not_more_genius_of_jankowski(con):
    # neither without a number, nor with the other album's number in view
    for text in ("MERCURY | STEREO", "MERCURY | SR 61054"):
        e = {**jankowski(), "ocr_text": text}
        assert printed.settle(con, [e], CFG) == 0 and e["master_id"] == "4"
    # a foreign pressing filed under "More Genius ..." carries the title: the album whose own
    # title it is wins, with the number cut off (IMG_5926 0:37.9) or read (IMG_5961 1:11)
    for text in ("MERCURY | STEREO", "MERCURY | STEREO SR 60993"):
        e = {**jankowski(), "artist": "Horst Jankowski Featuring Die Jankowski Singers",
             "title": "The Genius Of Jankowski", "master_id": "5", "ocr_text": text}
        assert printed.settle(con, [e], CFG) == 1 and e["master_id"] == "4"


DRUM = {"artist": "Rodgers & Hammerstein", "title": "Flower Drum Song", "year": None,
        "master_id": "70", "ocr_text": "JOSEPH FIELDS | COLUMBIA | FLOWER DRUM SONG | "
        "MASTERWORKS | RICHARD RODGERS | OSCAR HAMMERSTEIN 2nd"}


def drums(con, *more):
    """One title, three albums: a budget studio version, the film and the 1958 stage cast."""
    rh = "Rodgers & Hammerstein"
    for m, artist, label in ((70, rh, "Design Records"), (71, rh, "Decca"),
                             (72, rh + " In Association With Joseph Fields",
                              "Columbia Masterworks"), *more):
        con.execute("INSERT INTO masters VALUES (?,?,'Flower Drum Song',1958)", (m, artist))
        con.execute("INSERT INTO masters_fts (rowid, artist, title) VALUES (?,?,"
                    "'Flower Drum Song')", (m, artist))
        con.execute("INSERT INTO releases VALUES (?,?,?,'Flower Drum Song',?,'X 1','US',NULL)",
                    (m * 10, m, artist, label))


def test_the_label_on_the_cover_picks_between_albums_of_one_title(con):
    drums(con)
    e = named(**DRUM)
    assert printed.settle(con, [e], {**CFG, "printed_label": True}) == 1
    assert e["master_id"] == "72" and "label_overruled" in e
    off = named(**DRUM)
    assert printed.settle(con, [off], CFG) == 0 and off["master_id"] == "70"


@pytest.mark.parametrize("text", [
    "FLOWER DRUM SONG | COLUMBIA",                            # half a label's name
    "FLOWER DRUM SONG | DESIGN | COLUMBIA | MASTERWORKS",     # its own label is there too
    "FLOWER DRUM SONG", ""])
def test_a_label_that_settles_nothing_moves_nothing(con, text):
    drums(con)
    assert printed.labelled(con, named(**{**DRUM, "ocr_text": text})) is None


def test_two_albums_on_the_label_settle_nothing(con):
    drums(con, (73, "Rodgers & Hammerstein", "Columbia Masterworks"))
    assert printed.labelled(con, named(**DRUM)) is None


def test_a_disc_of_the_labels_own_box_is_named_after_the_box():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE masters (master_id INTEGER PRIMARY KEY, artist, title, year)")
    con.execute("CREATE VIRTUAL TABLE masters_fts USING fts5(artist, title)")
    for i, a, t in ((1, "Various", "The RCA Victor Listener's Digest"),
                    (2, "Various", "RCA Victor's Recording Session"),
                    (3, "Eartha Kitt", "RCA Victor Presents Eartha Kitt")):
        con.execute("INSERT INTO masters VALUES (?,?,?,1953)", (i, a, t))
        con.execute("INSERT INTO masters_fts(rowid, artist, title) VALUES (?,?,?)", (i, a, t))
    e = {"ocr_text": "LISTENER'S | DIGEST | 45 EP | Grieg | CONCERTO IN A MINOR",
         "vlm_read": {"label": "RCA Victor", "artist": "Artur Rubinstein"},
         "artist": "Edvard Grieg", "title": "Concerto", "release_id": "9", "method": "vlm",
         "t": 15.6}
    again = {k: e[k] for k in ("artist", "title", "release_id", "method")} | {"t": 17.0}
    later = {**again, "t": 40.0}
    assert printed.box_sets(con, [e, again, later]) == 2
    assert again["master_id"] == "1" and later["release_id"] == "9"
    assert (e["master_id"], e["title"]) == ("1", "The RCA Victor Listener's Digest")
    assert "release_id" not in e and e["box_overruled"] == "Edvard Grieg - Concerto"
    assert printed.box_set(con, {"ocr_text": "GRIEG", "vlm_read": {"label": "RCA Victor"}}) is None


def test_a_title_alone_does_not_name_a_single_of_another_company():
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE releases (release_id, master_id, label, catno)")
    db.execute("INSERT INTO releases VALUES (1, 7, 'Golden Records', 'FF1057')")

    def single(**read):
        return {"t": 87.2, "method": "vlm", "artist": "Mitch Miller & His Orchestra",
                "title": "Hansel & Gretel", "release_id": "1",
                "vlm_read": {"artist": "Hansel & Gretel", "title": "Hansel & Gretel",
                             "label": "Rocking Horse Records", "catalog_number": "KD 14-3A", **read}}
    assert printed.other_company(db, single())
    assert not printed.other_company(db, single(artist="Mitch Miller"))
    assert not printed.other_company(db, single(label="Golden Records"))
    assert not printed.other_company(db, single(catalog_number="FF 1057"))
    assert not printed.other_company(db, single(label=""))
    assert not printed.other_company(db, {**single(), "artist": "Unknown Artist"})
    preds = [single(), single(label="Golden Records")]
    assert printed.drop_other_company(db, preds) == 1
    assert "method" not in preds[0] and preds[1]["method"] == "vlm"


def single(con, **kw):
    """Three records of one act and song, and the label's number on one of them."""
    act, song = "Ronnie Self", "Bop-A-Lena"
    for rid, mid, title, catno in ((71, 7, f"{song} / Date Bait", "4-1111"),
                                   (81, 8, f"{song} / I Ain't Goin' Nowhere", "4-41101"),
                                   (91, 9, f"Ain't I'm A Dog / {song}", "322 264 BF"),
                                   (95, None, "Rocky Road Blues", "4-41166")):
        con.execute("INSERT INTO releases VALUES (?,?,?,?,'Columbia',?,'US',NULL)",
                    (rid, mid, act, title, catno))
        con.execute("INSERT INTO releases_fts (rowid, artist, title, label, catno) "
                    "VALUES (?,?,?,'Columbia',?)", (rid, act, title, catno))
        if mid:
            con.execute("INSERT INTO masters VALUES (?,?,?,1958)", (mid, act, title))
    return {"t": 29.3, "method": "ocr", "artist": act, "title": song, "master_id": "7",
            "ocr_text": "4-41101 | JZSP 42815 | BOP-A-LENA | COLUMBIA | 45 RPM | RONNIE SELF", **kw}


def test_the_label_number_picks_among_singles_of_one_act_and_song(con):
    e = single(con)
    assert printed.settle_singles(con, [e]) == 1
    assert e["master_id"] == "8" and e["title"].endswith("Goin' Nowhere")


@pytest.mark.parametrize("kept", [
    {"master_id": "8"},                                            # it carries the number already
    {"master_id": None, "release_id": "81"},
    {"ocr_text": "BOP-A-LENA | COLUMBIA | RONNIE SELF"},           # no number read
    {"ocr_text": "BOP-A-LENA | 4-41166"},                          # another song's number
    {"ocr_text": "BOP-A-LENA | 4-41101 | 4-1111"},                 # its own is there too
    {"artist": "Someone Else"},
    {"method": None},
])
def test_a_single_stays_when_its_label_number_settles_nothing(con, kept):
    e = single(con, **kept)
    before = dict(e)
    assert printed.settle_singles(con, [e]) == 0 and e == before
