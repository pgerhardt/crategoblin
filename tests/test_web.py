import json

"""Web app, offline: the pipeline is stubbed with a recorded ranked list."""
import base64
import shutil
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from crategoblin.web.app import create_app
from crategoblin.web.worker import Worker, stages

FIX = Path(__file__).parent / "fixtures"
CFG = {"web": {"data_dir": "web", "chunk_mb": 10, "max_upload_mb": 5, "poll_seconds": 2,
               "thumb_px": 40, "use_vlm": True, "use_claude": True}}
T = {"Tus-Resumable": "1.0.0"}
DATA = b"\x00\x00\x00\x18ftypqt  0123"  # starts like a .mov


def stub_runner(job, video, run_dir, progress):
    assert video.read_bytes() == DATA
    progress("Finding records", "3 segments")
    run_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(FIX / "web_ranked.json", run_dir / "ranked.json")
    shutil.copy(FIX / "web_crop.jpg", run_dir / "crop_0001_0001.0s.jpg")
    (run_dir / "claude_cost.json").write_text('{"usd_this_run": 0.0123}')


def failing_runner(job, video, run_dir, progress):
    raise RuntimeError("Naming them failed (see log)")


def make(tmp_path, runner=stub_runner):
    app = create_app(CFG, tmp_path, runner, start_worker=False)
    return app, TestClient(app)


def upload(c, data=DATA, name="IMG_1.MOV", chunks=(4, 12), headers=None):
    meta = "filename " + base64.b64encode(name.encode()).decode()
    r = c.post("/files", headers={**T, **(headers or {}), "Upload-Length": str(len(data)),
                                  "Upload-Metadata": meta})
    assert r.status_code == 201, r.text
    url, at = r.headers["Location"], 0
    for n in chunks:
        r = c.patch(url, content=data[at:at + n], headers={
            **T, **(headers or {}), "Content-Type": "application/offset+octet-stream", "Upload-Offset": str(at)})
        assert r.status_code == 204
        at = int(r.headers["Upload-Offset"])
    return url.split("/")[-1]


def test_upload_in_chunks_resumes_and_queues(tmp_path):
    app, c = make(tmp_path)
    job_id = upload(c, chunks=(4,))
    assert c.head(f"/files/{job_id}").headers["Upload-Offset"] == "4"
    # a chunk sent at the wrong offset is refused with the right one
    r = c.patch(f"/files/{job_id}", content=b"xx", headers={
        **T, "Content-Type": "application/offset+octet-stream", "Upload-Offset": "0"})
    assert r.status_code == 409 and r.headers["Upload-Offset"] == "4"
    r = c.patch(f"/files/{job_id}", content=DATA[4:], headers={
        **T, "Content-Type": "application/offset+octet-stream", "Upload-Offset": "4"})
    assert r.status_code == 204
    assert app.state.store.get(job_id).status == "queued"


def test_upload_limits(tmp_path):
    app, c = make(tmp_path)
    # bytes that are not a video are refused and the job fails
    r = c.post("/files", headers={**T, "Upload-Length": "16",
                                  "Upload-Metadata": "filename " + base64.b64encode(b"a.mov").decode()})
    bad = r.headers["X-Job"]
    r = c.patch(f"/files/{bad}", content=b"#!/bin/sh\nrm -rf", headers={
        **T, "Content-Type": "application/offset+octet-stream", "Upload-Offset": "0"})
    assert r.status_code == 415 and app.state.store.get(bad).status == "failed"
    r = c.post("/files", headers={**T, "Upload-Length": "16",
                                  "Upload-Metadata": "filename " + base64.b64encode(b"b.mov").decode()})
    r = c.patch(f"/files/{r.headers['X-Job']}", content=b"GIF89a-not-a-mov", headers={
        **T, "Content-Type": "application/offset+octet-stream", "Upload-Offset": "0"})
    assert r.status_code == 415
    # at most max_active_jobs videos in flight per person
    for i in range(3):  # three different clips (the same clip again resumes, see test_visits)
        upload(c, name=f"IMG_{i}.MOV", chunks=(4,))
    assert c.post("/files", headers={**T, "Upload-Length": "16", "Upload-Metadata":
                  "filename " + base64.b64encode(b"c.mov").decode()}).status_code == 429
    meta = "filename " + base64.b64encode(b"notes.txt").decode()
    assert c.post("/files", headers={**T, "Upload-Length": "10",
                                     "Upload-Metadata": meta}).status_code == 415
    assert c.post("/files", headers={**T, "Upload-Length": str(6 * 1024 * 1024)}
                  ).status_code == 413


def test_job_runs_and_results_render(tmp_path):
    app, c = make(tmp_path)
    job_id = upload(c)
    assert "Waiting" in c.get(f"/jobs/{job_id}").text
    assert Worker(app.state.store, stub_runner).run_one()
    job = app.state.store.get(job_id)
    assert job.status == "done" and job.usd == pytest.approx(0.0123)
    assert c.get(f"/jobs/{job_id}/progress").headers["X-Redirect"].endswith("/results")
    page = c.get(f"/jobs/{job_id}/results").text
    assert "Love Is..." in page and "FLIP" in page and "To review" in page
    assert page.index('class="title">' + "Love Is...") < page.index("To review") < page.index('class="title">' + "Four Centuries")
    assert "on Discogs</a>" in page and "Match" in page
    assert " open>" not in page                          # everything folded by default
    assert "Top rated" in page and "early version" in page
    assert c.get(f"/jobs/{job_id}/results?sort=listen").status_code == 200
    opened = c.get(f"/jobs/{job_id}/results?open=master-1146230").text
    assert "<details class=\"check\" open>" in opened    # opens its group too
    assert "id=\"master-1146230\" open>" in opened
    r = c.get(f"/jobs/{job_id}/thumb/crop_0001_0001.0s.jpg")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert r.headers["cache-control"] == "no-cache"           # plain crop: may be replaced
    straight = app.state.store.run_dir(job_id) / "covers" / "crop_0001_0001.0s.jpg"
    straight.write_bytes(b"\xff\xd8straight")
    r = c.get(f"/jobs/{job_id}/thumb/crop_0001_0001.0s.jpg")
    assert r.content == b"\xff\xd8straight" and "max-age" in r.headers["cache-control"]
    assert c.get(f"/jobs/{job_id}/thumb/..%2Fjobs.db").status_code == 404
    assert c.get("/jobs/zzz/results").status_code == 404
    # the list is reopened from disk by a fresh app
    _, c2 = make(tmp_path)
    assert "Love Is..." in c2.get(f"/jobs/{job_id}/results").text
    assert "ready" in c2.get("/upload").text


def test_failed_job_shows_error_and_restart_requeues(tmp_path):
    app, c = make(tmp_path, failing_runner)
    job_id = upload(c)
    Worker(app.state.store, failing_runner).run_one()
    assert "Naming them failed" in c.get(f"/jobs/{job_id}").text
    app.state.store.update(job_id, status="running")
    assert app.state.store.requeue_interrupted() == 1
    assert app.state.store.get(job_id).status == "queued"


def test_stages_follow_config(tmp_path):
    s = stages(tmp_path / "v.mov", tmp_path / "run", {"use_vlm": True, "use_claude": False})
    assert [n for n, _, _ in s] == ["Finding records", "Naming them", "Pricing", "Cover pictures",
                                    "Checking covers", "Reading labels", "Checking labels", "Likely names",
                                    "Two copies", "Keepers", "Notable pressings", "Pressing guides", "Cover art", "Stills"]
    assert s[-1][1][:1] == ["stills"] and s[-1][2].name == "done.json"
    assert s[1][1][-1] == "--vlm" and s[1][2].name == "predictions_vlm.json"
    s = stages(tmp_path / "v.mov", tmp_path / "run", {"use_vlm": False})
    assert [n for n, _, _ in s] == ["Finding records", "Naming them", "Pricing", "Keepers",
                                    "Notable pressings", "Pressing guides", "Cover art", "Stills"]


def test_progress_shows_best_so_far_while_running(tmp_path):
    app, c = make(tmp_path)
    job_id = upload(c)
    store = app.state.store
    store.update(job_id, status="running", stage="Pricing")
    rows = json.loads((FIX / "web_ranked.json").read_text())
    run = store.run_dir(job_id)
    run.mkdir(parents=True, exist_ok=True)
    (run / "ranked.partial.json").write_text(json.dumps(rows))
    page = c.get(f"/jobs/{job_id}/progress").text
    sure = [r for r in rows if not r["check"]]
    assert "Best so far" in page and sure[0]["title"] in page
    assert all(r["title"] not in page for r in rows if r["check"])
    store.update(job_id, status="done")
    (run / "ranked.json").write_text(json.dumps(rows))
    assert "Best so far" not in c.get(f"/jobs/{job_id}/progress").text


def test_a_dropped_chunk_keeps_what_arrived(tmp_path):
    """The phone locks mid-chunk: the bytes that arrived count, and the upload resumes there."""
    import asyncio

    app, c = make(tmp_path)
    meta = "filename " + base64.b64encode(b"IMG_9.MOV").decode()
    r = c.post("/files", headers={**T, "Upload-Length": str(len(DATA)), "Upload-Metadata": meta})
    url = r.headers["Location"]
    msgs = [{"type": "http.request", "body": DATA[:14], "more_body": True},
            {"type": "http.disconnect"}]

    async def receive():
        return msgs.pop(0) if msgs else {"type": "http.disconnect"}

    async def send(_):
        pass

    scope = {"type": "http", "method": "PATCH", "path": url, "raw_path": url.encode(),
             "query_string": b"", "root_path": "", "scheme": "http", "http_version": "1.1",
             "server": ("testserver", 80), "client": ("127.0.0.1", 1),
             "headers": [(k.lower().encode(), v.encode()) for k, v in {
                 **T, "Content-Type": "application/offset+octet-stream",
                 "Upload-Offset": "0", "Host": "testserver"}.items()]}
    asyncio.run(app(scope, receive, send))
    assert c.head(url, headers=T).headers["Upload-Offset"] == "14"
    r = c.patch(url, content=DATA[14:], headers={
        **T, "Content-Type": "application/offset+octet-stream", "Upload-Offset": "14"})
    assert r.status_code == 204 and r.headers["Upload-Offset"] == str(len(DATA))


def test_each_run_keeps_its_timings(tmp_path):
    import json as _json

    from crategoblin.web.worker import timing

    app, c = make(tmp_path)
    job_id = upload(c)
    assert Worker(app.state.store, stub_runner).run_one()
    run = app.state.store.run_dir(job_id)
    t = _json.loads((run / "timings.json").read_text())
    assert t["created"] <= t["upload_done"] <= t["started"] <= t["finished"]
    timing(run, "Naming them", start=10.0)
    timing(run, "Naming them", end=42.5)
    assert _json.loads((run / "timings.json").read_text())["stages"]["Naming them"]["seconds"] == 32.5


def test_where_in_the_crate():
    from crategoblin.web.app import in_crate

    assert in_crate(5, 100) == "near the front of the crate"
    assert in_crate(66, 100) == "about 2/3 of the way in"
    assert in_crate(95, 100) == "near the back of the crate"
    assert in_crate(5, None) == "" and in_crate(5, 0) == ""


def test_covers_are_straightened_beside_pricing(tmp_path, monkeypatch):
    import subprocess
    import threading
    import time as t

    from crategoblin import guard
    from crategoblin.web import worker

    run = tmp_path / "job" / "run"
    marks = []

    def fake_stages(video, run_dir, cfg):
        return [("Pricing", ["P"], run_dir / "ranked.json"),
                ("Cover pictures", ["C"], run_dir / "covers.json")]

    def fake_popen(cmd, cfg, **kw):
        what = cmd[-1]
        marks.append((what, "start", t.time()))
        out = run / ("ranked.json" if what == "P" else "covers.json")
        kw.pop("bufsize", None)
        p = subprocess.Popen(["sh", "-c", f"sleep 0.3; echo {what}; touch {out}"], **kw)
        return p, threading.Event()

    monkeypatch.setattr(worker, "stages", fake_stages)
    monkeypatch.setattr(guard, "popen", fake_popen)
    job = type("J", (), {"kind": "lp"})()
    worker.cli_runner({"stream": True})(job, tmp_path / "v.mov", run, lambda *a: None)
    starts: dict = {}
    for w, _, at in marks:
        starts.setdefault(w, at)
    assert abs(starts["C"] - starts["P"]) < 0.25  # side by side, not one after the other
    assert [w for w, ev, at in marks] == ["C", "P", "C"]  # and topped up on the final list
    assert (run / "ranked.json").exists() and (run / "covers.json").exists()
    log = (tmp_path / "job" / "log.txt").read_text()
    assert "== Cover pictures (beside Pricing)" in log and "C\n" in log


def test_a_misprint_shows_only_for_a_known_misprint_pressing(tmp_path):
    import json as _json
    import sqlite3 as _sq

    from crategoblin.web.misprint import Misprints
    db = tmp_path / "d.db"
    c = _sq.connect(db)
    c.execute("create table details (release_id integer primary key, master_id integer, "
              "formats text, positions text, identifiers text, labels text, country text, "
              "released text)")
    c.execute("insert into details values (25086703, 279399, ?, '', '', '', 'Canada', '1966')",
              (_json.dumps([{"name": "Vinyl", "text": "A Smith",
                             "descriptions": ["7\"", "Single", "Misprint"]}]),))
    c.commit()
    m = Misprints(db, {"rulings": [{"release": "5001621", "why": "Credits A. Smith"}]})
    assert m.why({"kind": "master", "id": "279399", "pressing_ids": ["25086703"]}).endswith(
        "misprint (A Smith)")
    assert m.why({"kind": "master", "id": "279399", "pressing_ids": []}) == ""   # album only
    assert m.why({"kind": "master", "id": "279399",
                  "fixed_url": "https://www.discogs.com/release/5001621"}) == "Credits A. Smith"
    assert m.why({"kind": "release", "id": "25086703", "check": True}) == ""      # unsure

    class Cached:  # a newer /releases answer counts (an edit since the dump)
        def release(self, rid):
            if rid != "4661894":
                raise KeyError(rid)
            return {"formats": [{"text": "", "descriptions": ["7\"", "Misprint"]}]}
    m2 = Misprints(db, {}, cached=Cached())
    assert m2.why({"kind": "release", "id": "4661894"}).startswith("Discogs lists")


def test_a_copy_fact_marks_one_copy_in_one_crate():
    from crategoblin.web import copyfact
    cfg = {"rulings": [{"job": "j1", "t": 81.9, "label": "Loose disc", "text": "in front of X"}]}
    got = copyfact.annotate("j1", [{"t": 81.9}, {"t": 12.0}, {"t": None}], cfg)
    assert [r.get("copy_fact") for r in got] == ["Loose disc: in front of X", None, None]
    assert "copy_fact" not in copyfact.annotate("j2", [{"t": 81.9}], cfg)[0]  # another crate
    assert "copy_fact" not in copyfact.annotate("j1", [{"t": 81.9}], None)[0]
