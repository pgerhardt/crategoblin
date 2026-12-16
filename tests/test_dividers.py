"""A blank bin divider is no record; a black cover is (identify/dividers.py)."""
import json

import cv2
import numpy as np
import pytest

from crategoblin.identify import dividers as D

CFG = {"enabled": True, "sections": ["Rock", "Misc", "R&B/Soul", "Soundtracks", "Classical"]}


def line(text, x0, y0, x1, y1):
    return {"text": text, "box": [x0, y0, x1, y1], "conf": 0.99}


TAB = line("MISC.", 0.6, 0.41, 0.8, 0.44)


@pytest.fixture
def run(tmp_path):
    def picture(name, card=True):
        im = np.full((640, 360, 3), 190, np.uint8)
        im[400:] = np.random.default_rng(1).integers(60, 255, (240, 360, 3), np.uint8)
        if card:
            im[256:400] = 20
        cv2.imwrite(str(tmp_path / name), im)
    picture("crop_0001_0010.0s.jpg")
    picture("crop_0002_0010.6s.jpg")
    picture("crop_0003_0030.0s.jpg", card=False)
    return tmp_path


def entry(name, **kw):
    return {"crop": name, "t": float(name[10:16]), **kw}


def test_a_black_card_with_a_sections_tab_is_a_divider(run):
    e = entry("crop_0001_0010.0s.jpg")
    assert D.find(run, [e], {e["crop"]: [TAB]}, CFG) == {e["crop"]: "Misc"}
    assert D.find(run, [entry("crop_0003_0030.0s.jpg")], {"crop_0003_0030.0s.jpg": [TAB]}, CFG) == {}


def test_a_black_cover_is_not(run):
    e = entry("crop_0001_0010.0s.jpg")
    assert D.find(run, [e], {}, CFG) == {}  # no tab anywhere near
    print_on_it = line("HEALING", 0.1, 0.5, 0.4, 0.55)
    assert D.find(run, [e], {e["crop"]: [TAB, print_on_it]}, CFG) == {}
    other = line("THE TOURISTS", 0.1, 0.41, 0.5, 0.44)
    assert D.find(run, [e], {e["crop"]: [other]}, CFG) == {}
    named = {**e, "method": "vlm", "master_id": 1}
    assert D.find(run, [named], {e["crop"]: [TAB]}, CFG) == {}


def test_the_tab_may_be_on_the_picture_beside_it(run):
    e = entry("crop_0001_0010.0s.jpg")
    assert D.find(run, [e], {"crop_0002_0010.6s.jpg": [TAB]}, CFG) == {e["crop"]: "Misc"}


def test_a_tab_half_out_of_the_picture():
    assert D.tab("ndtrack", CFG) == "Soundtracks"
    assert D.tab("R·B/8", CFG, cut=True) == "R&B/Soul" and D.tab("R·B/8", CFG) == ""
    assert D.tab("ROCKPILE", CFG) == ""


def test_the_row_says_so_and_asks_nothing(tmp_path):
    (tmp_path / D.FILE).write_text(json.dumps({"a.jpg": "Misc", "b.jpg": "Misc"}))
    blank = {"kind": "read", "crop": "a.jpg", "title": None, "check": True}
    fixed = {"kind": "read", "crop": "b.jpg", "title": "Black Album", "check": True}
    off = D.annotate(tmp_path, [dict(blank)], False)[0]
    assert "divider" not in off and off["check"]
    got = D.annotate(tmp_path, [dict(blank), dict(fixed)], True)
    assert (got[0]["divider"], got[0]["check"]) == ("Misc", False) and "divider" not in got[1]
