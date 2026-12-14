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
    assert 'data-v="1" aria-pressed="true">Right<' in page and ">Wrong<" in page and ">Hold<" in page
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
    assert page.count('aria-pressed="true">') == 1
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


def test_check_pressing_group_and_a_thumbs_down_on_a_common_price(tmp_path):
    app, c, job, _recs = done_job(tmp_path)
    f = app.state.store.run_dir(job) / "ranked.json"
    rows = json.loads(f.read_text())
    a, b = rows[0], rows[1]
    a.update(kind="master", check=False, check_pressing=True, value=1.0, value_upside=19.95,
             upside_if="if 1957 original", source="lowest asking price over the 3 "
             "most-owned pressings", tells=["Original: Westminster XWN 18428, 1957 US",
                                            "Common: Westminster Gold WGM-8113, 1970 US"])
    b.update(kind="master", check=False, pressing="pressing identified from catalog "
             "number WGM-8113", source="lowest asking price, pressing identified from "
             "catalog number WGM-8113")
    f.write_text(json.dumps(rows))
    page = c.get(f"/jobs/{job}/results").text
    assert "Check pressing" in page and "common · $20 if 1957 original" in page
    assert "Original: Westminster XWN 18428, 1957 US<br>Common:" in page
    assert page.index("Check pressing") > page.index('class="title">' + b["title"].replace("'", "&#39;"))
    for r in (a, b):
        c.post(f"/jobs/{job}/rate", data={"rkey": key(r), "verdict": -1})
    out = tmp_path / "export" / "ratings"
    export_ratings(app.state.store.root / "jobs.db", out)
    got = {json.loads(x)["rkey"]: json.loads(x)["possible_missed_find"]
           for x in out.with_suffix(".jsonl").read_text().splitlines()}
    assert got == {key(a): 1, key(b): 0}   # b's pressing was read off the video


def test_a_thumb_settles_an_unsure_name_but_never_a_doubtful_price(tmp_path):
    from crategoblin.web import verdicts

    _app, c, job, recs = done_job(tmp_path)
    unsure = next(r for r in recs if r.get("check"))          # Four Centuries, no artist read
    sure = next(r for r in recs if not r.get("check"))
    page = c.get(f"/jobs/{job}/results").text
    assert page.index("To review") < page.index('class="title">' + unsure["title"])
    c.post(f"/jobs/{job}/rate", data={"rkey": key(unsure), "verdict": 1})
    c.post(f"/jobs/{job}/rate", data={"rkey": key(sure), "verdict": -1})
    page = c.get(f"/jobs/{job}/results").text
    assert page.index('class="title">' + unsure["title"]) < page.index("To review") < page.index('class="title">' + sure["title"])
    c.post(f"/jobs/{job}/rate", data={"rkey": key(unsure), "verdict": 0})   # undone
    page = c.get(f"/jobs/{job}/results").text
    assert page.index("To review") < page.index('class="title">' + unsure["title"])
    # the price guard stays: a one-listing price waits in check whatever the thumb says
    dear = {**unsure, "why": ["weak text match", "price from one listing"]}
    assert verdicts.apply([dear], {key(dear): 1})[0]["check"]
    flip = {**sure, "flip": True}
    out = verdicts.apply([flip], {key(flip): -1})[0]
    assert out["check"] and not out["flip"] and "marked wrong" in out["why"]


def test_review_page_saves_correct_incorrect_hold_and_exports_key_rows(tmp_path):
    import csv

    from crategoblin.web import review
    app, c, job, recs = done_job(tmp_path)
    page = c.get(f"/jobs/{job}/review")
    assert page.status_code == 200 and "0 of " + str(len(recs)) in page.text
    for word in ("Right", "Wrong", "Hold", "What is it?", "It&#39;s not on Discogs",
                 "Not a record (between records)"):
        assert word in page.text
    assert f'href="/jobs/{job}/review"' in c.get(f"/jobs/{job}/results").text
    a, b, d = recs[0], recs[1], recs[2]
    post = lambda r, v, **kw: c.post(f"/jobs/{job}/rate", data={"rkey": key(r), "verdict": v, **kw})
    assert post(a, 1, catno="45-R298").status_code == 200   # right record, number fixed
    assert post(b, -1, correction="Ronnie Self - Ain't I'm A Dog").status_code == 200
    assert post(d, 2).status_code == 200
    page = c.get(f"/jobs/{job}/review").text
    assert "3 of " + str(len(recs)) in page and "Ronnie Self - Ain&#39;t I&#39;m A Dog" in page
    # hold changes nothing shown; incorrect sends the record to Check these, as a thumb does
    res = c.get(f"/jobs/{job}/results").text
    assert "marked wrong" in res
    # picked moments only, and the unsure filter
    assert c.get(f"/jobs/{job}/review?at={a['t']}").text.count('class="rv"') == 1
    assert c.get(f"/jobs/{job}/review?only=unsure").status_code == 200
    out = tmp_path / "review.csv"
    n = review.export(app.state.store.root / "jobs.db", app.state.store.run_dir(job), job, out)
    rows = {r["verdict"]: r for r in csv.DictReader(out.open())}
    assert n == 3 and set(rows) == {"correct", "incorrect", "hold"}
    assert rows["correct"]["confidence"] == "high" and rows["correct"]["title"] == a["title"]
    assert rows["correct"]["catno"] == "45-R298" and "catalog number corrected" in rows["correct"]["notes"]
    assert "45-R298 (your fix" in page
    assert (rows["incorrect"]["artist"], rows["incorrect"]["title"]) == ("Ronnie Self",
                                                                          "Ain't I'm A Dog")
    assert rows["incorrect"]["master_id"] == rows["incorrect"]["release_id"] == ""
    assert rows["hold"]["confidence"] == "hold"
