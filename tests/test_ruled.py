"""No re-run changes the name or match behind a row with a verdict (identify/ruled.py)."""
import json
import shutil

import pytest

from crategoblin import cli
from crategoblin.identify import ocr, ruled
from crategoblin.price import rank

OLD = [{"t": 1.0, "t_start": 0.8, "t_end": 1.4, "crop": "a.jpg", "method": "vlm",
        "artist": "A", "title": "Right", "master_id": "1"},
       {"t": 5.0, "t_start": 4.6, "t_end": 5.4, "crop": "b.jpg", "method": "ocr",
        "artist": "B", "title": "Other", "master_id": "2"},
       {"t": 9.0, "t_start": 8.8, "t_end": 9.4, "crop": "c.jpg",
        "vlm_read": {"artist": "C", "title": "Not In Discogs"}}]
# the re-run renames every moment, cuts the first one elsewhere, and meets record 1 earlier
NEW = [{"t": 0.3, "t_start": 0.2, "t_end": 0.4, "crop": "z.jpg", "method": "ocr",
        "artist": "A", "title": "Right", "master_id": "1"},
       {"t": 1.2, "t_start": 0.9, "t_end": 1.5, "crop": "a2.jpg", "method": "ocr",
        "artist": "X", "title": "Renamed", "master_id": "7"},
       {"t": 5.0, "t_start": 4.6, "t_end": 5.4, "crop": "b.jpg", "method": "ocr",
        "artist": "Y", "title": "Renamed Too", "master_id": "8"},
       {"t": 9.0, "t_start": 8.8, "t_end": 9.4, "crop": "c.jpg", "method": "ocr",
        "artist": "Z", "title": "Guess", "master_id": "9"}]


def a_run(d, preds):
    d.mkdir(parents=True, exist_ok=True)
    (d / "predictions_claude.json").write_text(json.dumps(preds))
    (d / "predictions.json").write_text(json.dumps([{"t": p["t"], "crop": p["crop"]}
                                                    for p in preds]))
    for p in preds:
        (d / p["crop"]).write_bytes(p["crop"].encode())
    return d


def shown(preds):
    return {f"{p.t:.1f}": p.id for p in rank.records(preds)}


def test_ruled_rows_come_back_as_they_were_and_the_others_follow_the_new_run(tmp_path):
    old, new = a_run(tmp_path / "run", OLD), a_run(tmp_path / "run.next", NEW)
    assert ruled.save(old, new, {"1.0", "9.0"}) == 2
    got = ruled.restore(new, NEW)
    assert [e for e in got if e["t"] in (1.0, 9.0)] == [OLD[0], OLD[2]]  # entry for entry
    assert shown(got) == {"1.0": "1", "5.0": "8"}  # 0:09 stays a read, not found on Discogs
    assert (new / "a.jpg").read_bytes() == b"a.jpg"
    assert "a.jpg" in {s["crop"] for s in json.loads((new / "predictions.json").read_text())}


def test_without_verdicts_a_re_run_is_untouched(tmp_path):
    old, new = a_run(tmp_path / "run", OLD), a_run(tmp_path / "run.next", NEW)
    assert ruled.save(old, new, set()) == 0
    assert ruled.restore(new, NEW) == NEW


def test_cg_identify_puts_ruled_rows_back(tmp_path, monkeypatch):
    """The real command, with OCR's answer stubbed: what pricing reads is the old match."""
    from crategoblin.identify import catalog, printed
    old, new = a_run(tmp_path / "run", OLD), a_run(tmp_path / "run.next", NEW)
    ruled.save(old, new, {"1.0"})
    monkeypatch.setattr(catalog, "connect", lambda *a, **k: None)
    monkeypatch.setattr(ocr, "identify_run", lambda *a, **k: [dict(e) for e in NEW])
    monkeypatch.setattr(printed, "settle", lambda *a, **k: 0)
    monkeypatch.setattr(cli, "_price_warmer", lambda *a, **k: None)
    assert cli.main(["identify", str(new)]) == 0
    got = json.loads((new / "predictions_ocr.json").read_text())
    assert shown(got)["1.0"] == "1"


@pytest.mark.parametrize("what", ["full", "prices"])
def test_a_re_run_in_the_app_keeps_the_match_and_the_verdict(tmp_path, what):
    pytest.importorskip("fastapi")
    from crategoblin.web.worker import Worker
    from test_repeat import finished
    from test_web import make

    app, c = make(tmp_path)
    store = app.state.store
    job = finished(app, c)
    run = store.run_dir(job)
    rows = json.loads((run / "ranked.json").read_text())[:2]
    for r, p in zip(rows, OLD):
        r.update(t=p["t"], kind="master", id=p["master_id"], title=p["title"], artist=p["artist"])
    (run / "ranked.json").write_text(json.dumps(rows))
    a_run(run, OLD)
    for key, verdict in (("1.0", 1), ("5.0", -1)):
        assert c.post(f"/jobs/{job}/rate", data={"rkey": key, "verdict": verdict}).status_code < 400

    def runner(job_, video, nxt, progress):
        f = nxt / "predictions_claude.json"
        if not f.exists():  # "full": named anew, and everything got another name
            shutil.copy(run / "predictions.json", nxt / "predictions.json")
            f.write_text(json.dumps(ruled.restore(nxt, NEW)))
        ids = shown(json.loads(f.read_text()))
        (nxt / "ranked.json").write_text(json.dumps(
            [{**rows[0], "t": float(t), "id": i} for t, i in ids.items()]))

    c.post(f"/jobs/{job}/rerun", data={"what": what})
    Worker(store, runner).run_one()
    assert store.get(job).status == "done" and not store.get(job).error
    after = {f"{r['t']:.1f}": r["id"] for r in json.loads((run / "ranked.json").read_text())}
    assert (after["1.0"], after["5.0"]) == ("1", "2")
    c.get(f"/jobs/{job}/results")
    assert store.db.execute("select rkey, verdict, stale from ratings order by t").fetchall() == [
        ("1.0", 1, 0), ("5.0", -1, 0)]


def test_the_next_record_stays_when_its_frames_touch_a_ruled_one(tmp_path):
    """Segovia at 0:20.1 of IMG_5922 begins where the ruled Rampal and Lagoya ends."""
    kept = {"t": 19.2, "t_start": 19.0, "t_end": 20.1, "crop": "a.jpg", "method": "vlm",
            "artist": "Rampal", "title": "In Concert", "master_id": "1"}
    after = {"t": 20.4, "t_start": 20.1, "t_end": 20.6, "crop": "b.jpg", "method": "vlm",
             "artist": "Segovia", "title": "My Favourite Works", "master_id": "2"}
    recut = {"t": 19.5, "t_start": 19.1, "t_end": 20.0, "crop": "c.jpg", "method": "ocr",
             "artist": "X", "title": "Renamed", "master_id": "3"}
    old, new = a_run(tmp_path / "run", [kept]), a_run(tmp_path / "run.next", [recut, after])
    assert ruled.save(old, new, {"19.2"}) == 1
    assert [e["master_id"] for e in ruled.restore(new, [recut, after])] == ["1", "2"]


def picture(seed):
    """A busy sleeve: lettering and shapes that only this seed draws."""
    cv2, np = pytest.importorskip("cv2"), pytest.importorskip("numpy")
    g = np.random.default_rng(seed)
    im = np.full((360, 360, 3), 230, np.uint8)
    for _ in range(90):
        x, y, w, h = (int(v) for v in g.integers(5, 320, 4))
        cv2.rectangle(im, (x, y), (x + w // 8 + 4, y + h // 8 + 4),
                      [int(v) for v in g.integers(0, 255, 3)], -1)
    return im


def a_live_crate(job_dir):
    """Stills named batch by batch, no predictions file: the second is named by the ranking
    only, the third by nobody."""
    import cv2
    run, b = job_dir / "run", job_dir / "live" / "b0001"
    b.mkdir(parents=True)
    run.mkdir()
    preds = [{"t": 1.0, "t_start": 1.0, "t_end": 1.0, "crop": "s0.jpg", "artist": "A",
              "title": "Sure", "master_id": "1", "method": "vlm"},
             {"t": 3.0, "t_start": 3.0, "t_end": 3.0, "crop": "s1.jpg", "unnamed": "show"},
             {"t": 5.0, "t_start": 5.0, "t_end": 5.0, "crop": "s2.jpg", "unnamed": "show"}]
    (b / "predictions_vlm.json").write_text(json.dumps(preds))
    (b / "predictions.json").write_text(json.dumps([{"t": p["t"], "crop": p["crop"]} for p in preds]))
    (run / "ranked.json").write_text(json.dumps([
        {"t": 1.0, "kind": "master", "id": "1", "artist": "A", "title": "Sure", "crop": "s0.jpg"},
        {"t": 3.0, "kind": "master", "id": "2", "artist": "B", "title": "By Title", "crop": "s1.jpg"},
        {"t": 5.0, "kind": "read", "id": "t50", "artist": "", "title": "", "crop": "s2.jpg"}]))
    for i in range(3):
        cv2.imwrite(str(run / f"s{i}.jpg"), picture(i))
    return run


def test_a_live_crates_answers_survive_its_full_video(tmp_path):
    import cv2
    run, nxt = a_live_crate(tmp_path), tmp_path / "run.next"
    nxt.mkdir()
    assert ruled.save(run, nxt, {"1.0", "3.0", "5.0"}) == 3
    # the video's clock is a little off, it names one sleeve wrong and finds one more record
    for i, f in enumerate(("v0.jpg", "v1.jpg", "v2.jpg")):
        cv2.imwrite(str(nxt / f), picture(i)[6:350, 4:352])
    cv2.imwrite(str(nxt / "v3.jpg"), picture(9))
    new = [{"t": 1.4, "t_start": 1.2, "t_end": 1.8, "crop": "v0.jpg", "artist": "X",
            "title": "Wrong", "master_id": "77"},
           {"t": 3.6, "t_start": 3.3, "t_end": 3.9, "crop": "v1.jpg", "artist": "B",
            "title": "By Title", "master_id": "2"},
           {"t": 4.2, "t_start": 4.0, "t_end": 4.4, "crop": "v3.jpg", "artist": "N",
            "title": "New", "master_id": "5"},
           {"t": 5.3, "t_start": 5.1, "t_end": 5.6, "crop": "v2.jpg", "unnamed": "show"}]
    (nxt / "predictions.json").write_text(json.dumps([{"t": e["t"], "crop": e["crop"]} for e in new]))
    got = ruled.restore(nxt, new)
    assert [(e["t"], e.get("master_id")) for e in got] == [
        (1.0, "1"), (3.0, "2"), (4.2, "5"), (5.0, None)]
    assert (nxt / "s1.jpg").exists()


def test_a_re_run_that_would_lose_an_answer_leaves_the_list_alone(tmp_path):
    pytest.importorskip("fastapi")
    from crategoblin.web.worker import Worker
    from test_repeat import finished
    from test_web import make

    app, c = make(tmp_path)
    store = app.state.store
    job = finished(app, c)
    run = store.run_dir(job)
    rows = json.loads((run / "ranked.json").read_text())
    key = f"{rows[0]['t']:.1f}"

    def runner(job_, video, nxt, progress):  # an answer comes in while it runs
        c.post(f"/jobs/{job}/mark", data={"rkey": key, "name": "row", "value": "discard"})
        (nxt / "ranked.json").write_text(json.dumps([{**rows[0], "t": rows[0]["t"] + 0.4}]))

    c.post(f"/jobs/{job}/rerun", data={"what": "full"})
    Worker(store, runner).run_one()
    assert json.loads((run / "ranked.json").read_text()) == rows
    assert "lose 1 of your answers" in store.get(job).error
    assert key in store.ruled(job)  # a mark counts as an answer
    assert ruled.lost(run, run, {key, "999.0"}) == []
