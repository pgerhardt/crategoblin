"""12-inch singles filed among LPs (identify/twelve.py, price/formats.py)."""
import sqlite3

import pytest

from crategoblin.identify import catalog, twelve
from crategoblin.price import formats


@pytest.fixture
def con():
    c = sqlite3.connect(":memory:")
    c.executescript(catalog.SCHEMA)
    for i, artist, title, kinds in [
            (1, "Stevie Wonder", "Skeletons", '12",7"'), (2, "Wilson Pickett", "In The Midnight Hour", "LP"),
            (3, "Wilson Pickett", "In The Midnight Hour", '12"'), (4, "Sparks", "All You Ever Think About Is Sex", '12"'),
            (5, "REO Speedwagon", "Keep The Fire Burnin'", '7"')]:
        c.execute("INSERT INTO masters VALUES (?,?,?,1987,NULL,?)", (i, artist, title, kinds))
    c.execute("INSERT INTO masters_fts(masters_fts) VALUES ('rebuild')")
    return c


def entry(artist, title, other=None, confident=True, text="", **kw):
    e = {"claude_read": {"artist": artist, "title": title, "confident": confident}, "ocr_text": text, **kw}
    if other:
        e["vlm_read"] = {"artist": other[0], "title": other[1]}
    return e


@pytest.mark.parametrize("e, named", [
    (entry("Stevie Wonder", "Skeletons", ("STEVIE WONDER", "SKELETONS")), "1"),   # two readers agree
    (entry("Stevie Wonder", "Skeletons"), None),                                  # one, and not printed
    (entry("Sparks", "All You Ever Think About Is Sex", text="PARKS | All You Ever | Think About | Is Sex"), "4"),
    (entry("Sparks", "All You Ever Think About Is Sex", confident=False,
           text="All You Ever Think About Is Sex"), None),
    (entry("Wilson Pickett", "In the Midnight Hour", ("Wilson Pickett", "In the Midnight Hour")), None),  # or the LP
    (entry("REO Speedwagon", "Keep The Fire Burnin'", ("REO Speedwagon", "Keep The Fire Burnin'")), None),  # 7-inch
    (entry("Stevie Wonder", "Skeletons", ("Stevie Wonder", "Skeletons"), handwriting="Stevie Wonder"), None),
    (entry("Stevie Wonder", "Skeletons", ("Stevie Wonder", "Skeletons"), method="ocr", master_id="9"), "9")])
def test_a_twelve_inch_single_is_named_last_and_only_when_sure(con, e, named):
    twelve.mark(con, [e], {"printed_share": 0.8})
    assert e.get("master_id") == named


def test_a_record_without_an_lp_is_priced_on_its_twelve_inch_pressings():
    cfg = {"allowed": ["LP"], "skip": ["Test Pressing"], "else": ['12"']}
    single = {"format": '12", Single', "major_formats": ["Vinyl"]}
    seven = {"format": '7", Single', "major_formats": ["Vinyl"]}
    lp = {"format": "LP, Album", "major_formats": ["Vinyl"]}
    assert formats.version_ok(single, formats.for_versions([single, seven], cfg))
    assert not formats.version_ok(seven, formats.for_versions([single, seven], cfg))
    assert not formats.version_ok(single, formats.for_versions([single, lp], cfg))  # an album's single
    assert formats.for_versions([single], {"allowed": ['7"']}) == {"allowed": ['7"']}
