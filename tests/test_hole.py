"""Words read inside a 45's centre hole are the record underneath's (pmg 2026-12-18)."""
import json

import cv2
import numpy as np

from crategoblin.web import hole


def picture(tmp_path):
    img = np.full((1200, 900, 3), 60, np.uint8)
    cv2.circle(img, (450, 600), 400, (15, 15, 15), -1)
    cv2.circle(img, (450, 600), 210, (40, 140, 230), -1)
    cv2.circle(img, (450, 600), 90, (230, 230, 230), -1)
    cv2.imwrite(str(tmp_path / "crop_0001_0004.8s.jpg"), img)
    cv2.imwrite(str(tmp_path / "crop_0002_0009.8s.jpg"), img)
    inside = [0.45, 0.48, 0.55, 0.52]   # the middle: through the hole
    outside = [0.40, 0.70, 0.60, 0.74]  # on the label below the hole
    lines = {"crop_0001_0004.8s.jpg": [{"text": "ROY HAMILTON", "box": inside},
                                       {"text": "LUIS OLIVEIRA", "box": outside}],
             "crop_0002_0009.8s.jpg": [{"text": "ROY HAMILTON", "box": outside}]}
    (tmp_path / "ocr_cache_v2.json").write_text(json.dumps(lines))


def test_a_guess_read_only_through_the_hole_is_the_next_records(tmp_path):
    picture(tmp_path)
    front = {"t": 4.8, "crop": "crop_0001_0004.8s.jpg", "artist": "", "title": "",
             "why": ["seen, not named", "may say: Roy Hamilton – So Let There Be Love"]}
    nxt = {"t": 9.8, "crop": "crop_0002_0009.8s.jpg", "artist": "Roy Hamilton",
           "title": "If I Loved You / So Let There Be Love", "why": []}
    hole.annotate(tmp_path, [front, nxt], True)
    assert not any(w.startswith("may say") for w in front["why"])
    assert front["hole_next"] == 9.8 and "check" not in nxt  # read outside its own hole


def test_a_guess_also_read_around_the_hole_stays(tmp_path):
    picture(tmp_path)
    r = {"t": 4.8, "crop": "crop_0001_0004.8s.jpg", "artist": "", "title": "",
         "why": ["may say: Luis Oliveira – Latin Dance Set"]}
    hole.annotate(tmp_path, [r], True)
    assert r["why"] == ["may say: Luis Oliveira – Latin Dance Set"]
    hole.annotate(tmp_path, [r], False)


def test_a_name_read_only_through_the_hole_is_unsure(tmp_path):
    picture(tmp_path)
    r = {"t": 4.8, "crop": "crop_0001_0004.8s.jpg", "artist": "Roy Hamilton", "title": "x",
         "why": []}
    hole.annotate(tmp_path, [r], True)
    assert r["check"] and "name read through the centre hole" in r["why"]
