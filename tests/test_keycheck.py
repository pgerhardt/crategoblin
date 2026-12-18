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
