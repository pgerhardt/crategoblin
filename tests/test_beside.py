"""The still laid beside an entry's photo, and where the codes sit (web/beside.py), offline."""
import numpy as np
import pytest

from crategoblin.web import beside

cv2 = pytest.importorskip("cv2")


def line(text, x, y, conf=0.95):
    return {"text": text, "conf": conf, "box": [x - .05, y - .02, x + .05, y + .02]}


def test_codes_and_where_they_sit():
    got = beside.codes([line("ED 2001", .26, .65), line("(5-102)", .71, .67), line("1. SAM'S SONG", .5, .74),
                        line("45", .7, .38), line("(S-103)", .7, .9, conf=.4)])
    assert got == {"ed2ooi": ("ED 2001", "bottom left"), "sio2": ("5-102", "bottom right")}


def test_the_entry_whose_codes_sit_where_the_owners_do():
    a = {"e": ("ED 2001", "bottom right"), "s": ("S-102", "bottom left")}
    b = {"e": ("ED 2001", "bottom left"), "s": ("S-102", "bottom right")}
    got = beside.places({"r1": a, "r2": b}, {"r1": b, "r2": b})
    assert got["r1"] == {"where": "S-102 bottom left, ED 2001 bottom right", "fits": False}
    assert got["r2"]["fits"] is True
    assert beside.places({"r1": b, "r2": b}, {"r1": b, "r2": b}) == {}     # nothing sits elsewhere
    none = beside.places({"r1": a, "r2": b}, {"r1": {}, "r2": {}})
    assert [x["fits"] for x in none.values()] == [None, None]              # not read: not said


def test_the_photo_of_the_same_side_is_found_and_the_still_turned(tmp_path):
    rng = np.random.default_rng(3)
    side = [cv2.resize(rng.integers(0, 255, (60, 60, 3), np.uint8), (600, 600), interpolation=cv2.INTER_CUBIC)
            for _ in range(2)]
    m = cv2.getRotationMatrix2D((300, 300), 120, .8)
    files = []
    for n, im in enumerate(side):
        files.append(tmp_path / f"{n}.png")
        cv2.imwrite(str(files[-1]), im)
    own = tmp_path / "own.png"
    cv2.imwrite(str(own), cv2.warpAffine(side[1], m, (600, 600)))
    got = beside.compare(own, {"r1": files, "r2": files[:1]}, tmp_path / "out", "s", reader=lambda p: [])
    assert got["r1"]["n"] == 1 and got["r2"] == {}
    turned = cv2.imread(str(tmp_path / "out" / got["r1"]["mine"])).astype(int)
    assert np.abs(turned - side[1])[200:400, 200:400].mean() < 25          # upright again
