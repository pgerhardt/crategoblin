"""Typed text in "Name it" / Fix match (web/typed.py): no word is required, offline."""
import os
from pathlib import Path

import pytest

from crategoblin import config
from crategoblin.web import typed
from crategoblin.web.fixes import Fixes
from test_closest import fx  # noqa: F401  (the small catalog)
from test_fixes import FakeRel

ROOT = Path(__file__).parent.parent


def test_no_word_is_required_and_each_result_says_why(fx):  # noqa: F811
    out, heads = fx.loose("Dave Burgess whos gona cry challenge nonsenseword", "45")
    assert out[0]["ref"] == "m60" and out[0]["why"] and heads == {0: "Closest matches:"}
    assert fx.loose("qqqq zzzz", "45") == ([], {}) and fx.loose('" OR * (', "45") == ([], {})


def test_a_number_anywhere_with_or_without_its_spaces(fx):  # noqa: F811
    for q in ("45-R297-49", "45 r297 49", "some words 45-R297-49 and more"):
        out, _ = fx.loose(q, "45")
        assert (out[0]["ref"], out[0]["why"]) == ("r4", "same catalog number"), q


def test_a_song_on_a_45_finds_it(fx):  # noqa: F811
    out, _ = fx.loose("Singing the Blues Rose and a Baby Ruth Tops", "45")
    assert out[0]["ref"] == "m40"


def test_a_number_alone_does_not_beat_the_words_and_the_label_read_helps(fx):  # noqa: F811
    out, _ = fx.loose("420 burgess", "45")  # 420 is George Hamilton IV's number
    assert out[0]["ref"] == "m60"
    out, _ = fx.loose("blues", "45", seen="TOPS | 45-R297-49 | 1956")
    assert out[0]["ref"] == "r4" and out[0]["why"].endswith("45-R297-49 is on yours")


def test_numbers_and_one_letter_off():
    assert "ed2001" in typed.numbers("Sam's Song Deca ED 2001") and typed.numbers("Vol. 2") == []
    assert {"decca", "dcea", "dec"} <= typed.one_off("deca") and "deca" not in typed.one_off("deca")


MESSY = [  # what was typed, the kind of crate, the Discogs entries it may stand for
    ("Gary Crosby and Friend - Sam's Song Deca ED 2001", "45", {"r8939276", "r11941887"}),
    ("ED 2001 decca", "45", {"r8939276", "r11941887"}),
    ("ed-2001 sams song crosby", "45", {"r8939276", "r11941887"}),
    ("garry crosbey freind", "45", {"m1398335"}),
    ("Play a simple melody crosby matlock", "45", {"m817000", "m1398335"}),
    (("Gary Crosby Circa 1953 Format 7 inch 45 RPM Country USA Matrix S-102 Decca ED 2001 "
     "Track 1 Sam's Song (The Happy Tune) Track 2 Play a Simple Melody"), "45",
     {"r8939276", "r11941887"}),
    ("Rose and a Baby Ruth Gorge Hamilton", "45", None),
    ("hamilton baby ruth colonial", "45", None),
    ("motown monster hits pickwik", "lp", {"m1365936", "m844843"}),
    ("Pickwick SPC 3543", "lp", {"m1365936"}),
    ("spc3543 motown", "lp", {"m1365936"}),
]


def test_a_matrix_number_with_the_artist_on_the_real_catalog():
    """pmg, 2026-12-15: "s-102 crosby", on the card whose label also reads ED 2001."""
    root, cfg = Path(os.environ.get("CG_DATA_ROOT", ROOT)), config.load()
    if not all((root / cfg["catalog"][k]).exists() for k in ("db_path", "sides_db", "details_db")):
        pytest.skip("the full catalog is not here")
    f = Fixes({**cfg, "discogs": {}}, root, client=FakeRel({}), cached=FakeRel({}))
    seen = "MELODY | (S-102) | DECCA RECORDS, | ED 2001 | THE MOON WAS YELL"
    for q in ("s-102 crosby", "crosby s102", "S 102 Crosby", "s-102"):
        out, _ = f.loose(q, "45", seen=seen)
        assert {c["ref"] for c in out[:2]} == {"r8939276", "r11941887"}, q
    out, _ = f.loose("s-102 crosby", "45")
    assert all("Crosby" in c["artist"] for c in out[:3]) and out[0]["why"] == "matrix S-102"


def test_messy_text_on_the_real_catalog():
    root, cfg = Path(os.environ.get("CG_DATA_ROOT", ROOT)), config.load()
    if not (root / cfg["catalog"]["db_path"]).exists() or not (root / cfg["catalog"]["sides_db"]).exists():
        pytest.skip("the full catalog is not here")
    f = Fixes({**cfg, "discogs": {}}, root, client=FakeRel({}), cached=FakeRel({}))
    for q, kind, want in MESSY:
        out, _ = f.loose(q, kind)
        top = [{c["ref"], "m" + (f.entry(c["ref"], kind) or {}).get("master_id", "")} for c in out[:2]]
        if want is None:
            assert any("Baby Ruth" in c["title"] for c in out[:2]), q
        else:
            assert any(t & want for t in top), (q, [c["title"] for c in out])
