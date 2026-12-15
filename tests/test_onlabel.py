"""Stickers and writing on a 45's label: one quiet line, the words themselves never kept."""
import json

import cv2
import numpy as np

from crategoblin import config
from crategoblin.identify import labelcrop, onlabel

CFG = {**config.load(config.DEFAULT_PATH)["vlm"], "workers": 1, "answer_cache": ""}


def run_dir(tmp_path, *names):
    for i, n in enumerate(names):
        img = np.full((900, 900, 3), 20 + i, np.uint8)  # (the answers' cache goes by the image)
        cv2.circle(img, (450, 450), 330, (40, 120, 220), -1)
        cv2.circle(img, (450, 450), 140, (15 + i, 15, 15), -1)
        cv2.imwrite(str(tmp_path / n), img)
    return [{"crop": n, "t": float(i)} for i, n in enumerate(names)]


def said(first, second):
    def transport(messages, _cfg):
        prompt = messages[0]["content"][1]["text"]
        return json.dumps({"is": second} if prompt == onlabel.SECOND else {"added": first})
    return transport


def spot(kind, box=(700, 100, 800, 200)):
    return {"kind": kind, "box": list(box), "words": "Private Name"}


def test_sticker_is_noted_with_its_picture_and_without_its_words(tmp_path):
    rows = run_dir(tmp_path, "a.jpg")
    assert labelcrop.crops(tmp_path, "a.jpg")
    assert onlabel.mark(tmp_path, rows, CFG, said([spot("sticker")], "handwriting")) == 1
    kept = (tmp_path / onlabel.FILE).read_text()
    assert "Private" not in kept
    assert [p.name for p in (tmp_path / onlabel.DIR).iterdir()] == [json.loads(kept)["a.jpg"]["pic"]]
    onlabel.annotate(tmp_path, rows)
    assert rows[0]["on_label"]["line"] == "sticker and writing"


def test_print_the_hole_and_one_sided_stamps_are_not_noted(tmp_path):
    rows = run_dir(tmp_path, "a.jpg")
    for n, (first, second) in enumerate([
            ([spot("sticker")], "printed"), ([spot("sticker")], "hole"), ([], "sticker"),
            ([spot("sticker", (450, 450, 550, 550))], "sticker"),  # through the centre hole
            ([{"kind": "sticker", "box": "none"}, "x"], "sticker")]):
        (tmp_path / "vlm_cache").exists() and [f.unlink() for f in (tmp_path / "vlm_cache").iterdir()]
        assert onlabel.mark(tmp_path, rows, CFG, said(first, second)) == 0, n
    assert "on_label" not in onlabel.annotate(tmp_path, rows)[0]
    for f in (tmp_path / "vlm_cache").iterdir():
        f.unlink()
    onlabel.mark(tmp_path, rows, CFG, said([spot("stamp")], "handwriting"))
    assert onlabel.annotate(tmp_path, rows)[0]["on_label"]["line"] == "writing"


def test_a_run_without_the_file_is_unchanged(tmp_path):
    assert onlabel.annotate(tmp_path, [{"crop": "a.jpg"}]) == [{"crop": "a.jpg"}]


def test_the_hole_taken_for_the_label_is_cut_again(tmp_path):
    rows = run_dir(tmp_path, "a.jpg")
    img = onlabel.label_of(tmp_path, "a.jpg", (450, 450, 140), 330)
    assert img.shape[0] > 650  # the whole label, not the hole
    assert labelcrop.crops(tmp_path, rows[0]["crop"])
    assert onlabel.label_of(tmp_path, "a.jpg", (450, 450, 330), 330).shape[0] > 650


def test_one_broken_place_does_not_lose_the_others(tmp_path):
    rows = run_dir(tmp_path, "a.jpg")

    def transport(messages, _cfg):
        if messages[0]["content"][1]["text"] == onlabel.SECOND:
            return '{"is": "sticker"}'
        return ('{"added": [{"kind": "sticker", "box": [700, 100, 800, 200], "words": "15"}, '
                '{"kind": "handwriting", "box": [250, 637, 337, 687], "words": "(x")}, {"kind": "st')
    assert onlabel.mark(tmp_path, rows, CFG, transport) == 1
