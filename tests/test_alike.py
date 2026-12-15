"""Entries with the same name: what tells them apart (web/alike.py), offline."""
from crategoblin.web import alike

BASE = {"labels": [{"name": "Decca", "catno": "ED 2001"}], "country": "US", "year": 1953,
        "formats": [{"descriptions": ["7\"", "EP"]}], "tracklist": [{"title": "Sam's Song"}],
        "images": [{}, {}], "community": {"have": 14, "want": 6}, "lowest_price": 1.49}


def test_the_note_that_differs_is_shown_and_the_rest_said_once():
    other = {**BASE, "notes": "Same on both. Codes ED 2001 and (S-102) are reversed from left to right."}
    d = alike.compare({"r1": {**BASE, "notes": "Same on both."}, "r2": other})
    assert d["same"] == '7", EP \u00b7 1953 \u00b7 US \u00b7 Decca ED 2001' and d["tell"]
    assert d["each"]["r1"]["diff"] == [["Notes", "nothing that differs"]]
    assert "reversed" in d["each"]["r2"]["diff"][0][1] and "Same" not in d["each"]["r2"]["diff"][0][1]
    assert d["each"]["r2"]["note"].startswith("Codes ED 2001")


def test_only_the_run_out_differs_so_the_label_cannot_tell():
    a, b = ({**BASE, "identifiers": [{"type": "Matrix / Runout", "description": "Runout A",
                                      "value": v}]} for v in ("S102 4", "S102 7"))
    d = alike.compare({"r1": a, "r2": b})
    assert not d["tell"] and d["each"]["r1"]["diff"] == [["Run-out", "S102 4"]]
    assert d["each"]["r1"]["matrix"] == "S102 4"


def test_a_promo_and_a_country_not_given():
    b = {**BASE, "country": "", "formats": [{"descriptions": ["7\"", "EP", "Promo"]}]}
    d = alike.compare({"r1": BASE, "r2": b})
    assert d["each"]["r2"]["diff"] == [["Country", "not given"], ["Format", '7", EP, Promo']]
    assert alike.compare({"r1": BASE})["each"]["r1"]["about"].startswith("Decca ED 2001")
