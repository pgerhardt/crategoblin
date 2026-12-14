"""A record's full-size still, offline: frames come from a fake decoder."""
import json

import numpy as np
import pytest

pytest.importorskip("cv2")
from crategoblin.web import still
from crategoblin.web.worker import Worker
from test_web import make, stub_runner, upload


def fake_frames(sharp_at):
    def frames(path, start=0.0, duration=None, **kw):
        seen.append((round(start, 2), round(duration, 2)))
        for i in range(10):
            t = start + i * 0.1
            img = np.full((64, 36, 3), 128, np.uint8)
            if abs(t - sharp_at) < 0.05:
                img[::2] = 0  # stripes: the sharpest frame
            yield t, img
    seen = []
    frames.seen = seen
    return frames


def test_sharpest_frame_near_the_segmenters_pick(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    (run / "predictions.json").write_text(json.dumps(
        [{"t": 5.0, "t_start": 4.2, "t_end": 9.0, "crop": "crop_0001_0005.0s.jpg"}]))
    video = tmp_path / "v.mov"
    video.write_bytes(b"x")
    fr = fake_frames(4.8)
    out = still.make(video, run, "crop_0001_0005.0s.jpg", run / "stills" / "a.jpg",
                     half=0.5, frames=fr)
    import cv2
    img = cv2.imread(str(out))
    assert img.shape[:2] == (64, 36) and img[0].mean() < 10    # full size, the striped one
    assert fr.seen == [(4.5, 1.0)]                               # 0.5 s either side
    assert still.make(video, run, "crop_0001_0005.0s.jpg", out, frames=None) == out  # kept
    assert still.make(video, run, "nope.jpg", run / "stills" / "b.jpg", frames=fr) is None


def test_picked_on_small_frames_then_decoded_once_at_full_size(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    (run / "predictions.json").write_text(json.dumps(
        [{"t": 5.0, "t_start": 4.2, "t_end": 9.0, "crop": "c.jpg"}]))
    video = tmp_path / "v.mov"
    video.write_bytes(b"x")
    widths, full = [], []

    def frames(path, start=0.0, duration=None, width=None, scale_first=False, **kw):
        widths.append(width)
        yield from fake_frames(4.8)(path, start, duration)

    def frame_at(path, t, width=None):
        full.append(round(t, 2))
        return np.zeros((128, 72, 3), np.uint8)

    out = still.make(video, run, "c.jpg", run / "stills" / "c.jpg", frames=frames,
                     pick_width=960, frame_at=frame_at)
    import cv2
    assert widths == [960] and full == [4.8]           # small frames, then the sharp one
    assert cv2.imread(str(out)).shape[:2] == (128, 72)  # the full-size frame is kept


def test_still_route_is_per_owner_and_details_load_it_lazily(tmp_path, monkeypatch):
    from crategoblin.video import decode
    monkeypatch.setattr(decode, "frames", fake_frames(1.0))
    app, c = make(tmp_path)
    job = upload(c)
    Worker(app.state.store, stub_runner).run_one()
    run = app.state.store.run_dir(job)
    (run / "predictions.json").write_text(json.dumps(
        [{"t": 1.0, "t_start": 0.5, "t_end": 1.5, "crop": "crop_0001_0001.0s.jpg"}]))
    page = c.get(f"/jobs/{job}/results").text
    assert f'data-src="/jobs/{job}/still/crop_0001_0001.0s.jpg?v=2"' in page
    assert ' src="/jobs/' + job + '/still' not in page           # not until opened
    r = c.get(f"/jobs/{job}/still/crop_0001_0001.0s.jpg")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert (run / "stills" / "crop_0001_0001.0s.jpg").exists()
    assert c.get(f"/jobs/{job}/still/..%2Fjobs.db").status_code == 404
    app.state.store.update(job, owner="someone@example.com")
    assert c.get(f"/jobs/{job}/still/crop_0001_0001.0s.jpg").status_code == 404


def test_cg_stills_makes_every_records_still_once(tmp_path, monkeypatch):
    import argparse

    from crategoblin import cli
    run = tmp_path / "run"
    run.mkdir()
    (run / "predictions.json").write_text(json.dumps(
        [{"t": 5.0, "t_start": 4.2, "t_end": 9.0, "crop": "a.jpg"},
         {"t": 7.0, "t_start": 6.5, "t_end": 7.5, "crop": "b.jpg"}]))
    (run / "ranked.json").write_text(json.dumps([{"crop": "a.jpg"}, {"crop": "b.jpg"},
                                                 {"crop": "a.jpg"}, {"t": 1}]))
    video = tmp_path / "v.mov"
    video.write_bytes(b"x")
    made = []

    def fake_make(v, r, crop, out, *a, **kw):
        made.append(crop)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"jpg")
        return out

    monkeypatch.setattr(still, "make", fake_make)
    assert cli.cmd_stills(argparse.Namespace(run_dir=str(run), video=str(video))) == 0
    assert sorted(made) == ["a.jpg", "b.jpg"]
    assert json.loads((run / "stills" / "done.json").read_text()) == {"records": 2, "made": 2}


def test_a_sharper_frame_of_the_next_sleeve_is_not_the_records_still(tmp_path):
    import cv2
    run = tmp_path / "run"
    run.mkdir()
    (run / "predictions.json").write_text(json.dumps(
        [{"t": 5.0, "t_start": 4.2, "t_end": 9.0, "crop": "c.jpg"}]))
    cv2.imwrite(str(run / "c.jpg"), np.full((64, 36, 3), 128, np.uint8))  # the record: grey
    video = tmp_path / "v.mov"
    video.write_bytes(b"x")

    def frames(path, start=0.0, duration=None, **kw):
        for i in range(10):
            img = np.full((64, 36, 3), 128, np.uint8)
            if i == 3:
                img[::2] = 0          # sharp, and still this record (half the rows darker)
                img[1::2] = 140
            if i == 7:
                img[:] = 255          # sharper still: the next sleeve, white with stripes
                img[::2] = 0
            yield start + i * 0.1, img
    out = still.make(video, run, "c.jpg", run / "stills" / "c.jpg", half=0.5, frames=frames,
                     max_change=70.0)
    img = cv2.imread(str(out))
    assert img[1].mean() > 130 and img[0].mean() < 10            # frame 3, not frame 7

    def elsewhere(path, start=0.0, duration=None, **kw):
        for i in range(3):
            yield start + i * 0.1, np.full((64, 36, 3), 250, np.uint8)
    out = still.make(video, run, "c.jpg", run / "stills" / "d.jpg", half=0.5,
                     frames=elsewhere, max_change=12.0)
    assert abs(cv2.imread(str(out)).mean() - 128) < 3            # none close: the crop itself


def test_the_frame_stepper_stays_in_the_records_stretch_and_keeps_frames(tmp_path, monkeypatch):
    from crategoblin.video import decode
    asked = []

    def frame_at(path, t, width=None):
        asked.append(round(t, 2))
        return np.zeros((32, 18, 3), np.uint8)
    monkeypatch.setattr(decode, "frame_at", frame_at)
    app, c = make(tmp_path)
    job = upload(c)
    Worker(app.state.store, stub_runner).run_one()
    run = app.state.store.run_dir(job)
    (run / "predictions.json").write_text(json.dumps(
        [{"t": 5.0, "t_start": 4.5, "t_end": 5.6, "crop": "crop_0001_0005.0s.jpg"}]))
    r = c.get(f"/jobs/{job}/step?crop=crop_0001_0005.0s.jpg&t=5.3")
    assert r.status_code == 200 and r.headers["x-frame-t"] == "5.25"   # quarter seconds
    assert c.get(f"/jobs/{job}/step?crop=crop_0001_0005.0s.jpg&t=99").headers["x-frame-t"] == "6.5"
    assert c.get(f"/jobs/{job}/step?crop=crop_0001_0005.0s.jpg&t=0").headers["x-frame-t"] == "3.5"
    c.get(f"/jobs/{job}/step?crop=crop_0001_0005.0s.jpg&t=5.25")      # kept on disk
    assert asked == [5.25, 6.5, 3.5] and (run / "steps" / "00005.25.jpg").exists()
    assert c.get(f"/jobs/{job}/step?crop=nope.jpg&t=5").status_code == 404
    assert c.get(f"/jobs/{job}/step?crop=..%2Fx.jpg&t=5").status_code == 404
    app.state.store.video(app.state.store.get(job)).unlink()            # video gone: no stepper
    assert c.get(f"/jobs/{job}/step?crop=crop_0001_0005.0s.jpg&t=4").status_code == 404
