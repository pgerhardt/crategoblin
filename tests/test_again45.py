"""45s seen twice (crate.mov, 2026-12-18): the unsure row beside the sure one leaves the list."""
from crategoblin.web import again45

KEPT = "named before; the re-read did not find it"


def rows():
    return [
        {"t": 2.8, "crop": "a", "check": True, "title": "", "artist": "",
         "why": ["seen, not named", "may say: Unknown – Take a Chance (on Me)"]},
        {"t": 6.1, "crop": "b", "check": False, "artist": "ABBA",
         "title": "Take A Chance On Me b/w I'm A Marionette", "why": []},
        {"t": 62.1, "crop": "c", "check": False, "artist": "The New Seekers",
         "title": "I'd Like To Teach The World To Sing", "why": []},
        {"t": 62.18, "crop": "c", "check": True, "artist": "The Who",
         "title": "Baba O'Riley / I Can't Explain", "why": [KEPT]},
        {"t": 90.0, "crop": "d", "check": True, "artist": "X", "title": "Other Song", "why": []},
    ]


def test_second_looks_leave_and_others_stay():
    left = again45.drop(rows(), True, 6.0, set())
    assert [r["t"] for r in left] == [6.1, 62.1, 90.0]


def test_an_answered_row_stays_and_off_is_off():
    assert len(again45.drop(rows(), True, 6.0, {"2.8"})) == 4
    assert len(again45.drop(rows(), False, 6.0, set())) == 5
