"""Only the artist was read: the guess is a "maybe" (web.unread)."""
from crategoblin.web import place
from crategoblin.web.unread import Unread

ROW = {"t": 59.4, "kind": "master", "id": 59355, "artist": "Boston", "title": "Boston",
       "check": True, "why": ["no title read", "name only"]}


def test_the_guess_after_the_act_is_unread_until_settled():
    unread = Unread({"album_unread": True})
    assert unread(ROW)
    for settled in ({"check": False}, {"cover_ok": 96}, {"renamed": True}, {"wrong_only": True},
                    {"why": ["name only"]}, {"why": ["no title read"]}, {"title": ""}):
        assert not unread({**ROW, **settled}), settled
    assert not Unread({})(ROW)


def test_neighbours_do_not_name_the_album_either():
    other = {**ROW, "t": 61.0, "artist": "Traffic", "title": "John Barleycorn", "check": False}
    recs = place.annotate([dict(ROW), other], "j", "lp", unread=Unread({"album_unread": True}))
    assert recs[1]["spot"]["first"] == "Boston, album not read"
