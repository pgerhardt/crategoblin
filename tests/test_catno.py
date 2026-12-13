"""The catalog number shown for a 45: the label's catalog field over a side code, and the
matched pressing's own number over a misread digit (pmg's review, 2026-12-13)."""
from types import SimpleNamespace

from crategoblin.price.rank import label_catno, shown_catno


def test_the_label_catalog_field_beats_a_side_code():
    assert label_catno([{"catalog_number": "LB-2445", "catalog_number_label": "55985"}]) == "55985"
    assert label_catno([{"catalog_number": "J CSP 6"}]) == "J CSP 6"
    assert label_catno([{}]) == ""


def test_a_matched_pressing_shows_its_own_number_when_close():
    p = SimpleNamespace(catno="F-53914", catnos=["F-55914"])
    assert shown_catno(p) == "F-55914"
    assert shown_catno(SimpleNamespace(catno="AE 354", catnos=["45-R298-49"])) == "AE 354"
    assert shown_catno(SimpleNamespace(catno="9390", catnos=[])) == "9390"
