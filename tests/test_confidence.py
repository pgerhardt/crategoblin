"""How sure a named record is (price/confidence.py), offline."""
from crategoblin import config
from crategoblin.price import confidence as C


def test_an_ocr_pick_whose_artist_is_not_on_the_cover_is_unsure_when_the_title_has_a_twin():
    cfg = config.load()["confidence"]
    e = {"method": "ocr", "artist": "The Full Gospel Singers", "title": "The Old Time Gospel",
         "score": 95, "ocr_text": "SINGS | THE OLD TIME GOSPEL",
         "candidates": [{"artist": "The Full Gospel Singers", "title": "The Old Time Gospel"},
                        {"artist": "The Golden Gospel Singers", "title": "The Old Time Way"},
                        {"artist": "Robbie Hiner", "title": "Robbie Hiner Sings The Old Time Gospel"}]}
    conf, why = C.confidence(e, 1, cfg)
    assert conf < cfg["min"] and "artist not on the cover" in why
    # the artist read, even broken up ("iving | rass"), is evidence enough
    seen = {**e, "artist": "Living Brass", "title": "A Taste Of Honey",
            "ocr_text": "STEREO | no | iving | rass | A TASTE OF HONEY",
            "candidates": [{"artist": "Taste Of Honey", "title": "A Taste Of Honey"}]}
    assert C.artist_unread(seen, seen["artist"], seen["title"], cfg) == ""
    alone = {**e, "candidates": [{"artist": "The Full Gospel Singers", "title": "The Old Time Gospel"}]}
    assert C.artist_unread(alone, alone["artist"], alone["title"], cfg) == ""
