"""Covers that never showed a title, told when a crate is over (web/untitled.py)."""
import json

from PIL import Image

from crategoblin.identify import ruled, unnamed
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
    assert U.covers([{**r, "crop": f"{r['t']}.jpg"} for r in rows], skip={"200.0.jpg": "self"}) == []


def test_the_line():
    assert U.line(0) == ""
    assert U.line(1) == "1 cover never showed a title we could read"
    assert U.line(3) == "3 covers never showed a title we could read"


class Model:
    """Answers by the key a question asks for."""

    def __init__(self, **says):
        self.says = says

    def ask(self, picture, prompt):
        return json.dumps({k: v for k, v in self.says.items() if f'"{k}"' in prompt})


def look(tmp_path, recs, lines=None, lined_up=0.0, monkeypatch=None, **says):
    for r in recs:
        Image.new("RGB", (40, 60)).save(tmp_path / r["crop"])
    monkeypatch.setattr(ruled, "agreement", lambda a, b: lined_up)
    got = U.look(tmp_path, recs, lines or {}, Model(**says), {})
    assert U.load(tmp_path) == got
    assert len(U.covers(recs, skip=got)) == len(U.covers(recs)) - len(got)
    return got


def test_what_is_no_cover_to_look_at_again(tmp_path, monkeypatch):
    def go(recs, **kw):
        return look(tmp_path, recs, monkeypatch=monkeypatch, **kw)
    ruth = row(90.6, "Ruth Brown", ["name only"], title="Ruth Brown", crop="a.jpg")
    bare = {"front": "edges", "blank": False, "seen": "strip"}
    high = {"a.jpg": [{"text": "RUTH BROWN", "box": [0.4, 0.07, 0.5, 0.1]}]}
    low = {"a.jpg": [{"text": "RUTH BROWN", "box": [0.4, 0.5, 0.5, 0.6]}]}
    monkeypatch.setattr(unnamed, "_ask", lambda c, p, q, k: (
        "empty" if q is unnamed.EMPTY else c.says.get(k)))
    assert go([ruth], lines=high, **bare) == {"a.jpg": "wall"}
    assert go([ruth], lines=low, **bare) == {}          # only its top edge shows: a record
    assert go([ruth], **{**bare, "seen": "most"}) == {"a.jpg": "self"}

    jets = row(91.3, "Ruben And The Jets", ["no title read"], title="For Real", crop="b.jpg")
    mothers = row(7.6, "The Mothers", title="Cruising With Ruben & The Jets", crop="c.jpg")
    assert go([mothers, jets], **bare) == {"b.jpg": "again"}
    stones = row(106.7, "The Rolling Stones", ["no title read"], title="'90", crop="d.jpg")
    tongues = row(115.3, "The Rolling Stones", title="Foreign Tongues", crop="e.jpg")
    assert go([stones, tongues], lined_up=0.77, same=True, **bare) == {"d.jpg": "again"}
    assert go([stones, tongues], lined_up=0.48, same=True, **bare) == {}
    assert go([stones, tongues], lined_up=0.77, same=False, **bare) == {}
    walker = row(94.4, "Les Walker", ["no title read"], title="One", crop="f.jpg")
    disc = row(147.5, "", ["seen, not named"], title="", crop="g.jpg")
    for r, act in ((walker, "The Kinks"), (disc, "Rod Stewart")):
        kinks = row(r["t"] - 0.9, act, title="Its Title", crop="h.jpg")
        assert go([kinks, r], same=True, **bare) == {r["crop"]: "again"}
        assert go([kinks, r], same=False, **bare) == {}
        number = {r["crop"]: [{"text": "ST144R", "box": [0.4, 0.5, 0.5, 0.6]}]}
        assert go([kinks, r], lines=number, same=True, **bare) == {
            r["crop"]: "again" if r is walker else "number"}
        assert go([{**kinks, "t": r["t"] - 9}, r], same=True, **bare) == {}   # too long before
        unread = {**kinks, "check": True, "why": ["title not read"]}
        assert go([unread, r], same=True, **bare) == {}                       # that has none either

    # only a strip of it shows, and that is on the album's own catalog cover
    flash = row(66.2, "Quarterflash", ["name only"], title="Quarterflash", crop="i.jpg")
    Image.new("RGB", (40, 60)).save(tmp_path / "i.jpg")
    for yes in (True, False):
        got = U.look(tmp_path, [flash], {}, Model(**bare), {}, lambda p, r, yes=yes: yes)
        assert got == ({"i.jpg": "self"} if yes else {})
    other = {**flash, "title": "Take Another Picture"}
    assert U.look(tmp_path, [other], {}, Model(**bare), {}, lambda p, r: True) == {}


def test_a_picture_with_nothing_to_read_asks_nothing(tmp_path, monkeypatch):
    r = row(52.7, "", ["seen, not named"], title="", crop="a.jpg", kind="read")
    Image.new("RGB", (40, 60)).save(tmp_path / "a.jpg")
    on = {"nameless": True}

    def go(cfg=on, text="", **says):
        lines = {"a.jpg": [{"text": text}]} if text else {}
        return U.look(tmp_path, [dict(r)], lines, Model(**says), cfg, tabs=lambda t: t == "MISC.")
    assert go(front="plain", name="no") == {"a.jpg": "nothing"} == go(front="disc", name="unclear")
    assert go(front="disc", name="no", text="MISC.") == {"a.jpg": "nothing"}
    assert go(front="disc", name="no", text="ST144R") == {}     # its number can be read
    assert go(front="cover", name="no") == {} == go(front="plain", name="yes")
    assert go(front="plain") == {} == go({}, front="plain", name="no")  # no answer; switched off

    go(front="plain", name="no")
    fixed = {**r, "title": "Farther On"}
    assert U.annotate(tmp_path, [dict(r)], False)[0]["check"]
    got = U.annotate(tmp_path, [dict(r), fixed], True)
    assert (got[0]["nameless"], got[0]["check"]) == ("nothing", False)
    assert "nameless" not in got[1] and got[1]["check"]


def test_a_picture_with_no_record_is_no_row(tmp_path):
    """The back of the crate, named off the sign above it ("Ruth Brown", $25 legendary if right):
    "wall" rows leave the list, priced or not, when [web] wall_rows is on."""
    from crategoblin.web import untitled
    (tmp_path / untitled.FILE).write_text(json.dumps({"c2.jpg": "wall", "c3.jpg": "nothing"}))
    recs = [{"crop": "c1.jpg", "title": "A"}, {"crop": "c2.jpg", "title": "Ruth Brown", "value": 25},
            {"crop": "c3.jpg", "title": ""}, {"title": "no crop"}]
    assert [r.get("crop") for r in untitled.walls(tmp_path, recs, True)] == ["c1.jpg", "c3.jpg", None]
    assert untitled.walls(tmp_path, recs, False) == recs
