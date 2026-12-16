from crategoblin.price.rank import Priced, read_rows

CFG = {"enabled": True, "min_ratio": 85, "min_len": 5, "artist_shown": True, "fold_seconds": 2.0}


def crop(t, artist, title, ocr, claude=None, **kw):
    e = {"t": t, "crop": f"c{t}.jpg", "ocr_text": ocr,
         "vlm_read": {"is_record": True, "artist": artist, "title": title}, **kw}
    if claude:
        e["claude_read"] = {"artist": claude[0], "title": claude[1]}
    return e


def test_a_clear_read_discogs_cannot_name_still_gets_an_unsure_row():
    preds = [
        crop(16.9, "HARRY CHAPIN", "COTTON PATCH GOSPEL",
             "COMPLETE MUSICAL SCORE BY HARRY CHAPIN | COTIONPATCH GOSPEL",
             claude=("Harry Chapin", "Cotton Patch Gospel")),
        crop(18.0, "Harry Chapin", "Cotton Patch Gospel", "HARRY CHAPIN | COTTON PATCH GOSPEL"),
        crop(20.5, "The Gospelaires Quartet", "Where The Roses Never Fade",
             "Where TheRoses | Never Fade | GOSPELAIRES",
             claude=("The Gospelaires", "Where the Roses Never Fade")),
    ]
    rows = read_rows(preds, [], CFG)
    assert [(r.artist, r.title, r.kind, r.check, r.sightings) for r in rows] == [
        ("Harry Chapin", "Cotton Patch Gospel", "read", True, 2),
        ("The Gospelaires", "Where the Roses Never Fade", "read", True, 1)]
    assert rows[0].value is None and rows[0].why == ["not found on Discogs"]


def test_guesses_are_not_listed():
    named = [Priced(40.0, "Bill Justis", "Alley Cat", "master", "1")]
    preds = [
        crop(42.6, "Frank Sinatra", "The Full Spectrum of Sound",       # artist not on it
             "CAPITOL | THE FULL SPECTRUM OF SOUND"),
        crop(9.1, "EL JOHNSON", "", "E L", claude=("Eric Johnson", "Tones")),  # no title read
        crop(7.6, "Crazy Katman", "Lonesome Country", "or curly Lulman | LONESOME COUNTRY",
             claude=("Carly Putnam", "Lonesome Country")),               # readings disagree
        crop(32.9, "", "", "d's | st | 2", claude=("Helen Reddy", "Greatest Hits")),
        crop(15.1, "Mac Davis", "I Believe In Music", "MAC DAVIS I BELIEVE IN MUSIC",
             vlm_upside_down=True),
        crop(40.5, "Bill Justis", "Alley Cat", "BILL JUSTIS | ALLEY CAT"),  # already listed
        {**crop(50, "Bill Michael", "Hymns", "BILL MICHAEL HYMNS"), "master_id": 9},  # named
    ]
    assert read_rows(preds, named, CFG) == []
    assert read_rows(preds[:1], [], {**CFG, "enabled": False}) == []


def test_a_clear_read_is_named_by_its_title_in_the_catalog():
    import sqlite3

    from crategoblin.price.rank import by_title

    con = sqlite3.connect(":memory:")
    con.executescript("""
        CREATE TABLE masters (master_id INTEGER PRIMARY KEY, artist TEXT, title TEXT,
                              year INTEGER, main_release_id INTEGER, fmts TEXT);
        CREATE VIRTUAL TABLE masters_fts USING fts5(artist, title, content='masters',
                                                    content_rowid='master_id');
        INSERT INTO masters VALUES (727946, 'The Total Eclipse', 'Symphony For Soul', 1969, 1, 'LP'),
                                   (5, 'Someone Else', 'Symphony For Soul Vol. 2', 1970, 2, 'LP'),
                                   (6, 'Hunter', 'Pretend', 1980, 3, 'LP'),
                                   (7, 'Hunters', 'Pretend', 1981, 4, 'LP');
        INSERT INTO masters_fts(masters_fts) VALUES ('rebuild');
    """)
    eclipse = crop(66.8, "MORT GARSON", "Symphony for Soul The Total Eclipse",
                   "SYMPHONY FOR SOUL | THE TOTAL ECLIPSE | ARRANGED & CONDUCTED BY MORT GARSON",
                   claude=("Mort Garson", "Symphony for Soul: The Total Eclipse"))
    pretend = crop(55.1, "Hunter", "PRETEND", "PRETEND Hunter CONSTRUCTIVE PLAYTHINGS")
    preds = [eclipse, pretend]
    assert by_title(preds, con, {**CFG, "by_title": True}) == 1
    assert (eclipse["master_id"], eclipse["artist"], eclipse["method"]) == (
        727946, "The Total Eclipse", "vlm_title")
    assert "master_id" not in pretend                 # two albums of that title: left alone
    assert by_title([pretend], con, {**CFG, "by_title": False}) == 0


def test_a_flipped_cover_counts_only_as_the_reading_of_the_cover_standing():
    import sqlite3

    from crategoblin.price.rank import _clear_read, by_title

    con = sqlite3.connect(":memory:")
    con.executescript("""
        CREATE TABLE masters (master_id INTEGER PRIMARY KEY, artist TEXT, title TEXT,
                              year INTEGER, main_release_id INTEGER, fmts TEXT);
        CREATE VIRTUAL TABLE masters_fts USING fts5(artist, title, content='masters',
                                                    content_rowid='master_id');
        INSERT INTO masters VALUES
            (248959, 'The Medical Mission Sisters And Friends', 'Joy Is Like The Rain', 1966, 1, 'LP'),
            (9, 'Mac Davis', 'I Believe In Music', 1971, 2, 'LP');
        INSERT INTO masters_fts(masters_fts) VALUES ('rebuild');
    """)
    cfg = {**CFG, "by_title": True, "flipped": True}
    # the local model read Mac Davis, printed upside down on the cover leaning forward;
    # Claude read the cover standing, whose title is upright
    joy = crop(15.1, "Mac Davis", "I Believe In Music", "Joy is like the Rain | TEN LEPERS",
               claude=("The Medical Mission Sisters", "Joy Is Like The Rain"),
               vlm_upside_down=True, ocr_upright="AVS-101 | Joy is like the Rain | TEN LEPERS",
               ocr_all="Joy is like the Rain | Mac Davis I Believe In Music")
    assert by_title([joy], con, cfg) == 1 and joy["master_id"] == 248959
    # a record standing upside down: both readings agree and its artist is upright
    hamblen = crop(53.3, "Stuart Hamblen", "I Believe", "COLUMBIA | StuartHamblen",
                   claude=("Stuart Hamblen", "I Believe"), vlm_upside_down=True,
                   ocr_upright="COLUMBIA | StuartHamblen", ocr_all="StuartHamblen | IBelieve")
    assert _clear_read(hamblen, cfg)[:2] == ("Stuart Hamblen", "I Believe")
    assert _clear_read(hamblen, {**cfg, "flipped": False}) is None
    mac = crop(15.1, "Mac Davis", "I Believe In Music", "Joy is like the Rain",
               claude=("Mac Davis", "I Believe In Music"), vlm_upside_down=True,
               ocr_upright="Joy is like the Rain", ocr_all="Mac Davis I Believe In Music")
    assert _clear_read(mac, cfg) is None and by_title([mac], con, cfg) == 0


def test_two_spellings_of_the_act_the_printed_one_counts():
    e = {"t": 13.7, "crop": "a.jpg", "ocr_text": "CELEDONIO | ROMERO | The Poet of the Guitar",
         "vlm_read": {"artist": "CELESTINO ROMERO", "title": "The Poet of the Guitar"},
         "claude_read": {"artist": "Celedonio Romero", "title": "The Poet of the Guitar"}}
    on = {**CFG, "printed_artist": True}
    assert read_rows([e], [], CFG) == []
    assert [(r.artist, r.title) for r in read_rows([e], [], on)] == [
        ("Celedonio Romero", "The Poet of the Guitar")]
    assert read_rows([{**e, "ocr_text": "The Poet of the Guitar | stereo"}], [], on) == []


def test_a_lone_entry_is_the_album_of_that_very_title():
    """"Best Of The Pointer Sisters", a Japanese entry one person owns, led the Finds at $1,043
    over the album everyone has (Basement Books, 2026-12-15)."""
    import sqlite3

    from crategoblin.price.rank import whole_album

    con = sqlite3.connect(":memory:")
    con.executescript("""
        CREATE TABLE masters (master_id INTEGER PRIMARY KEY, artist TEXT, title TEXT,
                              year INTEGER, main_release_id INTEGER, fmts TEXT);
        CREATE VIRTUAL TABLE masters_fts USING fts5(artist, title, content='masters',
                                                    content_rowid='master_id');
        CREATE TABLE releases (release_id INTEGER, master_id INTEGER, artist TEXT, title TEXT,
                               label TEXT, catno TEXT, country TEXT, year INTEGER, fmt TEXT);
        INSERT INTO masters VALUES
            (119332, 'Pointer Sisters', 'The Best Of The Pointer Sisters', 1976, 428945, 'LP'),
            (1065072, 'Pointer Sisters', 'Best Of The Pointer Sisters', 1995, 1, ''),
            (1303025, 'Pointer Sisters', 'The Best Of The Pointer Sisters 1978-1981', 1993, 2, 'LP'),
            (7, 'Frankie Laine', 'Greatest Hits', 1958, 3, 'LP'),
            (8, 'Frankie Laine', 'Greatest Hits', 1967, 4, 'LP');
        INSERT INTO releases VALUES
            (19847581, 0, 'Pointer Sisters', 'Best Of The Pointer Sisters', 'ABC', 'YZ-8056-AU', 'Japan', 1978, 'LP'),
            (55, 0, 'Frankie Laine', 'Greatest Hits', 'Columbia', '56015', 'Brazil', 1958, 'LP'),
            (66, 7, 'Frankie Laine', 'Greatest Hits', 'Columbia', 'CL 1231', 'US', 1958, 'LP');
        INSERT INTO masters_fts(masters_fts) VALUES ('rebuild');
    """)
    on = {"album": {"lone_entry": True}}

    def named(rid, text="POINTER SISTERS", cfg=on):
        e = {"t": 1.0, "release_id": rid, "artist": "x", "title": "y", "ocr_text": text}
        return whole_album([e], con, cfg), e
    n, e = named(19847581)
    assert n == 1 and e["master_id"] == 119332 and "release_id" not in e
    assert e["title"] == "The Best Of The Pointer Sisters" and e["year"] == 1976
    assert named(19847581, "POINTER SISTERS | YZ-8056-AU")[0] == 0   # its own number is on it
    assert named(55)[0] == 0                                        # two albums of that title
    assert named(66)[0] == 0                                        # in an album already
    assert named(19847581, cfg={**on, "kind": "45"})[0] == 0
    assert named(19847581, cfg={"album": {}})[0] == 0
