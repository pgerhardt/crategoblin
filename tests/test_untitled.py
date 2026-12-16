"""Covers that never showed a title, told when a crate is over (web/untitled.py)."""
from crategoblin.web import untitled as U


def row(t, artist="", why=(), **kw):
    return {"t": t, "artist": artist, "check": bool(why), "why": list(why), **kw}


def test_which_rows_count():
    rows = [row(1.0, "Survivor", ["no title read"]), row(9.0, "", ["seen, not named"]),
            row(20.0, "Elsa Popping", ["named before; the re-read did not find it"]),
            row(30.0, "", ["seen, not named", "may say: X"]), row(40.0, "Faces"),
            row(50.0, "", ["seen, not named"], divider="Misc"),
            row(60.0, "Traffic", ["title not read"])]
    assert [r["t"] for r in U.covers(rows)] == [1.0, 9.0, 60.0]
    assert [r["t"] for r in U.covers(rows, {"9.0"})] == [1.0, 60.0]


def test_a_second_look_is_the_same_record():
    rows = [row(91.0, "Crosby", ["no title read"]), row(94.0, "Crosby"),
            row(200.0, "Rollers", ["title not read"]), row(202.0, "Rollers", ["no title read"])]
    assert [r["t"] for r in U.covers(rows)] == [200.0]


def test_the_line():
    assert U.line(0) == ""
    assert U.line(1) == "1 cover never showed a title we could read"
    assert U.line(3) == "3 covers never showed a title we could read"
