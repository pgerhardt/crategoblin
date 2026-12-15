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
