"""Thumbs up / down on a record, offline."""
import json

import pytest

pytest.importorskip("fastapi")
from crategoblin.cli import export_ratings
from crategoblin.web.worker import Worker
from test_web import make, stub_runner, upload


def done_job(tmp_path):
    app, c = make(tmp_path)
    job = upload(c)
    Worker(app.state.store, stub_runner).run_one()
    recs = json.loads((app.state.store.run_dir(job) / "ranked.json").read_text())
    return app, c, job, recs


def key(r):
    return f"{float(r['t']):.1f}"


def test_tap_sets_switches_and_clears(tmp_path):
    app, c, job, recs = done_job(tmp_path)
    r = recs[0]
    rate = lambda v: c.post(f"/jobs/{job}/rate", data={"rkey": key(r), "verdict": v})
    assert rate(1).json() == {"verdict": 1}
    page = c.get(f"/jobs/{job}/results").text
    assert 'data-v="1" aria-label="Good catch" aria-pressed="true"' in page
    row = app.state.store.db.execute("select verdict, kind, id, title, value, conf, checked, "
                                     "crop, still, version from ratings").fetchone()
    assert row[:3] == (1, r["kind"], str(r["id"])) and row[3] == r["title"]
    assert row[4] == r["value"] and row[5] == r["conf"]
    assert row[7].endswith(r["crop"]) and "/stills/" in row[8]
    rate(-1)
    assert app.state.store.db.execute("select verdict from ratings").fetchall() == [(-1,)]
    rate(0)
    assert app.state.store.db.execute("select count(*) from ratings").fetchone()[0] == 0
    assert c.post(f"/jobs/{job}/rate", data={"rkey": "999.9", "verdict": 1}).status_code == 404
    assert rate(5).status_code == 400


def test_rerun_keeps_a_rating_on_the_same_match_and_marks_a_changed_one_stale(tmp_path):
    app, c, job, recs = done_job(tmp_path)
    a, b = recs[0], recs[1]
    for r in (a, b):
        c.post(f"/jobs/{job}/rate", data={"rkey": key(r), "verdict": 1})
    # a re-run names b's moment as another record
    f = app.state.store.run_dir(job) / "ranked.json"
    rows = json.loads(f.read_text())
    rows[1]["id"] = "424242"
    f.write_text(json.dumps(rows))
    page = c.get(f"/jobs/{job}/results").text
    assert page.count('aria-pressed="true"') == 1
    stale = dict(app.state.store.db.execute("select rkey, stale from ratings").fetchall())
    assert stale == {key(a): 0, key(b): 1}
    out = tmp_path / "export" / "ratings"
    assert export_ratings(app.state.store.root / "jobs.db", out) == 1
    line = json.loads(out.with_suffix(".jsonl").read_text())
    assert line["verdict"] == "good" and line["rkey"] == key(a)
    assert out.with_suffix(".csv").read_text().startswith("owner,job,rkey,verdict")
    assert export_ratings(app.state.store.root / "jobs.db", out, include_stale=True) == 2


def test_someone_elses_job_cannot_be_rated(tmp_path):
    app, c, job, recs = done_job(tmp_path)
    app.state.store.update(job, owner="someone@example.com")
    r = c.post(f"/jobs/{job}/rate", data={"rkey": key(recs[0]), "verdict": 1})
    assert r.status_code == 404
