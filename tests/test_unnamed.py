import json

from PIL import Image

from crategoblin.identify import unnamed
from crategoblin.price.rank import read_rows

CFG = {"other_print": 0.2}
ROWS = {"enabled": True, "min_ratio": 85, "min_len": 5, "artist_shown": True, "fold_seconds": 2.0}


def view(t, text="", name=None, **kw):
    e = {"t": t, "crop": f"c{t}.jpg", "ocr_text": text, **kw}
    if name:
        e.update(artist=name[0], title=name[1], master_id=7)
    return e


def settle(order, kinds, same=(), empty=()):
    """Marks for `order`, given what the model said each view shows and which pairs match."""
    looks = {id(e): (i in empty, kinds[i]) for i, e in enumerate(order)}
    todo = [e for e in order if not unnamed.is_named(e)]
    unnamed.settle(order, todo, looks, [(order[a], order[b]) for a, b in same], CFG)
    return [e.get("unnamed") for e in order]


def test_a_record_nobody_named_is_shown_and_an_empty_crate_is_not():
    order = [view(1.0, "SOME WORDS HERE"), view(5.0), view(9.0)]
    assert settle(order, ["cover", "edges", "plain"], empty={1, 2}) == ["show", "empty", "empty"]
    # one question alone never hides a view, nor does "plain" before the end
    order = [view(1.0), view(5.0), view(9.0)]
    assert settle(order, ["cover", "plain", "edges"], empty={0, 1}) == ["show", "show", "show"]


def test_a_second_look_at_a_named_record_is_a_repeat():
    order = [view(1.0, "ROGER WILLIAMS FABULOUS FIFTIES", ("Roger Williams", "Fabulous Fifties")),
             view(2.0, "ROGER WILLIAMS JOHN GARY")]
    assert settle(order, ["cover", "cover"], same=[(0, 1)]) == [None, "repeat"]
    assert order[1]["repeat_t"] == 1.0


def test_anything_against_a_repeat_keeps_the_record():
    named = ("Lonesome Country", "Various")
    other_words = [view(1.0, "MASTER JACK FOUR JACKS", named), view(2.0, "SOMETHING QUITE DIFFERENT")]
    assert settle(other_words, ["cover", "cover"], same=[(0, 1)])[1] == "show"
    act = {"artist": "Michael Johnson"}
    both_read = [view(1.0, "", named), view(2.0, "", vlm_read=act, claude_read=act)]
    assert settle(both_read, ["cover", "cover"], same=[(0, 1)])[1] == "show"
    for kinds in (["cover", "plain"], ["cover", "disc"], ["plain", "disc"]):
        assert settle([view(1.0, "", named), view(2.0)], kinds, same=[(0, 1)])[1] == "show"


def test_two_views_of_one_unnamed_record_are_one_row():
    order = [view(1.0, "SONGS"), view(2.0, "SONGS OF THE PRESIDENCY")]
    assert settle(order, ["cover", "cover"], same=[(0, 1)]) == ["repeat", "show"]


def test_mark_asks_the_local_model_and_shows_the_view_when_it_is_away(tmp_path):
    for t in (1.0, 2.0):
        Image.new("RGB", (60, 80)).save(tmp_path / f"c{t}.jpg")
    cfg = {"url": "http://127.0.0.1:1", "model": "m", "timeout": 1, "max_tokens": 50,
           "image_long_side": 1280, "workers": 2, **CFG}

    def away(*_a, **_k):
        raise OSError("no model here")

    entries = [view(1.0, "", ("A", "B")), view(2.0)]
    assert unnamed.mark(tmp_path, entries, cfg, away) == {"show": 1}
    assert "unnamed" not in entries[0] and not (tmp_path / "pairs").exists()


def test_a_shown_view_gets_an_unsure_row_without_a_value_and_old_runs_do_not_change():
    e = view(13.7, "BLUR", vlm_read={"artist": "Al Hurt", "title": "?"})
    assert read_rows([e], [], ROWS) == []
    for mark, n in (("repeat", 0), ("empty", 0), ("show", 1)):
        assert len(read_rows([{**e, "unnamed": mark}], [], ROWS)) == n
    r = read_rows([{**e, "unnamed": "show"}], [], ROWS)[0]
    assert (r.artist, r.title, r.kind, r.id, r.check, r.value) == ("", "", "read", "t137", True, None)
    assert r.crop == "c13.7.jpg" and r.why == ["seen, not named", "may say: Al Hurt – ?"]
    json.dumps(r.why)


def crate(tmp_path, *views):
    for e in views:
        Image.new("RGB", (60, 80)).save(tmp_path / e["crop"])
    return list(views)


def says_same(messages, cfg):
    said = messages[0]["content"][1]["text"]
    return '{"same": true}' if said == unnamed.SAME else '{"front": "disc"}'


def test_one_record_under_two_names_keeps_the_one_printed_on_it(tmp_path, monkeypatch):
    """Basement Books crate 3, 1:29: Still Life, and 0.4 s later "Some Girls", a find at $24."""
    from crategoblin.identify import ruled

    cfg = {**CFG, "model": "m", "same_picture": 0.9, "join_named": True}
    share = {"v": 0.95}
    monkeypatch.setattr(ruled, "agreement", lambda a, b: share["v"])

    def pair(text="STONES STILL LIFE"):
        return crate(tmp_path, view(1.0, text, ("The Rolling Stones", "Still Life (Live)")),
                     view(1.4, "LIVE ALBUM", ("The Rolling Stones", "Some Girls (Live)")))
    share["v"] = 0.85  # the pictures do not line up: two records
    assert unnamed.join_named(tmp_path, pair(), cfg, says_same) == 0
    share["v"] = 0.95
    assert unnamed.join_named(tmp_path, pair("STONES"), cfg, says_same) == 0  # neither is printed
    assert unnamed.join_named(tmp_path, pair("STILL LIFE SOME GIRLS"), cfg, says_same) == 0
    assert unnamed.join_named(tmp_path, pair(), {**cfg, "join_named": False}, says_same) == 0
    a, b = pair()
    b["artist"] = "George Winston"  # two acts: one record stands behind the other
    assert unnamed.join_named(tmp_path, [a, b], cfg, says_same) == 0
    a, b = pair("THE ROLLING STONES")
    a["title"] = "The Rolling Stones"  # the act's name is on all its records
    assert unnamed.join_named(tmp_path, [a, b], cfg, says_same) == 0
    a, b = pair()
    b["title"] = "The Rolling Stones"  # Sea Level by Sea Level was the right one of two
    assert unnamed.join_named(tmp_path, [a, b], cfg, says_same) == 0
    a, b = pair("STONES LIFE")
    assert unnamed.join_named(tmp_path, [a, b], cfg, says_same) == 1
    assert unnamed.is_named(a) and not unnamed.is_named(b)
    assert b["misnamed"]["title"] == "Some Girls (Live)"
    assert unnamed.mark(tmp_path, [a, b], cfg, says_same) == {}  # settled already
    assert b["unnamed"] == "repeat" and b["repeat_t"] == 1.0


def test_pictures_that_line_up_settle_a_repeat(tmp_path, monkeypatch):
    from crategoblin.identify import ruled

    share = {"v": 0.95}
    monkeypatch.setattr(ruled, "agreement", lambda a, b: share["v"])
    cfg = {**CFG, "model": "m", "max_gap_seconds": 3.0, "same_picture": 0.9}

    def two(t=6.0):  # held up for seconds: the best pictures are far apart, the views are not
        return crate(tmp_path, view(1.0, "ONE TWO THREE", ("Diana Ross", "Silk Electric"), t_end=2.0),
                     view(t, "OTHER WORDS ENTIRELY", t_start=3.5, t_end=8.0))
    assert unnamed.mark(tmp_path, two(), cfg, says_same) == {"repeat": 1}
    share["v"] = 0.83  # Elvis in front of the Emerson, Lake & Palmer seen next
    assert unnamed.mark(tmp_path, two(), cfg, says_same) == {"show": 1}
    assert unnamed.mark(tmp_path, two(2.5), cfg, says_same) == {"show": 1}
