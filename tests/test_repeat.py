"""The same video again: caught before and after upload, re-runs, price refresh."""
import os
import shutil
import time

import pytest

pytest.importorskip("fastapi")
from crategoblin.web.store import fingerprint, sha256_of
from crategoblin.web.worker import Worker
from test_web import DATA, FIX, make, stub_runner, upload

OTHER = b"\x00\x00\x00\x18ftypqt  9999"  # another video


def finished(app, c, data=DATA, runner=stub_runner, **kw):
    job = upload(c, data=data, **kw)
    Worker(app.state.store, runner).run_one()
    return job


def fp_of(tmp_path, data):
    f = tmp_path / "v.mov"
    f.write_bytes(data)
    return fingerprint(f, len(data), 2)


def test_fingerprint_reads_start_middle_and_end(tmp_path):
    f = tmp_path / "v.bin"
    data = bytes(range(256)) * 40  # 10 KB
    f.write_bytes(data)
    import hashlib
    n = 1024
    want = hashlib.sha256(data[:n] + data[(len(data) - n) // 2:][:n] + data[-n:]).hexdigest()
    assert fingerprint(f, len(data), n / 1024 / 1024) == f"{len(data)}:{want}"
    assert sha256_of(f) == hashlib.sha256(data).hexdigest()


def test_fingerprint_hit_opens_the_results_without_uploading(tmp_path):
    app, c = make(tmp_path)
    job = finished(app, c)
    hit = c.get("/lookup", params={"fp": fp_of(tmp_path, DATA)}).json()
    assert hit["url"] == f"/jobs/{job}/results?seen=1" and hit["status"] == "done" and hit["what"]
    page = c.get(hit["url"]).text
    assert "Already processed" in page
    assert c.get("/lookup", params={"fp": fp_of(tmp_path, OTHER)}).json() == {}


def test_whole_file_hash_after_upload_lands_on_the_first_job(tmp_path):
    app, c = make(tmp_path)
    first = finished(app, c)
    again = upload(c, name="IMG_1 copy.MOV")
    store = app.state.store
    assert store.get(again).same_as == first and store.get(again).status == "done"
    assert not store.video(store.get(again)).exists()      # the copy is not kept
    assert store.next_queued() is None                      # and not processed again
    r = c.get(f"/jobs/{again}", follow_redirects=False)
    assert r.headers["location"] == f"/jobs/{first}/results?seen=1"
    assert c.get("/upload").text.count('class="job-name">IMG_1') == 1  # one entry in the list


def test_someone_elses_video_or_a_failed_one_is_not_a_repeat(tmp_path):
    from test_web import failing_runner
    app, c = make(tmp_path)
    store = app.state.store
    mine = finished(app, c)
    store.update(mine, owner="alice@example.com")           # same video, other person
    again = upload(c)
    assert store.get(again).same_as == "" and store.get(again).status == "queued"
    app2, c2 = make(tmp_path / "f", failing_runner)
    failed = finished(app2, c2, runner=failing_runner)
    assert app2.state.store.get(failed).status == "failed"
    assert c2.get("/lookup", params={"fp": fp_of(tmp_path, DATA)}).json() == {}
    retry = upload(c2)
    assert app2.state.store.get(retry).status == "queued"


def test_a_running_job_is_opened_not_repeated(tmp_path):
    _app, c = make(tmp_path)
    first = upload(c)                                         # queued, not yet run
    hit = c.get("/lookup", params={"fp": fp_of(tmp_path, DATA)}).json()
    assert hit["url"] == f"/jobs/{first}" and hit["status"] == "queued"


def changed_runner(job, video, run_dir, progress):
    stub_runner(job, video, run_dir, progress)
    import json
    rows = json.loads((run_dir / "ranked.json").read_text())
    rows[0]["title"] = "Fresh Pass"
    (run_dir / "ranked.json").write_text(json.dumps(rows))


def test_rerun_keeps_the_old_results_until_the_new_ones_are_ready(tmp_path):
    app, c = make(tmp_path)
    store = app.state.store
    job = finished(app, c)
    old = c.get(f"/jobs/{job}/results").text
    assert "Re-run" in old and "Refresh prices" not in old  # prices are fresh
    r = c.post(f"/jobs/{job}/rerun", data={"what": "full"}, follow_redirects=False)
    assert r.status_code == 303 and store.get(job).rerun == "full"
    during = c.get(f"/jobs/{job}/results").text
    assert "these results stay" in during and "Fresh Pass" not in during
    Worker(store, changed_runner).run_one()
    after = store.get(job)
    assert (after.status, after.rerun) == ("done", "")
    assert "Fresh Pass" in c.get(f"/jobs/{job}/results").text
    assert (store.dir(job) / "run.prev" / "ranked.json").exists()


def test_failed_rerun_leaves_the_results(tmp_path):
    from test_web import failing_runner
    app, c = make(tmp_path)
    store = app.state.store
    job = finished(app, c)
    c.post(f"/jobs/{job}/rerun", data={"what": "full"})
    Worker(store, failing_runner).run_one()
    page = c.get(f"/jobs/{job}/results").text
    assert store.get(job).status == "done" and "Re-run failed" in page
    assert not (store.dir(job) / "run.next").exists()


def test_old_prices_offer_a_price_only_refresh(tmp_path):
    app, c = make(tmp_path)
    store = app.state.store
    job = finished(app, c)
    ranked = store.run_dir(job) / "ranked.json"
    week = time.time() - 8 * 86400
    os.utime(ranked, (week, week))
    assert "Refresh prices" in c.get(f"/jobs/{job}/results").text
    c.post(f"/jobs/{job}/rerun", data={"what": "prices"})
    seen = []

    def price_only(job_, video, run_dir, progress):
        seen.append(sorted(p.name for p in run_dir.iterdir()))
        shutil.copy(FIX / "web_ranked.json", run_dir / "ranked.json")

    Worker(store, price_only).run_one()
    # the names and crops were carried over; only ranked.json was made again
    assert "ranked.json" not in seen[0] and "crop_0001_0001.0s.jpg" in seen[0]
    assert "Refresh prices" not in c.get(f"/jobs/{job}/results").text


def test_backfill_hashes_videos_stored_before(tmp_path):
    app, c = make(tmp_path)
    store = app.state.store
    job = finished(app, c)
    store.update(job, fingerprint="", sha256="")
    assert store.backfill_hashes(2) == 1
    assert store.get(job).sha256 == sha256_of(store.video(store.get(job)))
    assert store.backfill_hashes(2) == 0


def test_name_and_size_catch_a_repeat_before_reading_the_file(tmp_path):
    app, c = make(tmp_path)
    job = finished(app, c)                                       # IMG_1.MOV, 16 bytes
    hit = c.get("/lookup", params={"name": "IMG_1.MOV", "size": len(DATA)}).json()
    assert hit["url"] == f"/jobs/{job}/results?seen=1"
    for name, size in (("IMG_1.MOV", len(DATA) + 1), ("IMG_2.MOV", len(DATA)),
                       ("../IMG_1.MOV", 0)):
        assert c.get("/lookup", params={"name": name, "size": size}).json() == {}
    # a path in the name is ignored: only the file name is compared
    assert c.get("/lookup", params={"name": "x/IMG_1.MOV", "size": len(DATA)}).json()
    # a half-sent upload is not a repeat yet (its whole-file hash is not known)
    upload(c, data=OTHER, name="IMG_3.MOV", chunks=(4,))
    assert c.get("/lookup", params={"name": "IMG_3.MOV", "size": len(OTHER)}).json() == {}


def test_home_page_takes_several_videos(tmp_path):
    _app, c = make(tmp_path)
    page = c.get("/upload").text
    assert 'id="file" multiple' in page and 'id="queue"' in page and "window.WAIT_S = 20" in page
