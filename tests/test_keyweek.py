"""The weekly answer-key check: each key row's outcome, and the rows that got worse."""
from crategoblin import evalscore
from crategoblin.cli import keyweek_worse


def test_each_key_row_gets_its_outcome():
    truth = [evalscore.Truth(0, 2, "Donovan", "Sunshine Superman"),
             evalscore.Truth(3, 5, "Chic", "C'est Chic"),
             evalscore.Truth(6, 8, "Logos", "Firesides And Guitars"),
             evalscore.Truth(9, 11, "Nobody", "Nothing", exclude=True)]
    preds = [{"t": 1, "artist": "Donovan", "title": "Sunshine Superman"},
             {"t": 4, "artist": "Heart", "title": "Dreamboat Annie"}]
    rows = {}
    evalscore.score(truth, preds, 0.5, 85, rows)
    assert rows == {0: "right", 1: "wrong", 2: "missed", 3: "excluded"}


def test_only_rows_that_got_worse_are_listed():
    old = {"IMG_1": {"job": "a", "rows": {"0": ["right", "A - B"], "3": ["wrong", "C - D"],
                                         "6": ["missed", "E - F"]}}}
    new = {"IMG_1": {"job": "b", "rows": {"0": ["wrong", "A - B"], "3": ["right", "C - D"],
                                         "6": ["missed", "E - F"]}},
           "IMG_2": {"job": "c", "rows": {"0": ["missed", "G - H"]}}}
    assert keyweek_worse(old, new) == ["IMG_1 0.0s A - B: right -> wrong (job b)"]
