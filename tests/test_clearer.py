"""The frame a record's name was read best on (identify/clearer.py)."""
import json

import numpy as np

from crategoblin.identify import clearer as C


def ln(text, x0, y0, x1, y1):
    return {"text": text, "box": [x0, y0, x1, y1], "conf": 0.99}


BIG, TITLE = ln("ELUIS", 0.0, 0.46, 0.5, 0.58), ln("MOODY BLUE", 0.1, 0.55, 0.4, 0.59)
NOTE = [ln("ELVIS", 0.67, 0.538, 0.73, 0.550), ln("MOODY BLUE", 0.63, 0.544, 0.76, 0.560),
        ln("1977", 0.73, 0.552, 0.77, 0.562)]
MOODY = {"artist": "Elvis Presley", "title": "Moody Blue", "master_id": 133332}
LOOK = {"crop": "a.jpg", "t": 141.6, "t_start": 140.0, "t_end": 142.6, "ocr_text": "ELVIS"}


def frame(t, crop, **kw):
    return {"t": t, "crop": crop, "of": 0, **kw}


def test_a_look_takes_the_frame_that_shows_the_whole_title():
    f = frame(140.6, "f.jpg", **MOODY)
    assert C.better(LOOK, [f], {"f.jpg": [BIG, TITLE, *NOTE]}, set()) is f
    # the neighbour goes by that name: the frame shows the neighbour
    assert C.better(LOOK, [f], {"f.jpg": [BIG, TITLE]}, {C.merge.identity(MOODY)}) is None
    # nothing in common with what was read first
    other = {**LOOK, "ocr_text": "FACES"}
    assert C.better(other, [f], {"f.jpg": [BIG, TITLE]}, set()) is None


def test_the_shops_note_never_names_a_record():
    f = frame(140.6, "f.jpg", **MOODY)
    assert C.printed([BIG, *NOTE]) == [BIG]
    assert C.better(LOOK, [f], {"f.jpg": [BIG, *NOTE]}, set()) is None


def test_a_title_that_only_repeats_the_act_says_nothing():
    own = {"artist": "Crosby & Nash", "title": "Crosby & Nash", "master_id": 5}
    f = frame(140.6, "f.jpg", **own)
    assert C.better(LOOK | {"ocr_text": "CROSBY"}, [f],
                    {"f.jpg": [ln("CROSBY & NASH", 0.1, 0.4, 0.6, 0.5)]}, set()) is None


def test_a_name_whose_title_was_read_stays():
    feliciano = {"artist": "Jose Feliciano", "title": "Feliciano!", "master_id": 1}
    fire = {"artist": "Jose Feliciano", "title": "Light My Fire", "master_id": 2}
    f = frame(140.6, "f.jpg", **fire)
    lines = {"f.jpg": [ln("JOSE FELICIANO", 0.1, 0.4, 0.6, 0.45),
                       ln("LIGHT MY FIRE", 0.1, 0.6, 0.6, 0.65)]}
    assert C.better({**LOOK, **feliciano, "ocr_text": "FELICIANO!"}, [f], lines, set()) is None
    # another act's record never replaces a name
    abdul = {"artist": "Paula Abdul", "title": "Forever Your Girl", "master_id": 3}
    assert C.better({**LOOK, **abdul, "ocr_text": "PAULA"}, [f], lines, set()) is None


def test_a_right_name_keeps_its_sharpest_picture():
    f = frame(140.6, "f.jpg", **MOODY)
    assert C.better({**LOOK, **MOODY}, [f], {"f.jpg": [BIG, TITLE]}, set()) is None
    assert C.unspelled(LOOK) and C.unspelled({**LOOK, **MOODY})
    assert not C.unspelled({**LOOK, **MOODY, "ocr_text": "ELVIS MOODY BLUE"})


def test_other_moments_of_a_look():
    assert C.times(LOOK, 0.3, 5) == [140.0, 140.6, 141.2, 141.8, 142.4] or len(
        C.times(LOOK, 0.3, 5)) == 5
    assert C.times({"t": 5.0}, 0.3, 5) == []


def test_look_swaps_the_picture_and_keeps_the_time(tmp_path, monkeypatch):
    asked = []

    def named(sub, con, vcfg, looks, transport=None):
        return [{**f, **(MOODY if f["t"] < 141 else {})} for f in looks]

    def ocr_run(sub, con, icfg, read=None):
        looks = json.loads((sub / "predictions.json").read_text())
        (sub / C.ocr.CACHE_NAME).write_text(json.dumps(
            {f["crop"]: [BIG, TITLE, *NOTE] for f in looks}))
        return looks

    monkeypatch.setattr(C.ocr, "identify_run", ocr_run)
    monkeypatch.setattr(C.ocr, "_load_cache", lambda p: json.loads(p.read_text()))
    monkeypatch.setattr(C.vlm, "identify_run", named)

    def picture(video, t):
        asked.append(t)
        return np.zeros((8, 8, 3), np.uint8)
    full = {**MOODY, "crop": "b.jpg", "t": 150.0, "t_start": 149.0, "t_end": 151.0,
            "ocr_text": "ELVIS PRESLEY MOODY BLUE"}
    preds = [{**LOOK, "merged_t": [139.0]}, dict(full)]
    got = C.look(tmp_path, tmp_path / "v.mov", None, preds, {"frames": 5}, {}, {}, frame=picture)
    assert got == [preds[0]] and preds[1] == full and all(t < 145 for t in asked)
    e = preds[0]
    assert e["master_id"] == 133332 and e["t"] == 141.6 and e["merged_t"] == [139.0]
    assert e["clearer"]["crop"] == "a.jpg" and (tmp_path / e["crop"]).exists()
