from crategoblin.web import keycheck as K


def test_a_row_agrees_by_name_join_or_a_plain_wrong():
    key = K.words("Not Of This World")
    assert K.agrees({"t": 86.4, "title": "Not Of This World"}, key, {}, {})
    assert not K.agrees({"t": 87.9, "title": "Zoll"}, key, {}, {})
    assert K.agrees({"t": 87.9, "title": "Zoll"}, key, {"87.9": "repeat"}, {})
    assert K.agrees({"t": 87.9, "title": "Zoll"}, key, {}, {"87.9": {"verdict": -1}})
    assert not K.agrees({"t": 87.9, "title": "Zoll"}, key, {},
                        {"87.9": {"verdict": -1, "correction": "Ultra - Zoll"}})
    # a one-word title read as the act's name
    assert K.agrees({"t": 2.1, "artist": "Richard Wagner", "title": "Ride Of The Valkyries"},
                    K.words("Wagner"), {}, {})


def test_wrong_then_a_pressing_of_the_same_album_counts_as_shown():
    """pmg, 2026-12-18, IMG_5962 1:07: Wrong on The Twist, then its own release picked."""
    from crategoblin.web.answers import _shown
    assert _shown({"corrected": "Robby Robber - The Twist", "confirmed": True}, -1)
    assert not _shown({"title": "The Twist"}, -1)


def test_the_pressing_shown_is_the_marked_the_picked_or_its_own():
    r = {"t": 9.8, "kind": "release", "id": 5913606}
    assert K.pressing(r, {}, {}) == "5913606"
    assert K.pressing(r, {"9.8": "111"}, {}) == "111"
    assert K.pressing({"t": 9.8, "kind": "master", "id": 1}, {}, {"9.8": {"pick": "r222"}}) == "222"
    assert K.pressing({"t": 9.8, "kind": "master", "id": 1}, {}, {}) == ""
