"""The catalog number shown for a 45: the label's catalog field over a side code, and the
matched pressing's own number over a misread digit (pmg's review, 2026-12-13)."""
from types import SimpleNamespace

from crategoblin.price.rank import label_catno, near_version, shown_catno


def test_the_label_catalog_field_beats_a_side_code():
    assert label_catno([{"catalog_number": "LB-2445", "catalog_number_label": "55985"}]) == "55985"
    assert label_catno([{"catalog_number": "J CSP 6"}]) == "J CSP 6"
    assert label_catno([{}]) == ""


def test_a_matched_pressing_shows_its_own_number_when_close():
    p = SimpleNamespace(catno="F-53914", catnos=["F-55914"])
    assert shown_catno(p) == "F-55914"
    assert shown_catno(SimpleNamespace(catno="AE 354", catnos=["45-R298-49"])) == "AE 354"
    assert shown_catno(SimpleNamespace(catno="9390", catnos=[])) == "9390"


def test_a_master_shows_its_version_number_one_misread_character_away():
    nums = ["LSP-4318", "LSP 4318", "ST-1747", "AK-157"]
    assert near_version("LSP-4398", nums) == "LSP-4318"
    assert near_version("ST-1247", ["ST-1747"]) == "ST-1747"
    assert near_version("LM-1817", ["LSC 1817"]) == "LM-1817"  # mono and stereo
    assert near_version("5515", ["515"]) == "5515"          # a dropped digit is not a misread
    assert near_version("LSP-4318", nums) == "LSP-4318"
    assert near_version("CL 2001", ["CS 9999"]) == "CL 2001"
    p = SimpleNamespace(catno="LSP-4398", catnos=[], version_catnos=["LSP-4318"])
    assert shown_catno(p) == "LSP-4318"
