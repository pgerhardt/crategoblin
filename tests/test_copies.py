"""Two copies of one record with a note each stay two rows (identify/copies.py)."""
import json

import cv2
import numpy as np

from crategoblin.identify import copies, storenote
from test_covercheck import CFG, cover, save

NOTES = {"max_price": 300}
GREEN, PINK = (70, 240, 220), (190, 110, 240)


def look(note=None, at=(0.7, 0.1), front=None):
    """The cover in a crate, a note on it; `front`: a note on the record standing before it."""
    im = cover(1)
    h, w = im.shape[:2]
    if note:
        x, y = int(at[0] * w), int(at[1] * h)
        im[y:y + int(0.16 * h), x:x + int(0.16 * w)] = note
    out = np.full((1024, 768, 3), 90, np.uint8)
    s = 560 / w
    flat = cv2.resize(im, None, fx=s, fy=s)
    out[200:200 + flat.shape[0], 100:660] = flat
    if front:
        out[560:] = 90
        out[640:740, 400:500] = front
    return out


def crate(tmp_path, *looks):
    run = tmp_path / "run"
    run.mkdir()
    names = [save(run / f"crop_{n:04d}_{n + 1:06.1f}s.jpg", im).name for n, im in enumerate(looks)]
    pred = {"t": 1.0, "merged_t": [n + 1.0 for n in range(1, len(looks))], "crop": names[0],
            "master_id": 5}
    row = {"t": 1.0, "crop": names[0], "kind": "master", "id": 5, "artist": "A", "title": "B",
           "check": False, "store_price": 10.0, "sightings": 1}
    return run, [row], [pred], names


def ask(picture, _q):
    """Reads the colour: the green note says $5, the pink one $10."""
    im = cv2.imread(str(picture))
    b = im[im.shape[0] // 2, im.shape[1] // 2, 0]
    return json.dumps({"price": "$10", "grade": "VG+ / NM-"} if b > 130
                      else {"price": "$5", "grade": "VG (on side)"})


def split(tmp_path, *looks, keep=frozenset()):
    run, rows, preds, names = crate(tmp_path, *looks)
    flat = save(tmp_path / "c.jpg", cover(1))
    found = {}
    n = copies.split(run, rows, preds, found, lambda *_: flat, CFG, NOTES, ask, keep)
    return n, rows, found, names, preds


def test_two_notes_are_two_rows(tmp_path):
    n, rows, found, names, preds = split(tmp_path, look(GREEN), look(GREEN),
                                         look(PINK, (0.4, 0.3)))
    assert n == 1 and [r["store_price"] for r in rows] == [5.0, 10.0]
    assert [r["t"] for r in rows] == [1.0, 3.0] and rows[1]["copy_of"] == "1.0"
    assert rows[0]["views"] == names[:2] and rows[1]["crop"] == names[2]
    assert [storenote.line(r) for r in rows] == ["VG", "VG+/NM-"]
    assert storenote.sticker(rows[1], found) == names[2]
    before = json.dumps(rows)
    storenote.fill(rows, preds, found)  # the notes read again: each row keeps its own
    assert json.dumps(rows) == before


def test_one_copy_stays_one(tmp_path):
    for n, looks in enumerate(((look(GREEN), look(GREEN, (0.75, 0.15))),    # its sleeve slipped
                               (look(GREEN), look(GREEN, front=PINK)),      # the front one's note
                               (look(GREEN), look()))):                     # none to be seen
        (tmp_path / str(n)).mkdir()
        added, rows, *_ = split(tmp_path / str(n), *looks)
        assert added == 0 and len(rows) == 1 and rows[0]["store_price"] == 10.0


def test_what_the_owner_ruled_on_stays(tmp_path):
    n, rows, *_ = split(tmp_path, look(GREEN), look(PINK, (0.4, 0.3)), keep={"1.0"})
    assert n == 0 and "views" not in rows[0]
