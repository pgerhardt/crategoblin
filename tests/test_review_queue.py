"""The Review tab: one queue of records waiting for this person's verdict, offline."""
import json
import os
import re
import time

import pytest

pytest.importorskip("jwt")
from fastapi.testclient import TestClient

from test_accounts import ALICE, BOB, app_for
from test_web import upload


def crate(tmp_path, name="IMG_9.MOV"):
    app = app_for(tmp_path)
    c = TestClient(app, base_url="http://127.0.0.1:8790")
    job = upload(c, name=name, headers=ALICE)
    while app.state.worker.run_one():
        pass
    run = app.state.store.run_dir(job)
    recs = json.loads((run / "ranked.json").read_text())
    for i, r in enumerate(recs):
        r["t"], r["check"] = float(10 * i + 5), i == 0  # the first is unsure
    (run / "ranked.json").write_text(json.dumps(recs))
    return app, c, job, recs


def cards(page):
    return re.findall(r'class="rv" id="rv-[^"]+" data-job="([^"]+)" data-rkey="([^"]+)"', page)


def test_unsure_records_wait_and_leave_once_rated(tmp_path):
    _app, c, job, _recs = crate(tmp_path)
    page = c.get("/review", headers=ALICE).text
    assert cards(page) == [(job, "5.0")]          # only the unsure one
    assert ">0 of 1<" in page and "if right</b>" in page
    assert 'href="/review"' in page and "Review, 1 waiting" in page   # the tab, with a count
    c.post(f"/jobs/{job}/rate", data={"rkey": "5.0", "verdict": "2"}, headers=ALICE)
    page = c.get("/review", headers=ALICE).text
    assert cards(page) == [] and "Nothing waits" in page and ">1 of 1<" in page
    assert cards(c.get("/review?rated=1", headers=ALICE).text) == [(job, "5.0")]


def test_unsure_answer_key_rows_join_after_the_apps_own(tmp_path):
    _app, c, job, recs = crate(tmp_path, name="IMG_77.MOV")
    if len(recs) < 2:
        pytest.skip("fixture has one record")
    keys = tmp_path / "eval" / "truth"
    keys.mkdir(parents=True)
    (keys / "IMG_77.csv").write_text("t_start,t_end,artist,title,confidence\n"
                                     "14.5,15.5,A,B,medium\n24.5,25.5,C,D,high\n")
    got = cards(c.get("/review", headers=ALICE).text)
    assert got == [(job, "5.0"), (job, "15.0")]


def test_visit_chip_filters_the_same_queue_and_people_are_kept_apart(tmp_path):
    app, c, job, _ = crate(tmp_path)
    c.get("/visits", headers=ALICE)  # files the loose video into a visit
    vid = app.state.store.db.execute("select visit from crates where job = ?",
                                     (job,)).fetchone()[0]
    r = c.get(f"/visits/{vid}/review", headers=ALICE, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/review?visit={vid}"
    assert f'href="/review?visit={vid}"' in c.get(f"/visits/{vid}", headers=ALICE).text
    assert cards(c.get(f"/review?visit={vid}", headers=ALICE).text) == [(job, "5.0")]
    assert cards(c.get("/review", headers=BOB).text) == []
    assert c.get(f"/review?visit={vid}", headers=BOB).status_code == 404
    assert c.get("/review/count", headers=BOB).json() == {"waiting": 0}
    assert c.get("/review/count", headers=ALICE).json() == {"waiting": 1}


def test_money_at_stake_comes_first_and_the_badge_counts_only_it(tmp_path):
    app, c, job, recs = crate(tmp_path, name="IMG_88.MOV")
    if len(recs) < 2:
        pytest.skip("fixture has one record")
    from crategoblin.web.push import TIERS
    top = app.state.flow.min_tier
    run = app.state.store.run_dir(job)
    for i, r in enumerate(recs):  # every one unsure; the later ones dearer
        r["check"], r["value"] = True, float(5 + 50 * i)
        r["tier"] = top if i else TIERS[0]
        r["trust"], r["price_for_sale"] = "high", 12  # not a thin market
    (run / "ranked.json").write_text(json.dumps(recs))
    os.utime(run / "ranked.json", (time.time() + 5, time.time() + 5))  # past the page cache
    got = [k for _, k in cards(c.get("/review", headers=ALICE).text)]
    assert len(got) == len(recs)
    assert got == sorted(got, key=lambda k: -float(k))   # dearest (latest) first
    assert c.get("/review/count", headers=ALICE).json() == {"waiting": len(recs) - 1}
