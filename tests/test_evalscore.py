from crategoblin.evalscore import Truth, same_record, score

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
