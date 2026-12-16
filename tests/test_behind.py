"""What stands behind is not the record looked at (identify/behind.py)."""
import pytest

from crategoblin.identify import behind

FRONTS = ["golden harbor sessions", "winter meadow choir", "silver canyon riders",
          "paper lantern waltz", "midnight ferry blues"]


def line(text, top, bottom):
    return {"text": text, "box": [0.1, top, 0.9, bottom], "conf": 0.99}


@pytest.fixture
def crate():
    """Five records looked at, five seconds apart, under one that stays; then that one."""
    entries, lines = [], {}
    for i, words in enumerate(FRONTS):
        e = {"crop": f"c{i}.jpg", "t": 5.0 * i}
        entries.append(e)
        lines[e["crop"]] = [line("LATE SHOW AT THE RITZ", 0.1, 0.2), line(words, 0.5, 0.6)]
    entries.append({"crop": "last.jpg", "t": 25.0, "artist": "The Example Four", "method": "vlm",
                    "title": "Late Show At The Ritz", "master_id": 1})
    lines["last.jpg"] = [line("LATE SHOW AT THE RITZ", 0.4, 0.5)]
    return entries, lines


def test_the_words_that_stay_are_cut_off_until_their_own_turn(crate):
    entries, lines = crate
    s = behind.Standing(entries, lines, {})
    y, _, below = behind.cut(lines["c0.jpg"], s, 0.0)
    assert y == 0.2 and [x["text"] for x in below] == [FRONTS[0]]
    assert behind.cut(lines["last.jpg"], s, 25.0)[0] == 0.0  # nobody stands in front of it later


def test_a_record_filmed_for_long_is_not_behind_anything():
    lines = {f"c{i}.jpg": [line("LATE SHOW AT THE RITZ", 0.1, 0.2), line(FRONTS[0], 0.5, 0.6)]
             for i in range(6)}
    entries = [{"crop": c, "t": 5.0 * i} for i, c in enumerate(lines)]
    assert not behind.Standing(entries, lines, {}).stays("Late Show At The Ritz")


def look(crate, monkeypatch, **read):
    class Client:
        def save(self):
            pass
    entries, lines = crate
    monkeypatch.setattr(behind, "read_below", lambda c, con, run, e, *a: {"crop": "x", **read})
    return behind.look_again(None, None, entries, lines, {}, {}, {}, Client(), log=lambda s: None)


NEW = {"artist": "A. Nother", "title": "Golden Harbor Sessions", "method": "vlm", "master_id": 2,
       "vlm_read": {"artist": "A. Nother", "title": "Golden Harbor"}}


def test_named_after_the_one_behind_is_named_again_and_the_one_behind_is_not(crate, monkeypatch):
    entries, _ = crate
    entries[0].update({k: entries[-1][k] for k in ("artist", "title", "method", "master_id")})
    entries[1].update(artist="Winter Choir", title="Winter Meadow", method="ocr", master_id=3)
    look(crate, monkeypatch, **NEW)
    assert entries[0]["master_id"] == 2 and "Late Show" in entries[0]["behind"]
    assert entries[1]["master_id"] == 3 and entries[-1]["master_id"] == 1
    assert entries[2]["master_id"] == 2  # it had no name


def test_an_act_alone_names_nothing(crate, monkeypatch):
    entries, _ = crate
    read = {"artist": "A. Nother", "title": ""}
    assert look(crate, monkeypatch, **{**NEW, "title": "A. Nother", "vlm_read": read}) == []
    assert "master_id" not in entries[0] and entries[0]["front_read"] == read
    assert "vlm_read" not in entries[0]  # later steps go by the first reading


def test_the_words_behind_read_again_name_nothing(crate, monkeypatch):
    assert look(crate, monkeypatch, **{**NEW, "title": "Late Show At The Ritz"}) == []


def test_a_number_printed_below_the_cut_picks_among_records_of_one_title(monkeypatch):
    from crategoblin.identify import catalog

    hit = catalog.Candidate("release", 9, "The Other Orchestra", "Golden Harbor Sessions", 1964,
                            100.0)
    monkeypatch.setattr(behind.vlm, "number_hits", lambda *a: [hit])
    e = {**NEW}
    behind.by_number(None, e, [], {})
    assert e["artist"] == "The Other Orchestra" and e["release_id"] == "9"
    assert "master_id" not in e
    hit.title, e = "Another Title", {**NEW}
    behind.by_number(None, e, [], {})
    assert e["master_id"] == 2 and "release_id" not in e
