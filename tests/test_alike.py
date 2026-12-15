"""Entries with the same name: what tells them apart (web/alike.py), offline."""
from crategoblin.web import alike

BASE = {"labels": [{"name": "Decca", "catno": "ED 2001"}], "country": "US", "year": 1953,
        "formats": [{"descriptions": ["7\"", "EP"]}], "tracklist": [{"title": "Sam's Song"}],
        "images": [{}, {}], "community": {"have": 14, "want": 6}, "lowest_price": 1.49}


def test_one_line_for_all_and_a_short_note_in_normal_case():
    other = {**BASE, "notes": "Same on both. This is IDENTICAL to the other one except CODES ED 2001 and "
                              "(S-102) are REVERSED on the label. MATRIX: S103 3 and S102 4."}
    d = alike.compare({"r1": {**BASE, "notes": "Same on both."}, "r2": other})
    assert d["head"] == "2 Discogs entries for Decca ED 2001 (7-inch EP, 1953, US)"
    one, two = d["each"]["r1"], d["each"]["r2"]
    assert one["line"] == one["note"] == one["more"] == ""      # nothing differs: nothing said
    assert two["note"].startswith("Codes ED 2001") and "reversed" in two["note"]
    assert "Same on both" not in two["more"] and two["matrix"] == "S103 3, S102 4"


def test_the_matrix_text_itself_is_given():
    a, b = ({**BASE, "identifiers": [{"type": "Matrix / Runout", "description": "Runout A",
                                      "value": v}]} for v in ("S102 4", "S102 7"))
    d = alike.compare({"r1": a, "r2": b})
    assert [x["matrix"] for x in d["each"].values()] == ["S102 4", "S102 7"]


def test_a_promo_and_a_country_not_given():
    b = {**BASE, "country": "", "formats": [{"descriptions": ["7\"", "EP", "Promo"]}]}
    d = alike.compare({"r1": BASE, "r2": b, "r3": b})
    assert d["head"] == "3 Discogs entries for Decca ED 2001 (1953)"
    assert d["each"]["r2"]["line"] == 'Country: not given. Format: 7", EP, Promo'
    assert alike.compare({"r1": BASE})["each"]["r1"]["about"].startswith("Decca ED 2001")
