"""A visit's card leads with the first row of the list it opens on (pmg 2026-12-18: the card
said $6 Somebody To Love, the list opened on $10 Save The Last Dance For Me)."""
from crategoblin.web.flow import best_note, first_row


def row(**r):
    return {"r": {"title": "T", "artist": "A", **r}}


def test_the_card_is_the_lists_first_row_even_a_read_one_the_owner_named():
    named = row(kind="read", title="Save The Last Dance For Me", artist="Unknown Artist",
                value=10.0, confirmed=True)
    rows = [row(title="", value=50), row(wrong_only=True, value=40), named,
            row(kind="release", title="Somebody To Love", value=5.91)]
    assert first_row(rows) is named
    assert best_note(named["r"]) == "no artist credited"


def test_an_unsure_top_row_says_if_right():
    assert best_note({"kind": "release", "artist": "X", "check": True}) == "if right"
    assert best_note({"kind": "read", "artist": ""}) == "if right, no artist credited"
    assert best_note({"kind": "release", "artist": "X"}) == ""
    assert best_note(None) == ""
