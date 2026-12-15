import json

import numpy as np
from PIL import Image

from crategoblin import config
from crategoblin.identify import moving, unnamed, vlm
from crategoblin.video import segment

CFG = {"model": "m", "workers": 1, "max_shared": 0.5, "reach": 4, "max_gap_seconds": 3.0}


def seg(a, b, best, sharp=100.0, glimpse=False):
    return segment.Segment(a, b, best, sharp, glimpse)


def test_the_sharpest_frames_between_two_cuts_are_picked():
    ts = np.arange(0, 6, 0.1)
    sharp = np.full(len(ts), 20.0)
    sharp[[25, 26, 35]] = [90, 80, 70]   # 2.5, 2.6 (too close to it), 3.5
    sharp[50] = 99                        # inside a cut
    segs = [seg(0, 2, 1), seg(2.2, 2.4, 2.3, 10, glimpse=True), seg(4, 6, 5)]
    assert [round(t, 1) for t, _ in segment.moving(ts, sharp, segs)] == [2.5, 3.5]
    assert segment.moving(ts, sharp, segs, per_gap=1) == [(ts[25], 90.0)]
    assert segment.moving(ts, sharp, segs, min_gap=2.5) == []  # no stretch that long
    assert segment.moving(ts, sharp, segs[:1]) == []


def crate(tmp_path, monkeypatch, reads, same=False, what="cover", sure=None):
    """Two listed records at 1 s and 5 s, and one frame per reading from 2.5 s on."""
    entries = [{"t": 1.0, "t_start": 0.5, "t_end": 2.0, "crop": "a.jpg", "artist": "Roger Williams",
                "title": "Near You", "master_id": "1", "method": "ocr"},
               {"t": 5.0, "t_start": 4.0, "t_end": 6.0, "crop": "b.jpg", "artist": "Andy Williams",
                "title": "Moon River", "master_id": "2", "method": "ocr"}]
    frames = [{"t": 2.5 + i / 2, "sharpness": 50 + i, "crop": f"m{i}.jpg"}
              for i in range(len(reads))]
    for k, name in enumerate(["a.jpg", "b.jpg", *(f["crop"] for f in frames)]):
        Image.new("RGB", (60, 80), (k * 40, 0, 0)).save(tmp_path / name)
    (tmp_path / "moving.json").write_text(json.dumps(frames))

    def ask(self, crop, prompt):
        if prompt == unnamed.SAME:
            return json.dumps({"same": same})
        if prompt == unnamed.WHAT:
            return json.dumps({"front": what})
        if prompt == unnamed.EMPTY:
            return '{"front": "record"}'
        artist, title = reads[int(crop.stem[1:])]
        return json.dumps({"is_record": True, "artist": artist, "title": title})

    def name(run, con, cfg, new, transport=None):
        for e in new:
            e.update(sure or {})
        return new

    monkeypatch.setattr(vlm.Client, "ask", ask)
    monkeypatch.setattr(vlm, "identify_run", name)
    before = json.dumps(entries)
    out = moving.add(tmp_path, None, entries, CFG)
    assert json.dumps([e for e in out if not e.get("moving")]) == before  # nothing else changes
    assert not (tmp_path / "moving_pairs").exists()
    return [e for e in out if e.get("moving")]


def test_a_cover_that_never_held_still_gets_one_row(tmp_path, monkeypatch):
    got = crate(tmp_path, monkeypatch, [("", "Spanish Guitar Music"), ("X", "SPANISH GUITAR MUSIC")])
    assert [(e["t"], e["unnamed"]) for e in got] == [(3.0, "show")]  # the sharper of the two


def test_a_listed_record_a_blur_or_a_disc_adds_nothing(tmp_path, monkeypatch):
    new = ("Mantovani", "All Time Greatest Hits")
    assert not crate(tmp_path, monkeypatch, [("ANDY WILLIAMS", "Moon River")])
    assert not crate(tmp_path, monkeypatch, [("Natalie Stein", "")])  # no title read
    assert not crate(tmp_path, monkeypatch, [new], same=True)
    assert not crate(tmp_path, monkeypatch, [new], same=None)         # no answer: in doubt, listed
    assert not crate(tmp_path, monkeypatch, [new], what="disc")
    assert crate(tmp_path, monkeypatch, [new])


def test_an_empty_crate_is_not_a_record_already_listed(tmp_path, monkeypatch):
    # Andy Williams flashed by 0.3 s before the empty crate, "the same" to the model
    entries = [{"t": 1.0, "crop": "a.jpg"}]
    Image.new("RGB", (60, 80)).save(tmp_path / "a.jpg")
    Image.new("RGB", (60, 80), (99, 0, 0)).save(tmp_path / "m.jpg")
    (tmp_path / "moving.json").write_text(json.dumps([{"t": 0.5, "sharpness": 9, "crop": "m.jpg"}]))
    front = {"a.jpg": "empty"}

    def ask(self, crop, prompt):
        if prompt == unnamed.SAME:
            return '{"same": true}'
        if prompt == unnamed.WHAT:
            return '{"front": "cover"}'
        if prompt == unnamed.EMPTY:
            return json.dumps({"front": front.get(crop.name, "record")})
        return '{"is_record": true, "artist": "Andy Williams", "title": "Moon River"}'

    monkeypatch.setattr(vlm.Client, "ask", ask)
    monkeypatch.setattr(vlm, "identify_run", lambda run, con, cfg, new, transport=None: new)
    assert [e["t"] for e in moving.add(tmp_path, None, entries, CFG)] == [0.5, 1.0]
    front.clear()  # a record nobody could name stands there: then it is that one
    assert [e["t"] for e in moving.add(tmp_path, None, entries, CFG)] == [1.0]


def test_only_a_sure_name_is_kept(tmp_path, monkeypatch):
    read = [("Mantovani", "All Time Greatest Hits")]
    named = {"method": "vlm", "master_id": "9", "title": "All Time Greatest Hits"}
    sure = crate(tmp_path, monkeypatch, read, sure={**named, "artist": "Mantovani"})
    assert sure[0]["master_id"] == "9" and "unnamed" not in sure[0]
    other = crate(tmp_path, monkeypatch, read, sure={**named, "artist": "Ray Conniff"})
    assert "master_id" not in other[0] and "artist" not in other[0] and other[0]["unnamed"] == "show"


def test_the_distance_counts_from_when_a_record_was_in_view():
    # its still was taken at 41.8 s, but it came into view at 38.9 s
    e = {"t": 41.8, "t_start": 38.9, "t_end": 40.1}
    assert moving.away(e, 38.7) < 0.3 and moving.away(e, 41.0) < 1


def test_on_for_lps_only():
    cfg = config.load()
    assert cfg["moving"]["enabled"] and not config.for_kind(cfg, "45")["moving"]["enabled"]


def test_frames_are_read_ahead_into_the_answer_cache(tmp_path):
    Image.new("RGB", (60, 80)).save(tmp_path / "m.jpg")
    cfg = {**CFG, "answer_cache": str(tmp_path / "answers")}
    assert moving.read_ahead(tmp_path, cfg, lambda m, c: "{}") == 0  # no moving.json
    (tmp_path / "moving.json").write_text(json.dumps([{"t": 0.5, "crop": "m.jpg"}]))
    assert moving.read_ahead(tmp_path, cfg, lambda m, c: "{}") == 1
    assert moving.read_ahead(tmp_path, cfg, lambda m, c: "{}") == 0  # known by now

    def away(messages, c):
        raise OSError("no model")
    (tmp_path / "answers").rename(tmp_path / "gone")
    assert moving.read_ahead(tmp_path, cfg, away) == 0  # never stops the run
