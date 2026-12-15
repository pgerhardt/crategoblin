from crategoblin.evalscore import Truth, load_truth, same_record, score

TRUTH = [
    Truth(0.0, 1.0, "Roger Williams", "Mr. Piano", "111"),
    Truth(1.2, 2.0, "Frankie Carle", "A Carle-Load of Hits", ""),
    Truth(2.2, 3.0, "Hugo Montenegro", "Great Songs from Motion Pictures Vol. 2", "333"),
]


def test_empty_run_scores_zero():
    s = score(TRUTH, [])
    assert (s.found, s.right, s.wrong) == (0, 0, 0)
    assert s.summary()["found_pct"] == 0.0


def test_found_right_wrong_duplicate_and_stray():
    preds = [
        {"t": 0.5, "master_id": "111"},                         # right by id
        {"t": 0.7, "master_id": "111"},                         # duplicate
        {"t": 1.5, "artist": "frankie carle", "title": "a carle load of hits"},  # right by text
        {"t": 2.5, "master_id": "999"},                         # wrong
        {"t": 9.0, "artist": "x", "title": "y"},                # not a record
    ]
    s = score(TRUTH, preds)
    assert (s.found, s.duplicates, s.not_a_record, s.right, s.wrong) == (3, 1, 1, 2, 1)


def test_unnamed_crop_counts_as_found_only():
    s = score(TRUTH, [{"t": 0.5}])
    assert (s.found, s.right, s.wrong) == (1, 0, 0)


def test_boundary_prediction_goes_to_the_record_it_names():
    # t=1.1 is within slack of both the first and second record.
    s = score(TRUTH, [{"t": 1.1, "artist": "Frankie Carle", "title": "A Carle-Load of Hits"}])
    assert (s.found, s.right, s.wrong) == (1, 1, 0)


def test_same_record_none_when_nothing_named():
    assert same_record(TRUTH[0], {"t": 0.5}) is None


def _same(artist, title, p_artist, p_title):
    return same_record(Truth(0, 1, artist, title), {"artist": p_artist, "title": p_title})


def test_same_record_ignores_case_accents_punctuation():
    assert _same("Wayne King", "Let's Dance!", "Wayne King And His Orchestra", "Let's Dance")
    assert _same("Emmerich Kalman", "Countess Maritza", "Emmerich Kálmán", "COUNTESS MARITZA")
    assert _same("Glen Gray and the Casa Loma Orchestra", "Sounds of the Great Bands!",
                 "Glen Gray & The Casa Loma Orchestra", "Sounds Of The Great Bands")


def test_same_record_artist_variants():
    assert _same("Boston Pops, Arthur Fiedler", "Gaite Parisienne",
                 "Jacques Offenbach - Arthur Fiedler, Boston Pops Orchestra", "Gaîté Parisienne")
    assert _same("Living Voices", "George M!", "Living Voices",
                 'Music From The Broadway Musical "George M!"')
    assert not _same("Roger Williams", "Near You", "Andy Williams", "Near You")
    assert not _same("Various", "The Pick of the Country", "Roy Drusky",
                     "The Pick Of The Country")
    assert not _same("Lynn Anderson", "The Ways to Love a Man", "Vikki Carr",
                     "The Ways To Love A Man")


def test_same_record_different_albums_by_one_artist_differ():
    assert not _same("Ray Conniff", "Ray Conniff's Greatest Hits", "Ray Conniff",
                     "Ray Conniff's Greatest Hits Vol. 2")
    assert not _same("Frankie Laine", "Rockin'", "Frankie Laine", "Frankie Laine")
    assert not _same("Billy Daniels", "A Swingin' Affair", "Billy Daniels", "Smile")
    assert not _same("Sandy Nelson", "Golden Hits", "Sandy Nelson", "Golden Hits Volume 2")


def test_same_record_blank_key_fields():
    assert _same("", "Down in the Valley", "The Raftsmen", "Down In The Valley")
    assert _same("Handel", "", "Georg Friedrich Händel, Handel", "Handel")
    assert _same("Handel", "", "Handel", "Water Music")
    assert not _same("", "", "Anyone", "Anything")


def test_same_record_credit_variants_and_classical():
    assert _same("Steve Lawrence, Eydie Gorme", "It's Us Again", "Steve & Eydie", "It's Us Again")
    assert _same("Minneapolis Symphony Orchestra, Antal Dorati",
                 "Tchaikovsky: 1812 Festival Overture / Capriccio Italien",
                 "Pyotr Ilyich Tchaikovsky / Antal Dorati, Minneapolis Symphony Orchestra",
                 "1812 Festival Overture, Op. 49 (Original Scoring) / Capriccio Italien")
    assert not _same("Eddy Arnold", "My World", "Eddy Arnold", "The World Of Eddy Arnold")
    assert not _same("Julian Bream", "Julian Bream's Greatest Hits", "Julian Bream",
                     "Julian Bream's Greatest Hits Volume Two")


def test_alt_credit_counts_as_right():
    tr = Truth(0, 1, "Original Broadway Cast", "Flower Drum Song", "", "Rodgers & Hammerstein")
    assert same_record(tr, {"artist": "Rodgers & Hammerstein", "title": "Flower Drum Song"})
    assert same_record(tr, {"artist": "Original Broadway Cast", "title": "Flower Drum Song"})
    assert not same_record(tr, {"artist": "Rodgers & Hammerstein", "title": "Oklahoma!"})
    assert not same_record(Truth(0, 1, "Original Broadway Cast", "Flower Drum Song"),
                           {"artist": "Rodgers & Hammerstein", "title": "Flower Drum Song"})


def test_keys_without_alt_columns_still_load(tmp_path):
    from crategoblin.evalscore import load_truth
    old = tmp_path / "old.csv"
    old.write_text("t_start,t_end,artist,title,label,catno,master_id,confidence,notes\n"
                   "0.0,1.0,Kitty Wells,Dust On The Bible,,,,high,\n")
    new = tmp_path / "new.csv"
    new.write_text("t_start,t_end,artist,title,alt_artist,alt_title,label,catno,master_id,"
                   "confidence,notes\n0.0,1.0,Various,Cotton Patch Gospel,Harry Chapin,,,,,,\n")
    assert load_truth(old)[0].alt_artist == ""
    assert load_truth(new)[0].alt_artist == "Harry Chapin"


def test_roman_volume_numbers_read_as_digits():
    assert _same("Luigi Boccherini", "The Guitar Quintets Vol. 1", "Luigi Boccherini",
                 "The Guitar Quintets, Vol. I")
    assert _same("Ray Conniff", "Greatest Hits Part II", "Ray Conniff", "Greatest Hits Part 2")
    assert not _same("Luigi Boccherini", "The Guitar Quintets Vol. 1", "Luigi Boccherini",
                     "The Guitar Quintets, Vol. II")
    assert not _same("Luigi Boccherini", "The Guitar Quintets Vol. 1", "Luigi Boccherini",
                     "The Guitar Quintets, Vol. 2")
    # a lone "I" or "V" that is a word, not a number, is left alone
    assert _same("Frankie Laine", "I Believe", "Frankie Laine", "I Believe")
    assert not _same("Various", "Hits Vol. V", "Various", "Hits Vol. 4")


def test_excluded_row_is_found_but_never_right_or_wrong():
    truth = [*TRUTH, Truth(4.0, 5.0, "", "", exclude=True)]
    preds = [{"t": 0.5, "master_id": "111"},                       # right
             {"t": 4.5, "artist": "Percy Faith", "title": "Jealousy"},  # on the excluded row
             {"t": 4.7, "artist": "Percy Faith", "title": "Jealousy"}]  # its duplicate
    s = score(truth, preds)
    assert (s.found, s.duplicates, s.right, s.wrong, s.excluded) == (2, 1, 1, 0, 1)
    assert s.summary()["right_pct"] == round(100 / 3, 1)  # 3 scored rows, not 4


def test_exclude_column_is_optional(tmp_path):
    old = tmp_path / "old.csv"
    old.write_text("t_start,t_end,artist,title\n0,1,A,B\n")
    assert load_truth(old)[0].exclude is False
    new = tmp_path / "new.csv"
    new.write_text("t_start,t_end,artist,title,exclude\n0,1,A,B,\n2,3,,,yes\n")
    assert [t.exclude for t in load_truth(new)] == [False, True]


def test_transliterated_composers_and_elided_articles_match():
    """Händel / Haendel / Handel and "Dell' Oblio" / "Dell'Oblio" are one name each
    ([eval.aliases]); "Various" and "Unknown Artist" stay apart."""
    from crategoblin import evalscore as ev
    tr = ev.Truth(0, 1, "Handel", "Cantata: Nel Dolce Dell'Oblio / Sonatas / Trio Sonata",
                  "")
    pred = {"t": 0.5, "artist": "Georg Friedrich Händel",
            "title": "Cantata: Nel Dolce Dell' Oblio / Sonatas In D Minor & C Major / "
                     "Trio Sonata In F Major"}
    assert ev.same_record(tr, pred)
    assert ev._norm("Haendel") == ev._norm("Händel") == "handel"
    assert ev._norm("Peter Tschaikowsky") == "peter tchaikovsky"
    assert ev._norm("L' Arlésienne") == ev._norm("L'Arlesienne")
    various = ev.Truth(0, 1, "Various", "25 Favorites")
    assert not ev.same_record(various, {"t": 0.5, "artist": "Unknown Artist",
                                        "title": "25 Favorites"})


def test_the_very_release_is_right_also_when_only_the_key_names_its_master():
    truth = Truth(19.0, 20.1, "Toni Waiman", "Jack And The Beanstalk", master_id="1720290",
                  release_id="1817683", single=True)
    pred = {"artist": "Ralph Lowe / Kenneth Jay", "title": "Storytime Favorites In Song",
            "release_id": "1817683"}
    assert same_record(truth, pred) is True
    assert same_record(truth, {**pred, "release_id": "1"}) is False


def test_the_label_seen_through_a_centre_hole_is_a_second_sighting():
    top = Truth(4.3, 8.8, "Luis Oliveira", "Latin Dance Set", beneath="8.9")
    under = Truth(8.9, 10.8, "Roy Hamilton", "If I Loved You / So Let There Be Love", single=True)
    roy = {"artist": "Roy Hamilton", "title": "So Let There Be Love"}
    s = score([top, under], [{"t": 4.8, **roy}, {"t": 9.5, **roy}])
    assert (s.right, s.wrong, s.duplicates, s.found) == (1, 0, 1, 1)
    s = score([top, under], [{"t": 4.8, "artist": "Kay Starr", "title": "Foolin' Around"}])
    assert s.wrong == 1                                   # any other name is still wrong
