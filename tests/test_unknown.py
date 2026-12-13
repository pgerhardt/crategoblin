"""Unknown covers: saved per person from a not-found or marked-wrong record, offline."""
import csv
import json
import shutil
import sqlite3
from pathlib import Path

import pytest

pytest.importorskip("jwt")
from fastapi.testclient import TestClient

from crategoblin.web.unknown import export, parse_link
from test_accounts import ALICE, BOB, app_for
from test_web import upload

FIX = Path(__file__).parent / "fixtures"


def test_links_are_read_from_urls_and_short_forms():
    assert parse_link("https://www.discogs.com/release/123-Some-Title") == ("release", "123")
    assert parse_link("https://www.discogs.com/master/45") == ("master", "45")
    assert parse_link("https://www.discogs.com/Artist-Title/release/77") == ("release", "77")
    assert parse_link("m9") == ("master", "9") and parse_link("88") == ("release", "88")
    assert parse_link("Cotton Patch Gospel") == ("", "")


def crate(tmp_path):
    app = app_for(tmp_path)
    c = TestClient(app, base_url="http://127.0.0.1:8790")
    job = upload(c, name="IMG_9.MOV", headers=ALICE)
    while app.state.worker.run_one():
        pass
    run = app.state.store.run_dir(job)
    recs = json.loads((run / "ranked.json").read_text())
    read = {"t": 33.0, "artist": "Cotton Patch Choir", "title": "Cotton Patch Gospel",
            "kind": "read", "id": "t330", "check": True, "crop": "crop_0001_0001.0s.jpg",
            "text": "COTTON PATCH GOSPEL", "conf": 0.0, "why": ["not found on Discogs"],
            "want": 0, "have": 0, "for_sale": 0, "value": None, "tier": "", "source": ""}
    (run / "ranked.json").write_text(json.dumps(recs + [read]))
    (run / "covers").mkdir(exist_ok=True)
    shutil.copy(FIX / "web_crop.jpg", run / "covers" / "crop_0001_0001.0s.jpg")
    return app, c, job, recs[0]


def test_save_a_not_found_record_and_name_it_later(tmp_path):
    app, c, job, _ = crate(tmp_path)
    page = c.get(f"/jobs/{job}/results", headers=ALICE).text
    assert "Save as unknown cover" in page
    r = c.post(f"/jobs/{job}/unknown", data={"t": "33.0", "link": ""}, headers=ALICE,
               follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/unknown#u-")
    uid = r.headers["location"].split("u-")[1]
    u = app.state.store.db.execute("select source, read_title, files from unknown").fetchone()
    assert u == ("not found", "Cotton Patch Gospel", "still,cover")
    assert c.get(f"/unknown/{uid}/still.jpg", headers=ALICE).status_code == 200
    c.post(f"/unknown/{uid}", data={"link": "https://www.discogs.com/release/5551",
                                    "name": ""}, headers=ALICE)
    page = c.get("/unknown", headers=ALICE).text
    assert "Cotton Patch Gospel" in page and "release/5551" in page
    assert "Saved as an unknown cover" in c.get(f"/jobs/{job}/results", headers=ALICE).text
    # saving again keeps one
    c.post(f"/jobs/{job}/unknown", data={"t": "33.0"}, headers=ALICE)
    assert app.state.store.db.execute("select count(*) from unknown").fetchone()[0] == 1


def test_a_sure_record_needs_a_wrong_verdict_first(tmp_path):
    app, c, job, rec = crate(tmp_path)
    k = f"{float(rec['t']):.1f}"
    assert c.post(f"/jobs/{job}/unknown", data={"t": k}, headers=ALICE).status_code == 400
    c.post(f"/jobs/{job}/rate", data={"rkey": k, "verdict": "-1"}, headers=ALICE)
    r = c.post(f"/jobs/{job}/unknown", data={"t": k, "name": "Real - Name"}, headers=ALICE,
               follow_redirects=False)
    assert r.status_code == 303
    assert app.state.store.db.execute("select source, name from unknown").fetchone() == (
        "review", "Real - Name")


def test_one_persons_unknown_covers_are_not_anothers(tmp_path):
    app, c, job, _ = crate(tmp_path)
    uid = c.post(f"/jobs/{job}/unknown", data={"t": "33.0"}, headers=ALICE,
                 follow_redirects=False).headers["location"].split("u-")[1]
    assert c.post(f"/jobs/{job}/unknown", data={"t": "33.0"}, headers=BOB).status_code == 404
    assert c.get(f"/unknown/{uid}/still.jpg", headers=BOB).status_code == 404
    assert c.post(f"/unknown/{uid}", data={"remove": "1"}, headers=BOB).status_code == 404
    assert "Cotton Patch" not in c.get("/unknown", headers=BOB).text
    assert c.get("/unknown/../../jobs.db/still.jpg", headers=ALICE).status_code == 404
    c.post(f"/unknown/{uid}", data={"remove": "1"}, headers=ALICE)
    assert "Cotton Patch" not in c.get("/unknown", headers=ALICE).text   # hidden, kept
    assert app.state.store.db.execute("select count(*) from unknown").fetchone()[0] == 1


def test_export_writes_images_and_a_csv_without_identities(tmp_path):
    app, c, job, _ = crate(tmp_path)
    c.post(f"/jobs/{job}/unknown", data={"t": "33.0", "link": "m42"}, headers=ALICE)
    root = app.state.store.root
    db = sqlite3.connect(root / "jobs.db")
    out = tmp_path / "out"
    assert export(root, db, out) == 1
    rows = list(csv.DictReader((out / "unknown.csv").open()))
    assert rows[0]["discogs_url"] == "https://www.discogs.com/master/42"
    assert rows[0]["person"] == "person 1"
    assert "alice" not in (out / "unknown.csv").read_text()
    assert len(list(out.glob("*_still.jpg"))) == 1 and len(list(out.glob("*_cover.jpg"))) == 1
