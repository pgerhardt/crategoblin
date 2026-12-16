import json
from pathlib import Path

import pytest
from PIL import Image

from crategoblin.identify import catalog, vlm

FIX = Path(__file__).parent / "fixtures"
REPLIES = json.loads((FIX / "vlm_replies.json").read_text())
CFG = {"model": "test/model-1", "image_long_side": 64, "workers": 2, "search_candidates": 20,
       "verify_candidates": 5, "fts_candidates": 200}


class Recorded:
    """Replays fixture replies; records what it was asked."""

    def __init__(self):
        self.calls = []

    def __call__(self, messages, cfg):
        content = messages[0]["content"]
        assert content[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        text = content[1]["text"]
        kind = "extract" if text == vlm.EXTRACT_PROMPT else "verify"
        self.calls.append((kind, text))
        crop = self.crop_of[content[0]["image_url"]["url"]]
        return REPLIES[f"{crop}:{kind}"]


@pytest.fixture
def setup(tmp_path):
    db = tmp_path / "catalog.db"
    catalog.build(db, FIX / "discogs_masters.xml", FIX / "discogs_releases.xml",
                  log=lambda s: None)
    t = Recorded()
    t.crop_of = {}
    for i, name in enumerate(["crop_a.jpg", "crop_b.jpg", "crop_c.jpg", "crop_d.jpg"]):
        Image.new("RGB", (100, 80), (i * 40, 10, 10)).save(tmp_path / name)
        t.crop_of[vlm.image_data_url(tmp_path / name, 64)] = name
    con = catalog.connect(db)
    yield tmp_path, con, t
    con.close()


def test_parse_json_and_pick():
    assert vlm.parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert vlm.parse_json("no json here") == {}
    assert vlm.pick('{"choice": 2}', 3) == 1
    assert vlm.pick('{"choice": "none"}', 3) is None
    assert vlm.pick('{"choice": 7}', 3) is None  # out of range is not a pick


def test_identify_run(setup, tmp_path):
    run, con, t = setup
    entries = [{"t": 1.0, "crop": "crop_a.jpg"},
               {"t": 2.0, "crop": "crop_b.jpg"},
               {"t": 3.0, "crop": "crop_c.jpg"},
               {"t": 4.0, "crop": "crop_d.jpg"},
               {"t": 5.0, "crop": "crop_e.jpg", "method": "ocr", "artist": "X"},  # settled
               {"t": 6.0}]
    out = vlm.identify_run(run, con, CFG, entries, transport=t, log=lambda s: None)
    a, b, c, d, e, f = out
    # a: read, found in the catalog, confirmed -> named (a masterless vinyl release)
    assert (a["method"], a["release_id"], a["title"]) == ("vlm", "5001", "Singing On Sunday")
    assert any("1. Kitty Wells - Singing On Sunday (1958)" in x for k, x in t.calls
               if k == "verify")
    # b: the model's reading is not in the catalog and it rejects the candidates
    assert "method" not in b and b["vlm_read"]["title"] == "Whipped Cream"
    # c: not a record -> no verify call
    assert "method" not in c
    # d: no catalog candidates at all -> nothing is accepted from free text
    assert "method" not in d and "artist" not in d
    assert e == {"t": 5.0, "crop": "crop_e.jpg", "method": "ocr", "artist": "X"}
    assert f == {"t": 6.0}
    asked = [k for k, _ in t.calls]
    assert asked.count("extract") == 4 and asked.count("verify") == 2

    # Re-running replays the on-disk cache without calling the model.
    def no_calls(messages, cfg):
        raise AssertionError("should be cached")

    fresh = [{"t": 1.0, "crop": "crop_a.jpg"}]
    vlm.identify_run(run, con, CFG, fresh, transport=no_calls, log=lambda s: None)
    assert fresh[0]["method"] == "vlm"
    assert (run / "vlm_cache" / "test_model_1.json").exists()

    # With a shared cache, the same image in another run folder needs no model call.
    shared = {**CFG, "answer_cache": str(tmp_path / "shared")}
    first = [{"t": 1.0, "crop": "crop_a.jpg"}]
    vlm.identify_run(run, con, shared, first, transport=no_calls, log=lambda s: None)
    other = tmp_path / "other_run"
    other.mkdir()
    (other / "crop_0001.jpg").write_bytes((run / "crop_a.jpg").read_bytes())
    again = [{"t": 9.0, "crop": "crop_0001.jpg"}]
    vlm.identify_run(other, con, shared, again, transport=no_calls, log=lambda s: None)
    assert again[0]["method"] == "vlm" and again[0]["artist"] == first[0]["artist"]


def test_title_fits_rejects_other_editions_and_albums():
    def fits(read, title):
        c = catalog.Candidate("master", 1, "A", title, None, 0.0)
        return vlm.title_fits({"title": read}, c, 85)

    assert fits("GEORGE M!", 'Music From The Broadway Musical "George M!"')
    assert fits("Let's Dance!", "Let's Dance")
    assert fits("COUNTLESS MARITZA", "Countess Maritza")
    assert not fits("30 SOLID GOLD HITS", "Solid Gold Hits 36")
    assert not fits("GREATEST HITS", "Julian Bream's Greatest Hits Volume Two")
    assert not fits("THE TREASURY OF THE GOLDEN WEST", "The Golden Treasury Of 500 Melodies")
    assert not fits("plays Spanish Guitar Classics", "Spanish Music For The Classic Guitar")
    assert not fits("WORLD", "The World Of Eddy Arnold")


def test_artist_fits():
    read = {"artist": "LYNN ANDERSON", "title": "The Ways To Love A Man"}

    def cand(artist):
        return catalog.Candidate("master", 1, artist, "The Ways To Love A Man", None, 0.0)

    assert vlm.artist_fits(read, cand("Lynn Anderson"), 70)
    assert not vlm.artist_fits(read, cand("Vikki Carr"), 70)
    assert not vlm.artist_fits(read, cand("Various"), 70)  # a named artist is no compilation
    assert vlm.artist_fits({"artist": "VARIOUS ARTISTS"}, cand("Various"), 70)
    assert vlm.artist_fits({"artist": "20 GREAT ARTISTS"}, cand("Various"), 70)
    assert not vlm.artist_fits({"artist": "SANDY NELSON"}, cand("Ricky Nelson"), 85)
    assert vlm.artist_fits({"title": "x"}, cand("Vikki Carr"), 70)  # no artist read
    assert vlm.artist_fits({"artist": "HANDEL"}, cand("Georg Friedrich Händel"), 70)
    assert vlm.artist_fits({"artist": "REX DE LA TORRE"}, cand("Rey De La Torre"), 70)
    assert vlm.artist_fits({"artist": "Peggy Gorme & Steve Lawrence"}, cand("Steve & Eydie"), 70)
    assert not vlm.artist_fits({"artist": "Carl Schmidt"}, cand("Carl Smith"), 85)
    swapped = catalog.Candidate("master", 2, "The Total Eclipse", "Symphony For Soul", None, 0)
    assert vlm.artist_fits({"artist": "SYMPHONY FOR SOUL"}, swapped, 70)


def test_config_has_vlm_keys():
    from crategoblin import config
    cfg = config.load()["vlm"]
    assert {"base_url", "model"} <= set(cfg) and cfg["base_url"].startswith("http://127.0.0.1")


def test_read_upside_down():
    lines = [{"text": "Joy is like the Rain", "upside_down": 0.0},
             {"text": "Mac Davis I Believe In Music", "upside_down": 1.0}]
    assert vlm.read_upside_down({"artist": "Mac Davis", "title": "I Believe In Music"},
                                lines, 0.95)
    assert not vlm.read_upside_down({"title": "Joy Is Like The Rain"}, lines, 0.95)
    assert not vlm.read_upside_down({"title": "Something Else"}, lines, 0.95)
    assert not vlm.read_upside_down({"title": "My Favorite Works"},
                                    [{"text": "o", "upside_down": 0.98}], 0.95)


def test_greatest_hits_behind_a_flipped_greatest_hits():
    lines = [{"text": "bra", "upside_down": 0.0}, {"text": "GREATESTHIT", "upside_down": 1.0},
             {"text": "HELENREDDY", "upside_down": 1.0}]
    def flipped(artist):
        return vlm.read_upside_down({"artist": artist, "title": "Greatest Hits"}, lines, 0.95)
    assert flipped("Helen Reddy") and flipped("")
    assert not flipped("Barbra Streisand")


def test_title_read_with_words_skipped_still_fits():
    c = catalog.Candidate("master", 1, "Roger Williams", "More Songs Of The Fabulous Fifties",
                          1959, 0.0)
    assert vlm.title_fits({"title": "More Fabulous Fifties"}, c, 85)
    assert not vlm.title_fits({"title": "Fabulous More Fifties"}, c, 85)  # order matters
    assert not vlm.title_fits({"title": "Fabulous Fifties"}, catalog.Candidate(
        "master", 2, "Roger Williams", "Songs Of The Fabulous Fifties Vol 2", None, 0.0), 85)



@pytest.mark.parametrize("read,artist,ok", [
    ("RICHARD", "The Richard Hewson Orchestra", False),      # a first name is no match
    ("Richard Roberts", "The Richard Hewson Orchestra", False),
    ("Richard Roberts", "Richard Hewson", False),
    ("Sandy Nelson", "Ricky Nelson", False),                 # nor a shared surname alone
    ("Fiedler", "Arthur Fiedler, Boston Pops Orchestra", True),
    ("Arthur Fiedler", "Arthur Fiedler", True),
    ("RICHARD HEWSON", "The Richard Hewson Orchestra", True),
    ("Steve Lawrence", "Steve & Eydie", True),
    ("BOSTON POPS", "Arthur Fiedler, Boston Pops Orchestra", True),
    ("JOHNNY MADDUX", "Johnny Maddox", True),                # a misread surname
])
def test_artist_gate_needs_more_than_a_first_name(read, artist, ok):
    c = catalog.Candidate("master", 1, artist, "Love Is...", None, 0.0)
    assert vlm.artist_fits({"artist": read}, c, 85) is ok


def test_flipped_kept_when_label_number_finds_the_pressing():
    """A single's label text runs at every angle: a catalog-number + label hit is the
    single in front, not a flipped cover, when [singles.vlm] upside_down_exact is on."""
    lines = [{"text": "Jim Croce Alabama Rain", "upside_down": 1.0}]
    d = {"artist": "Jim Croce", "title": "Alabama Rain"}
    exact = [catalog.Candidate("release", 1, "Jim Croce", "I Got A Name / Alabama Rain",
                               1973, 0.0, 100.0, exact=True)]
    loose = [catalog.Candidate("release", 2, "Jim Croce", "Alabama Rain", 1973, 0.0)]
    cfg = {"max_upside_down_conf": 0.95, "upside_down_exact": True}
    assert not vlm.flipped(d, lines, exact, cfg)
    assert vlm.flipped(d, lines, loose, cfg)
    assert vlm.flipped(d, lines, exact, {"max_upside_down_conf": 0.95})


def test_one_pressing_names_a_b_side_read():
    """The model read the B-side, so it picked none of "I Got Rhythm"; the label's
    catalog number and label find that one record and the artist fits: it is the single."""
    cfg = {"exact_artist": True, "exact_artist_ratio": 85}
    hit = catalog.Candidate("release", 1, "The Happenings", "I Got Rhythm", 1967, 0.0, 100.0,
                            exact=True)
    d = {"artist": "The Happenings", "title": "You're In A Bad Way"}
    assert vlm.one_pressing(d, [hit, hit], cfg) is hit
    assert vlm.one_pressing({**d, "artist": "The Chords"}, [hit], cfg) is None
    assert vlm.one_pressing({**d, "artist": ""}, [hit], cfg) is None
    other = catalog.Candidate("release", 2, "The Delfonics", "Hey Love", 1971, 0.0, 100.0,
                              exact=True)
    assert vlm.one_pressing(d, [hit, other], cfg) is None
    loose = catalog.Candidate("release", 3, "The Happenings", "See You In September", 1966, 0.0)
    assert vlm.one_pressing(d, [hit, loose], cfg) is None
    assert vlm.one_pressing(d, [hit], {}) is None


def test_by_catno_drops_a_format_mark(tmp_path):
    """"45EP SPA-7-12" read off an RCA EP label is catalog number SPA-7-12."""
    import sqlite3
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.executescript(
        "CREATE TABLE releases (release_id INTEGER PRIMARY KEY, master_id INT, artist TEXT,"
        " title TEXT, year INT, label TEXT, catno TEXT);"
        "CREATE VIRTUAL TABLE releases_fts USING fts5(catno, content='releases',"
        " content_rowid='release_id');"
        "INSERT INTO releases VALUES (1, NULL, 'Various', 'Perfect For Dancing Sampler', 1955,"
        " 'RCA Victor', 'SPA-7-12');"
        "INSERT INTO releases_fts(rowid, catno) VALUES (1, 'SPA-7-12');")
    assert catalog.by_catno(con, "45EP SPA-7-12", "RCA Victor") == []
    hit = catalog.by_catno(con, "45EP SPA-7-12", "RCA Victor", prefixes=["45EP"])
    assert [c.id for c in hit] == [1]


def test_an_artist_stitched_from_two_covers_does_not_fit():
    """pmg, 2026-12-14: a Roger Williams LP beside John Gary's sleeve was read as artist
    "ROGER WILLIAMS", title "JOHN GARY", and named "John Gary Williams"."""
    from crategoblin.identify import catalog, vlm

    jgw = catalog.Candidate("master", 544498, "John Gary Williams", "John Gary Williams", None, 0.0)
    assert not vlm.artist_fits({"artist": "ROGER WILLIAMS", "title": "JOHN GARY"}, jgw, 80, 5)
    rw = catalog.Candidate("master", 637055, "Roger Williams",
                           "More Songs Of The Fabulous Fifties", None, 0.0)
    assert vlm.artist_fits({"artist": "ROGER WILLIAMS", "title": "JOHN GARY"}, rw, 80, 5)
    # a misread first name with nothing borrowed from the title still fits
    es = catalog.Candidate("master", 1, "Earl Schmidt Orchestra", "Greatest Hits", None, 0.0)
    assert vlm.artist_fits({"artist": "CARL SCHMIDT", "title": "GREATEST HITS"}, es, 80, 5)
    se = catalog.Candidate("master", 2, "Steve & Eydie", "Together", None, 0.0)
    assert vlm.stitched("roger williams", "john gary williams", "john gary")
    assert not vlm.stitched("peggy gorme steve lawrence", "steve eydie", "together")
    assert se  # (Steve & Eydie: a shared first name is the act, never "stitched")


def test_a_series_title_read_alone_names_no_disc():
    cfg = {"series_titles": ["Music Treasures of the World"]}
    assert vlm.series_sleeve({"artist": "", "title": "MUSIC TREASURES OF THE WORLD"}, cfg)
    assert not vlm.series_sleeve({"artist": "Ormandy", "title": "Music Treasures of the World"}, cfg)
    assert not vlm.series_sleeve({"title": "Music Treasures of the World",
                                  "catalog_number": "MT-12"}, cfg)
    assert not vlm.series_sleeve({"title": "The Pick Of The Country"}, cfg)


def test_the_cover_text_wins_over_a_name_only_read_it_does_not_contain():
    from crategoblin.identify import catalog, vlm
    entry = {"ocr_text": "Shine | Featuring | NEW SONG | with | Rick Powell | ING | OT",
             "candidates": [{"kind": "master", "id": 569220, "artist": "Shine", "title": "Shine"},
                            {"kind": "release", "id": 6629352, "artist": "New Song With Rick Powell",
                             "title": "Shine", "year": 1981, "score": 66.7}]}
    pick = catalog.Candidate("master", 1445645, "Skyline", "Skyline", None, 0.0)
    cfg = {"ocr_over_name_only": True, "ocr_min_words": 3, "ocr_min_cover": 0.8}
    got = vlm.ocr_spelled(entry, {"artist": "Skyline", "title": ""}, pick, cfg)
    assert got and got.id == 6629352 and got.kind == "release"
    assert vlm.ocr_spelled(entry, {"artist": "Skyline", "title": "Skyline"}, pick, cfg) is None
    assert vlm.ocr_spelled(entry, {"artist": "Skyline", "title": ""}, pick, {}) is None
    shine = catalog.Candidate("master", 569220, "Shine", "Shine", None, 0.0)
    assert vlm.ocr_spelled(entry, {"artist": "Shine", "title": ""}, shine, cfg) is None


def test_one_pressing_keeps_the_act_read_when_others_share_the_number():
    """Capitol 4542 is Kay Starr in the US and the Diamond Four in Holland: the B-side read
    ("Kay's Lament") picks none, the artist read narrows the number to Kay Starr's single.
    An EP label that names only songs: the one record under number and label is it."""
    cfg = {"exact_artist": True, "exact_artist_ratio": 85, "exact_artist_only": True,
           "exact_no_artist": True}
    kay = catalog.Candidate("release", 1, "Kay Starr", "Foolin' Around", 1961, 0.0, 100.0,
                            exact=True)
    dutch = catalog.Candidate("release", 2, "Diamond Four", "Oh Mijn Liefste", 1961, 0.0,
                              100.0, exact=True)
    d = {"artist": "Kay Starr", "title": "Kay's Lament"}
    assert vlm.one_pressing(d, [dutch, kay, kay], cfg) is kay
    assert vlm.one_pressing(d, [dutch, kay], {**cfg, "exact_artist_only": False}) is None
    assert vlm.one_pressing({**d, "artist": "Pat Boone"}, [dutch, kay], cfg) is None
    ep = {"artist": "", "title": "Dark Eyes"}
    assert vlm.one_pressing(ep, [kay], cfg) is kay
    assert vlm.one_pressing(ep, [kay, dutch], cfg) is None  # two records: no telling
    assert vlm.one_pressing(ep, [kay], {**cfg, "exact_no_artist": False}) is None


def test_a_title_read_settles_two_real_numbers_one_character_apart(tmp_path):
    """Cricket C-82 ("Storytime Favorites In Song") and C-32 ("Ten Little Indians") are both
    real: the label turns read C-32A twice, the frame C-82A once, the title read is the
    C-82 record's. With [singles.vlm] catno_side_fit the title wins; without, the vote."""
    import sqlite3
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.executescript(catalog.SCHEMA)
    for row in [(1, None, "Toni Waiman", "Storytime Favorites In Song", "Cricket", "C-82",
                 "US", 1955, '7"'),
                (2, None, "Toni Waiman", "Ten Little Indians", "Cricket", "C-32", "US", 1955,
                 '7"')]:
        con.execute("INSERT INTO releases VALUES (?,?,?,?,?,?,?,?,?)", row)
    con.execute("INSERT INTO releases_fts(releases_fts) VALUES ('rebuild')")
    con.commit()
    con.close()
    cat = catalog.Catalog(db, ['7"'])
    read = {"artist": "Jack and the Beanstalk", "title": "Storytime Favorites in Song",
            "label": "Cricket", "catalog_number": "C-82A"}
    turns = [{"catalog_number": "C-32A"}, {"catalog_number": "C-32A"}]
    cfg = {"search_candidates": 20, "label_ratio": 70}
    assert vlm.vote_catno(cat, read, turns, cfg)["catalog_number"] == "C-32A"
    assert vlm.vote_catno(cat, read, turns, {**cfg, "catno_side_fit": 85}) == read


def test_by_catno_finds_a_common_number_on_the_label_read(tmp_path):
    """Hit Records 163 among more than 500 other pressings numbered 163."""
    import sqlite3
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.executescript(catalog.SCHEMA)
    for i in range(600):
        con.execute("INSERT INTO releases VALUES (?,?,?,?,?,?,?,?,?)",
                    (i + 10, None, f"Act {i}", f"Song {i}", f"Label {i}", "163", "US", 1960,
                     '7"'))
    con.execute("INSERT INTO releases VALUES (?,?,?,?,?,?,?,?,?)",
                (5000, None, "The Chords", "Mr. Lonely / 2 + 2", "Hit Records", "163", "US",
                 1964, '7"'))
    con.execute("INSERT INTO releases_fts(releases_fts) VALUES ('rebuild')")
    con.commit()
    con.close()
    cat = catalog.Catalog(db, ['7"'])
    assert [c.id for c in catalog.by_catno(cat, "163", "Hit Records", 20, 70)] == [5000]


def test_a_sightings_other_frames_vote_on_label_and_number(tmp_path):
    """The sharpest frame of The Association's single read only "V-747" off the label turns;
    the other frames read the label and the act: the merged reading carries them, and a
    label two frames agree on wins over a third frame's misreading."""
    import sqlite3
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.executescript(catalog.SCHEMA)
    con.execute("INSERT INTO releases VALUES (?,?,?,?,?,?,?,?,?)",
                (1, None, "The Association", "Cherish", "Valiant Records", "V-747", "US", 1966,
                 '7"'))
    con.execute("INSERT INTO releases_fts(releases_fts) VALUES ('rebuild')")
    con.commit()
    con.close()
    cat = catalog.Catalog(db, ['7"'])
    cfg = {"search_candidates": 20, "label_ratio": 70}
    d = {"is_record": None, "artist": None, "title": None, "label": None,
         "catalog_number": "V-747"}
    reads = [{"is_record": True, "artist": "The Association", "title": "Don't Blame It On Me",
              "label": "Valiant", "catalog_number": "V-747"},
             {"is_record": True, "artist": "", "title": "", "label": "Valiant Records",
              "catalog_number": "V-741"}]
    got = vlm.vote_frames(cat, d, reads, [], cfg)
    assert got["label"] in ("Valiant", "Valiant Records") and got["artist"] == "The Association"
    assert got["catalog_number"] == "V-747" and vlm.readable(got)
    sharp = {**reads[0], "label": "Capitol"}  # one frame's odd label loses to two that agree
    assert vlm.vote_frames(cat, sharp, reads, [], cfg)["label"] != "Capitol"


def test_a_b_side_label_finds_its_single_by_the_side_table(tmp_path):
    """Kay Starr's single is filed as "Foolin' Around"; the label read is the B-side, "Kay's
    Lament": the 7-inch side table finds it, by that act only."""
    import sqlite3

    from crategoblin.identify import sides
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.executescript(catalog.SCHEMA)
    con.execute("INSERT INTO releases VALUES (?,?,?,?,?,?,?,?,?)",
                (4267907, None, "Kay Starr", "Foolin' Around", "Capitol Records", "4542", "US",
                 1961, '7"'))
    con.execute("INSERT INTO releases_fts(releases_fts) VALUES ('rebuild')")
    con.commit()
    con.close()
    sdb = tmp_path / "s.db"
    s = sqlite3.connect(sdb)
    s.executescript(sides.SCHEMA)
    s.execute("INSERT INTO sides VALUES (?,?)", (4267907, "Foolin' Around / Kay's Lament"))
    s.execute("INSERT INTO sides_fts(sides_fts) VALUES ('rebuild')")
    s.commit()
    s.close()
    cat = catalog.Catalog(db, ['7"'])
    cfg = {"sides_db": str(sdb), "side_title_fit": 90, "exact_artist_ratio": 85}
    hits = vlm.side_hits(cat, {"artist": "Kay Starr", "title": "Kay's Lament"}, cfg)
    assert [(c.id, c.exact) for c in hits] == [(4267907, True)]
    lament = {"artist": "Kay Starr", "title": "Kay's Lament"}
    assert vlm.side_hits(cat, {**lament, "label": "CAPITOL", "catalog_number": "1"}, cfg)
    assert vlm.side_hits(cat, {**lament, "label": "Rca", "catalog_number": "4542"}, cfg)
    assert vlm.side_hits(cat, {**lament, "label": "Rama", "catalog_number": "RR-220"}, cfg) == []
    assert vlm.side_hits(cat, {"artist": "Pat Boone", "title": "Kay's Lament"}, cfg) == []
    assert vlm.side_hits(cat, {"artist": "Kay Starr", "title": "Wheel Of Fortune"}, cfg) == []


def test_a_record_spelled_out_on_the_cover_passes_in_other_fields():
    """The read put the act in the title ("Mort Garson" / "Symphony For Soul The Total
    Eclipse"); a partial title, another volume or a stitched credit does not pass."""
    cfg = {"spelled_share": 0.85, "spelled_words": 3}
    C = catalog.Candidate
    d = {"artist": "Mort Garson", "title": "Symphony for Soul The Total Eclipse"}
    assert vlm.spelled_out(d, C("master", 1, "The Total Eclipse", "Symphony For Soul", None, 0), cfg)
    assert not vlm.passes_gates(
        d, C("master", 1, "The Total Eclipse", "Symphony For Soul", None, 0),
        {"min_title_ratio": 85, "min_artist_ratio": 85})
    assert not vlm.spelled_out(d, C("master", 2, "Eclipse", "Total Eclipse Of The Heart", None, 0),
                               cfg)
    d = {"artist": "The Incomparable Mantovani", "title": "Plays The All Time Greatest Hits Vol. 4"}
    assert not vlm.spelled_out(d, C("master", 3, "Mantovani", "Plays The All Time Greatest Hits "
                                    "Vol. 1", None, 0), cfg)
    d = {"artist": "Eddy Arnold", "title": "My World"}
    assert not vlm.spelled_out(d, C("master", 4, "Eddy Arnold", "The World Of Eddy Arnold", None, 0),
                               cfg)
    assert not vlm.spelled_out(d, C("master", 4, "Eddy Arnold", "The World Of Eddy Arnold", None, 0),
                               {})


def test_one_word_and_no_title_names_nothing():
    """"ULTRA" read off the back of a Petra LP was named Ultra, "Zoll" (IMG_5962 1:27)."""
    cfg = {"one_word_needs_title": True}

    def c(artist, title):
        return catalog.Candidate("master", 1, artist, title, 1990, 0.0)
    read = {"artist": "ULTRA", "title": "", "other_text": ""}
    assert not vlm.passes_gates(read, c("Ultra", "Zoll"), cfg)
    assert vlm.passes_gates({**read, "artist": "Anka"}, c("Paul Anka", "Anka"), cfg)
    dukes = c("The Dukes Of Dixieland", "The Dukes Of Dixieland")
    assert not vlm.passes_gates({**read, "artist": "DUKES OF HELLAND"}, dukes, cfg)
    assert vlm.passes_gates({**read, "artist": "Dukes of Dixieland"}, dukes, cfg)
    assert vlm.passes_gates({**read, "artist": "Mom Dads"}, c("The Mom And Dads", "Meet"), cfg)


def test_greatest_hits_needs_its_artist_on_the_cover():
    ross = catalog.Candidate("master", 1, "Diana Ross", "Diana Ross' Greatest Hits / 2", 1976, 0.0)
    text = "YOU DON | BRING ME | FLOWERS | (A DUET WITH NEIL DIAMOND) | ALL | GREATEST HIT"
    assert vlm.hits_unseen({"ocr_text": text}, ross)
    assert not vlm.hits_unseen({"ocr_text": text + " | DIANAROSS"}, ross)  # run together
    assert not vlm.hits_unseen({"ocr_text": "GREATEST HITS"}, ross)  # too little text to judge by
    surrender = catalog.Candidate("master", 2, "Diana Ross", "Surrender", 1971, 0.0)
    assert not vlm.hits_unseen({"ocr_text": text}, surrender)  # a title of its own


def test_a_name_alone_is_not_the_album_called_album():
    mj = catalog.Candidate("master", 1, "Michael Johnson", "The Michael Johnson Album", 1978, 0.0)
    cfg = {"one_word_needs_title": True, "min_title_ratio": 60, "min_artist_ratio": 60}
    read = {"artist": "MICHAEL JOHNSON", "title": "", "other_text": ""}
    assert not vlm.passes_gates(read, mj, cfg)
    assert vlm.passes_gates({**read, "title": "The Michael Johnson Album"}, mj, cfg)
    el = catalog.Candidate("master", 1, "Michael Johnson", "El álbum de Michael Johnson", 1978, 0.0)
    assert vlm.album_unsaid(read, el)
    anka = catalog.Candidate("master", 2, "Paul Anka", "Anka", 1974, 0.0)
    assert vlm.passes_gates({**read, "artist": "Anka"}, anka, cfg)


def test_a_title_read_with_its_composers_fits():
    c = catalog.Candidate("master", 1, "Aram Khachaturian / Pyotr Ilyich Tchaikovsky, Leopold "
                          "Stokowski", "Masquerade Suite / Francesca Da Rimini, Symphonic "
                          "Fantasia, Op. 32", 1950, 0.0)
    read = "Khachaturian: Masquerade Suite / Tchaikovsky: Francesca da Rimini"
    assert vlm.title_fits({"title": read}, c, 75)
    assert not vlm.title_fits({"title": read.replace("Francesca", "Romeo")}, c, 75)


def test_part_of_a_name_names_nothing():
    cfg = {"one_word_needs_title": True, "min_title_ratio": 60, "min_artist_ratio": 60}
    read = {"artist": "EL JOHNSON", "title": "", "other_text": ""}

    def c(artist, title):
        return catalog.Candidate("master", 1, artist, title, None, 0.0)
    assert not vlm.passes_gates(read, c("Brothers Johnson", "Buscando El Numero 1"), cfg)
    assert vlm.passes_gates({**read, "artist": "BURL IVES"}, c("Burl Ives", "Burl Ives Live"), cfg)
    assert vlm.passes_gates({**read, "artist": "Mr. Music Mantovani"},
                            c("Mantovani", "Mr. Music..."), cfg)


def test_one_album_under_two_titles_keeps_the_closest():
    def c(i, title):
        return catalog.Candidate("master", i, "Karl Scheit", title, 1967, 0.0)
    cands = [c(543303, "Concertos For Guitar"), c(9, "Guitar"), c(543303, "Music For Guitar")]
    assert [vlm.same_album(cands, i) for i in range(3)] == [0, 1, 0]


def test_sharing_only_the_word_orchestra_is_not_the_same_act():
    def c(artist):
        return catalog.Candidate("release", 1, artist, "The Moon Was Yellow", 1955, 0.0)
    read = {"artist": "Tango Orchestra", "title": "The Moon Was Yellow"}
    assert not vlm.artist_fits(read, c("Les Baxter & His Orchestra"), 60)
    assert vlm.artist_fits({"artist": "Les Baxter Orchestra"}, c("Les Baxter & His Orchestra"), 60)


def test_two_batches_saving_at_once_do_not_take_each_others_file(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    cfg = {**CFG, "answer_cache": str(tmp_path / "shared")}
    clients = [vlm.Client(cfg, tmp_path / f"r{i}") for i in range(8)]
    for i, c in enumerate(clients):
        c.cache.update({f"{i}-{k}": "x" * 200 for k in range(300)})
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda c: [c.save() for _ in range(5)], clients))
    kept = vlm.Client(cfg, tmp_path / "later").cache
    assert all(f"{i}-299" in kept for i in range(8))


def test_a_title_printed_in_two_places_fits():
    def rec(title):
        return catalog.Candidate("master", 1, "Lerner & Loewe", title, None, 0.0)

    d = {"artist": "LERNER and LOEWE'S", "title": "BRIGADOON",
         "other_text": "AN ORIGINAL CAST RECORDING"}
    assert vlm.two_part_title(d, rec("Brigadoon - An Original Cast Recording"))
    assert not vlm.two_part_title({**d, "artist": ""}, rec("Brigadoon - An Original Cast Recording"))
    assert not vlm.two_part_title(d, rec("Brigadoon 1988 London Cast Recording"))
    assert not vlm.two_part_title(d, rec("Camelot - An Original Cast Recording"))
    assert not vlm.two_part_title({**d, "other_text": "one two three four five six seven eight "
                                   "nine ten an original cast recording"},
                                  rec("Brigadoon - An Original Cast Recording"))


@pytest.mark.parametrize("read, record, same", [
    (("Robert Palmer", "Addictions Vol. 1"), ("Robert Palmer", "Addictions Volume I"), True),
    (("BILL MONROE'S", "Bluegrass Festival"), ("Bill Monroe", "Bill Monroe's Blue Grass Festival"), True),
    (("Anna Moffo / Leopold Stokowski", "Songs of the Auvergne"),
     ("Joseph Canteloube - Anna Moffo, Leopold Stokowski, The American Symphony Orchestra",
      "Songs Of The Auvergne / Bachianas Brasileiras No. 5 / Vocalise"), True),
    (("Robert Palmer", "Addictions Vol. 2"), ("Robert Palmer", "Addictions Volume I"), False),
    (("The Alan Parsons Project", "Eve"), ("The Alan Parsons Project", "Eva"), False),
    (("Stephen Stills", "Manassas"), ("Stephen Stills / Manassas", "Down The Road"), False),
    (("Ray Price", "Talk To Your Heart"), ("Ray Price", "Ray Price Sings To Your Heart"), False),
    (("", "Addictions Volume 1"), ("Robert Palmer", "Addictions Volume 1"), False),
    (("Lynn Anderson", "Greatest Hits"), ("Vikki Carr", "Greatest Hits"), False)])
def test_a_name_spelled_another_way_is_the_same_name(read, record, same):
    assert vlm.spelled_alike({"artist": read[0], "title": read[1]}, *record) is same
