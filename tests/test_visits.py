"""Store visits, crates, finds, nearby stores and alerts, offline (pipeline stubbed)."""
import base64
import json
import re
import shutil
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from crategoblin.web import app as app_mod
from crategoblin.web.app import create_app
from crategoblin.web.places import Places, parse
from crategoblin.web.push import alert_for

FIX = Path(__file__).parent / "fixtures"
CFG = {"web": {"data_dir": "web", "chunk_mb": 10, "max_upload_mb": 5, "poll_seconds": 2,
               "thumb_px": 40, "min_clip_seconds": 5, "max_active_jobs": 9},
       "places": {"provider": "osm", "radius_m": 150, "results": 3},
       "push": {"min_tier": "gold"}}
T = {"Tus-Resumable": "1.0.0"}
OVERPASS = json.dumps({"elements": [
    {"type": "node", "lat": 30.2700, "lon": -97.7500, "tags": {"name": "Corner Cafe", "shop": "coffee"}},
    {"type": "way", "center": {"lat": 30.2702, "lon": -97.7502},
     "tags": {"name": "Goodwill", "shop": "charity"}},
    {"type": "node", "lat": 30.2750, "lon": -97.7500, "tags": {"name": "Waterloo Records", "shop": "music"}},
    {"type": "node", "lat": 30.2701, "lon": -97.7501, "tags": {"shop": "second_hand"}},
]}).encode()


def video(n: int) -> bytes:
    return b"\x00\x00\x00\x18ftypqt  " + bytes([n]) * 8


def stub_runner(job, video_path, run_dir, progress):
    run_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(FIX / "web_ranked.json", run_dir / "ranked.json")
    shutil.copy(FIX / "web_crop.jpg", run_dir / "crop_0001_0001.0s.jpg")


@pytest.fixture
def filmed(monkeypatch):
    """Each upload's filming time and length, by its first distinct byte."""
    when = {}

    def recorded(path):
        b = Path(path).read_bytes()[12]
        return when.get(b, (None, None))

    from crategoblin.video import decode
    monkeypatch.setattr(decode, "recorded", recorded)
    monkeypatch.setattr(decode, "located", lambda path: None)
    return when


def make(tmp_path, sent=None):
    calls = []

    def fetch(url, body, timeout):
        calls.append(body)
        return OVERPASS

    def send(sub, payload):
        sent.append((sub["endpoint"], json.loads(payload)))
        return 410 if "gone" in sub["endpoint"] else 201

    app = create_app(CFG, tmp_path, stub_runner, start_worker=False, places_fetch=fetch,
                     push_send=send if sent is not None else None)
    return app, TestClient(app), calls


def upload(c, data, name="IMG_1.MOV", visit=""):
    meta = "filename " + base64.b64encode(name.encode()).decode()
    if visit:
        meta += ",visit " + base64.b64encode(visit.encode()).decode()
    r = c.post("/files", headers={**T, "Upload-Length": str(len(data)), "Upload-Metadata": meta})
    assert r.status_code == 201, r.text
    r = c.patch(r.headers["Location"], content=data, headers={
        **T, "Content-Type": "application/offset+octet-stream", "Upload-Offset": "0"})
    assert r.status_code == 204
    return r.request.url.path.split("/")[-1]


def test_places_prefers_record_shops_then_distance():
    found = parse(OVERPASS, 30.2700, -97.7500, 5)
    assert [p["name"] for p in found] == ["Goodwill", "Waterloo Records", "Corner Cafe"]
    assert found[0]["m"] < 50
    assert Places({"provider": "none"}).near(30.27, -97.75) == []


def test_places_endpoint_asks_once_per_spot(tmp_path):
    _app, c, calls = make(tmp_path)
    a = c.get("/places", params={"lat": 30.27, "lon": -97.75}).json()["places"]
    c.get("/places", params={"lat": 30.27001, "lon": -97.75001})
    assert a[0]["name"] == "Goodwill" and len(a) == 3 and len(calls) == 1


def test_visit_numbers_crates_by_filming_and_hides_short_clips(tmp_path, filmed):
    app, c, _ = make(tmp_path)
    assert "Start visit" in c.get("/").text
    c.post("/visits", data={"name": "Goodwill on Lamar", "lat": "30.27", "lon": "-97.75"})
    home = c.get("/").text
    assert "Goodwill on Lamar" in home and "Crate 1" in home
    assert "45s: a stack of 7-inch singles" in home  # the 45s switch on the Record page
    vid = app.state.store.db.execute("select id from visits").fetchone()[0]
    filmed[2] = (1_000_200.0, 90.0)   # filmed second, sent first
    filmed[1] = (1_000_100.0, 80.0)
    filmed[3] = (1_000_300.0, 1.4)    # an accidental tap
    second = upload(c, video(2), "IMG_2.MOV", vid)
    first = upload(c, video(1), "IMG_1.MOV")       # no visit named: the open one
    upload(c, video(3), "IMG_3.MOV", vid)
    crates = c.get(f"/visits/{vid}/crates").text
    assert crates.index(f"/jobs/{first}") < crates.index(f"/jobs/{second}")
    assert "Crate 3" not in crates
    page = c.get(f"/visits/{vid}").text
    assert "1 short clip hidden" in page
    assert "IMG_3.MOV" in c.get(f"/visits/{vid}?all=1").text
    assert "Crate 3" in c.get("/").text                    # the next one to record
    while app.state.worker.run_one():
        pass
    r = c.get(f"/jobs/{first}/results").text
    assert "Crate 1" in r and "Goodwill on Lamar" in r
    rows = re.findall(r'<a class="rec[^"]*".*?</a>', c.get(f"/visits/{vid}").text, re.DOTALL)
    assert rows  # the Records tab: each row a 48 px thumbnail (sized even without CSS) + name
    for row in rows:
        assert re.search(r'<img class="th"[^>]* width="48" height="48"', row), row
        assert 'class="names"' in row and 'class="title"' in row, row
    rv = c.get(f"/visits/{vid}/review")   # the Review queue, filtered to this visit
    assert rv.status_code == 200 and str(rv.url).endswith(f"/review?visit={vid}")
    assert f'href="/review?visit={vid}"' in c.get(f"/visits/{vid}").text
    for job in (first, second):  # each crate's own Review still has every record
        assert f'data-job="{job}"' in c.get(f"/jobs/{job}/review").text
    c.post(f"/jobs/{first}/label", data={"label": "Jazz bin"})
    assert "Jazz bin" in c.get(f"/visits/{vid}/crates").text
    c.post(f"/visits/{vid}/end")
    assert "Start visit" in c.get("/").text


def test_loose_videos_get_a_visit_per_day_and_finds_list_them(tmp_path, filmed):
    app, c, _ = make(tmp_path)
    filmed[1] = (1_765_500_000.0, 60.0)
    job = upload(c, video(1))
    app.state.worker.run_one()
    page = c.get("/visits").text
    assert "Videos, " in page and "1 crate" in page
    finds = c.get("/finds").text
    assert "Love Is..." in finds and "Crate 1" in finds and "FLIP" in finds
    assert "Love Is..." in c.get("/finds?f=flip").text
    assert "Love Is..." not in c.get("/finds?f=quest").text
    assert c.get(f"/jobs/{job}/results").status_code == 200


def test_someone_elses_visit_is_not_found(tmp_path):
    app, c, _ = make(tmp_path)
    from crategoblin.web.visits import Visits
    other = Visits(app.state.store).start("bob@example.com", "Bob's store")
    assert c.get(f"/visits/{other.id}").status_code == 404
    assert c.post(f"/visits/{other.id}/end").status_code == 404


def test_alert_once_per_crate_and_gone_phones_are_forgotten(tmp_path, filmed):
    sent = []
    app, c, _ = make(tmp_path, sent)
    assert c.get("/push/key").json()["on"]
    for ep in ("https://push.example/phone", "https://push.example/gone"):
        r = c.post("/push/subscribe", content=json.dumps(
            {"endpoint": ep, "keys": {"p256dh": "x", "auth": "y"}}))
        assert r.status_code == 200
    assert c.post("/push/subscribe", content=b'{"endpoint": "http://x"}').status_code == 400
    c.post("/visits", data={"name": "Goodwill on Lamar"})
    job = upload(c, video(1))
    app.state.worker.run_one()
    for _ in range(50):
        if len(sent) >= 2:
            break
        time.sleep(0.02)
    assert len(sent) == 2
    msg = sent[0][1]
    assert msg["title"].startswith("Crate 1, Goodwill on Lamar") and "$" in msg["body"]
    assert msg["url"] == f"/jobs/{job}/results"
    assert app.state.store.db.execute("select count(*) from push").fetchone()[0] == 1
    app.state.worker.on_done(app.state.store.get(job))   # once per crate
    time.sleep(0.1)
    assert len(sent) == 2


def test_alert_wording():
    recs = json.loads((FIX / "web_ranked.json").read_text())
    msg = alert_for(recs, "gold", "Crate 2, Goodwill")
    assert msg["title"].startswith("Crate 2, Goodwill: ")
    assert alert_for(recs, "mythic", "x") is None or "WANT LIST" in alert_for(recs, "mythic", "x")["body"]
    assert alert_for([{"tier": "gold", "check": True, "value": 30}], "gold", "x") is None


def test_service_worker_and_manifest_are_served(tmp_path):
    _app, c, _ = make(tmp_path)
    r = c.get("/sw.js")
    assert r.status_code == 200 and r.headers["Service-Worker-Allowed"] == "/"
    assert c.get("/manifest.webmanifest").json()["display"] == "standalone"


def test_app_module_keeps_old_upload_page(tmp_path):
    _app, c, _ = make(tmp_path)
    assert "Choose videos" in c.get("/upload").text
    assert app_mod.create_app is create_app


def test_short_clips_sent_before_the_rule_are_hidden_too(tmp_path, filmed):
    app, c, _ = make(tmp_path)
    filmed[1] = (1_765_500_000.0, 60.0)
    filmed[2] = (1_765_500_100.0, 60.0)
    upload(c, video(1))
    old = upload(c, video(2), "IMG_5956.MOV")
    while app.state.worker.run_one():
        pass
    app.state.store.update(old, seconds=1.4)       # an accidental tap, already run
    page = c.get("/visits").text
    assert "1 crate " in page or "1 crate ·" in page
    vid = app.state.store.db.execute("select id from visits").fetchone()[0]
    assert "1 short clip hidden" in c.get(f"/visits/{vid}").text
    assert c.get("/finds").text.count("Love Is...") == 1


def test_old_repeat_uploads_are_one_crate(tmp_path, filmed):
    app, c, _ = make(tmp_path)
    filmed[1] = (1_765_500_000.0, 60.0)
    a = upload(c, video(1))
    b = upload(c, video(1), "IMG_1 copy.MOV")
    app.state.store.update(b, same_as="")        # sent before repeats were caught
    while app.state.worker.run_one():
        pass
    vid = app.state.store.db.execute("select id from visits").fetchone()[0]
    crates = c.get(f"/visits/{vid}/crates").text
    assert f"/jobs/{a}" in crates and f"/jobs/{b}" not in crates


def test_a_busy_map_server_is_asked_again_not_remembered_as_empty(monkeypatch):
    calls = []

    def busy(url, body, timeout):
        calls.append(1)
        raise OSError("502")
    monkeypatch.setattr("crategoblin.web.places.time.sleep", lambda s: None)
    p = Places({"provider": "osm"}, fetch=busy)
    assert p.near(30.27, -97.75) == [] and p.near(30.27, -97.75) == []
    assert len(calls) == 4                     # two tries each time, nothing cached


def test_good_listens_sort_by_score_and_can_be_one_visits(tmp_path, filmed):
    app, c, _ = make(tmp_path)
    filmed[1] = (1_765_500_000.0, 60.0)
    job = upload(c, video(1))
    app.state.worker.run_one()
    f = app.state.store.run_dir(job) / "ranked.json"
    recs = json.loads(f.read_text())
    for i, r in enumerate(recs):
        r["rating"], r["good_listen"] = 3.0 + i / 2, 3.0 + i / 2
    f.write_text(json.dumps(recs))
    page = c.get("/finds?f=listen").text
    sure = [r["title"] for r in sorted(recs, key=lambda r: -r["good_listen"]) if not r["check"]]
    at = [page.index(t) for t in sure]
    assert at == sorted(at) and "★ " in page
    vid = app.state.store.db.execute("select id from visits").fetchone()[0]
    assert sure[0] in c.get(f"/finds?f=listen&visit={vid}").text
    assert c.get("/finds?f=listen&visit=0123456789ab").text.count("★ ") == 0


def test_deleting_a_visit_hides_it_everywhere_and_can_be_undone(tmp_path, filmed):
    app, c, _ = make(tmp_path)
    c.post("/visits", data={"name": "Goodwill on Lamar"})
    vid = app.state.store.db.execute("select id from visits").fetchone()[0]
    filmed[1], filmed[2] = (1_000_100.0, 80.0), (1_000_200.0, 90.0)
    a, b = upload(c, video(1), "IMG_1.MOV", vid), upload(c, video(2), "IMG_2.MOV", vid)
    while app.state.worker.run_one():
        pass
    assert "Love Is" in c.get("/finds").text
    assert "Delete visit" in c.get(f"/visits/{vid}").text
    ask = c.get(f"/visits/{vid}/delete").text                 # a confirm step, not a dialog
    assert "2 crates" in ask and f'action="/visits/{vid}/delete"' in ask
    assert c.get(f"/visits/{vid}").status_code == 200          # nothing happens on GET
    r = c.post(f"/visits/{vid}/delete", follow_redirects=False)
    assert r.status_code == 303 and "Undo" in c.get(r.headers["location"]).text
    assert "Goodwill on Lamar" not in c.get("/visits").text
    assert "Love Is" not in c.get("/finds").text and "Love Is" not in c.get("/finds?f=listen").text
    assert "IMG_1" not in c.get("/upload").text                # Recent
    assert c.get(f"/visits/{vid}").status_code == 404
    assert c.get(f"/jobs/{a}/results").status_code == 404
    assert "Start visit" in c.get("/").text                    # no longer the open visit
    store = app.state.store
    assert store.video(store.get(a)).exists()                  # nothing removed on disk
    assert store.same_video(store.get(a).owner, sha256=store.get(a).sha256) is None  # can be sent again
    c.post(f"/visits/{vid}/restore")                           # undo
    assert "Goodwill on Lamar" in c.get("/visits").text and "Love Is" in c.get("/finds").text
    # one crate on its own, from its results page
    assert "Delete this crate" in c.get(f"/jobs/{b}/results").text
    c.post(f"/jobs/{b}/delete")
    assert c.get(f"/jobs/{b}/results").status_code == 404
    assert f"/jobs/{a}" in c.get(f"/visits/{vid}/crates").text
    assert f"/jobs/{b}" not in c.get(f"/visits/{vid}/crates").text
    c.post(f"/jobs/{b}/restore")
    assert f"/jobs/{b}" in c.get(f"/visits/{vid}/crates").text


def test_only_the_owner_can_delete(tmp_path, filmed):
    app, c, _ = make(tmp_path)
    c.post("/visits", data={"name": "Mine"})
    vid = app.state.store.db.execute("select id from visits").fetchone()[0]
    app.state.store.db.execute("update visits set owner = 'someone-else'")
    app.state.store.db.commit()
    assert c.post(f"/visits/{vid}/delete").status_code == 404
    assert c.post(f"/visits/{vid}/restore").status_code == 404


def test_upload_pages_show_progress_within_a_chunk(tmp_path):
    """Both upload pages send chunks through cgPatch (XHR with progress and a sign-in
    check), not a bare fetch that only moves the bar when a whole chunk is done."""
    _app, c, _ = make(tmp_path)
    c.post("/visits", data={"name": "Here"})
    for page in (c.get("/").text, c.get("/upload").text):
        assert "window.cgPatch = function" in page and "upload.onprogress" in page
        assert 'method: "PATCH"' not in page


def test_a_stopped_upload_shows_paused_and_picks_up_where_it_stopped(tmp_path, filmed):
    import os
    app, c, _ = make(tmp_path)
    c.post("/visits", data={"name": "Here"})
    vid = app.state.store.db.execute("select id from visits").fetchone()[0]
    data = video(4) + bytes(1000)
    meta = "filename " + base64.b64encode(b"IMG_9.MOV").decode() + ",visit " + base64.b64encode(vid.encode()).decode()
    head = {**T, "Upload-Length": str(len(data)), "Upload-Metadata": meta}
    loc = c.post("/files", headers=head).headers["Location"]
    c.patch(loc, content=data[:300], headers={**T, "Content-Type": "application/offset+octet-stream",
                                               "Upload-Offset": "0"})
    assert "Uploading 29%" in c.get(f"/visits/{vid}/crates").text
    store = app.state.store
    v = store.video(store.get(loc.split("/")[-1]))
    os.utime(v, (time.time() - 120, time.time() - 120))     # nothing new for two minutes
    rows = c.get(f"/visits/{vid}/crates").text
    assert "Paused at 29% · tap to resume" in rows and 'class="crate paused"' in rows
    again = c.post("/files", headers=head)                   # the same clip picked again
    assert again.status_code == 201 and again.headers["Location"] == loc
    assert c.patch(loc, content=data, headers={**T, "Content-Type": "application/offset+octet-stream",
                                               "Upload-Offset": "0"}).status_code == 409
    assert c.head(loc).headers["Upload-Offset"] == "300"
    assert c.patch(loc, content=data[300:], headers={**T, "Content-Type": "application/offset+octet-stream",
                                                     "Upload-Offset": "300"}).status_code == 204
    assert store.get(loc.split("/")[-1]).status == "queued"


def test_a_visit_opens_on_all_its_records_dearest_first(tmp_path, filmed):
    app, c, _ = make(tmp_path)
    c.post("/visits", data={"name": "Goodwill on Lamar"})
    vid = app.state.store.db.execute("select id from visits").fetchone()[0]
    filmed[1], filmed[2] = (1_000_100.0, 80.0), (1_000_200.0, 90.0)
    a = upload(c, video(1), "IMG_1.MOV", vid)
    upload(c, video(2), "IMG_2.MOV", vid)
    # while a crate is on its way the crates come first, so its progress shows
    assert 'aria-current="true">Crates' in c.get(f"/visits/{vid}").text
    while app.state.worker.run_one():
        pass
    page = c.get(f"/visits/{vid}").text
    assert 'aria-current="true">Records' in page and "Crate 1 ·" in page
    assert page.index("Love Is") < page.index("Check these") < page.index("Four Centuries")
    assert page.count("Love Is...") == 1                   # the same album in two crates: once
    assert f"/jobs/{a}/results?open=" in page
    assert 'id="crates"' not in page
    crates = c.get(f"/visits/{vid}?view=crates").text
    assert 'id="crates"' in crates and "Records</a>" in crates
    assert c.get(f"/visits/{vid}?sort=listen").status_code == 200
    c.post(f"/jobs/{a}/delete")                            # a deleted crate drops out
    assert "Crate 1 ·" in c.get(f"/visits/{vid}").text      # (the other is now crate 1)


def test_most_wanted_sort_and_chip(tmp_path, filmed):
    app, c, _ = make(tmp_path)
    filmed[1] = (1_765_500_000.0, 60.0)
    job = upload(c, video(1))
    app.state.worker.run_one()
    f = app.state.store.run_dir(job) / "ranked.json"
    recs = json.loads(f.read_text())
    sure = [r for r in recs if not r["check"]]
    for i, r in enumerate(sure):
        r["want"], r["have"] = 100 * (i + 1), 120        # the last is the most wanted
    f.write_text(json.dumps(recs))
    top = sure[-1]["title"]
    page = c.get(f"/jobs/{job}/results?sort=wanted").text
    assert "<b>Most wanted</b>" in page and f"{100 * len(sure)} want · 120 have" in page
    assert page.index('class="title">' + top) < page.index('class="title">' + sure[0]["title"])
    vid = app.state.store.db.execute("select id from visits").fetchone()[0]
    rec = c.get(f"/visits/{vid}?view=records&sort=wanted").text
    assert rec.index(top) < rec.index(sure[0]["title"]) and "want · 120 have" in rec
    chip = c.get("/finds?f=wanted").text
    assert "Most wanted" in chip and top in chip and "WANTED" in chip


def test_keepers_sort_and_chip(tmp_path, filmed):
    app, c, _ = make(tmp_path)
    filmed[1] = (1_765_500_000.0, 60.0)
    job = upload(c, video(1))
    app.state.worker.run_one()
    run = app.state.store.run_dir(job)
    recs = json.loads((run / "ranked.json").read_text())
    sure = [r for r in recs if not r["check"]]
    (run / "keepers.json").write_text(json.dumps({
        f"{r['kind']}-{r['id']}": {"keeper": float(i + 3), "why": f"why {i}", "rating": 0,
                                    "votes": 0, "good_listen": None}
        for i, r in enumerate(sure)}))
    top = sure[-1]["title"]
    page = c.get(f"/jobs/{job}/results?sort=keeper").text
    assert "<b>Keepers</b>" in page and f"why {len(sure) - 1}" in page
    assert page.index('class="title">' + top) < page.index('class="title">' + sure[0]["title"])
    vid = app.state.store.db.execute("select id from visits").fetchone()[0]
    rec = c.get(f"/visits/{vid}?view=records&sort=keeper").text
    assert rec.index(top) < rec.index(sure[0]["title"])
    chip = c.get("/finds?f=keeper").text
    assert "Keepers" in chip and top in chip


def test_sure_records_show_catalog_art_and_unsure_keep_the_still(tmp_path, filmed):
    from crategoblin.price import art

    app, c, _ = make(tmp_path)
    filmed[1] = (1_765_500_000.0, 60.0)
    job = upload(c, video(1))
    app.state.worker.run_one()
    run = app.state.store.run_dir(job)
    recs = json.loads((run / "ranked.json").read_text())
    sure = next(r for r in recs if not r["check"])
    unsure = next(r for r in recs if r["check"])
    (run / "art.json").write_text(json.dumps({f"{sure['kind']}-{sure['id']}": "123",
                                              f"{unsure['kind']}-{unsure['id']}": "456"}))
    page = c.get(f"/jobs/{job}/results").text
    assert 'src="/art/123?t=1"' in page and 'data-src="/art/123"' in page
    assert "/art/456" not in page
    d = tmp_path / "data" / "art"
    d.mkdir(parents=True, exist_ok=True)
    art.save(art_jpeg(), d / "123.jpg", 600, 144)
    assert c.get("/art/123?t=1").headers["content-type"] == "image/jpeg"
    assert c.get("/art/456").status_code == 404 and c.get("/art/..%2Fx").status_code == 404


def art_jpeg():
    import io

    from PIL import Image

    b = io.BytesIO()
    Image.new("RGB", (60, 40)).save(b, "JPEG")
    return b.getvalue()


def test_details_show_neighbours_and_a_find_it_strip(tmp_path, filmed):
    app, c, _ = make(tmp_path)
    filmed[1] = (1_765_500_000.0, 60.0)
    job = upload(c, video(1))
    app.state.worker.run_one()
    recs = sorted(json.loads((app.state.store.run_dir(job) / "ranked.json").read_text()),
                  key=lambda r: r["t"])
    page = c.get(f"/jobs/{job}/results").text
    assert "Next to it:" in page and f'href="#{recs[1]["kind"]}-{recs[1]["id"]}"' in page
    assert f'data-src="/jobs/{job}/frame/' in page
    assert c.get(f"/jobs/{job}/frame/-5").status_code in (404, 422)


def test_a_read_only_row_renders_with_a_discogs_search(tmp_path, filmed):
    app, c, _ = make(tmp_path)
    filmed[1] = (1_765_500_000.0, 60.0)
    job = upload(c, video(1))
    app.state.worker.run_one()
    path = app.state.store.run_dir(job) / "ranked.json"
    recs = json.loads(path.read_text())
    recs.append({**recs[0], "kind": "read", "id": "t169", "artist": "Harry Chapin",
                 "title": "Cotton Patch Gospel", "value": None, "check": True, "t": 16.9,
                 "why": ["not found on Discogs"], "conf": 0.0})
    path.write_text(json.dumps(recs))
    page = c.get(f"/jobs/{job}/results?open=read-t169").text
    assert "Cotton Patch Gospel" in page and "discogs.com/search/?q=Harry%20Chapin" in page
    for sort in ("wanted", "keeper", "listen"):
        assert c.get(f"/jobs/{job}/results?sort={sort}").status_code == 200
    assert c.get("/finds").status_code == 200 and c.get("/visits").status_code == 200


def test_every_page_carries_the_in_app_navigation_that_keeps_uploads_going(tmp_path, filmed):
    app, c, _ = make(tmp_path)
    filmed[1] = (1_765_500_000.0, 60.0)
    c.post("/visits", data={"name": "Shop"})
    job = upload(c, video(1))
    app.state.worker.run_one()
    visit = app.state.store.db.execute("select id from visits").fetchone()[0]
    for url in ("/", "/finds", "/visits", f"/visits/{visit}", f"/visits/{visit}?view=records",
                f"/jobs/{job}/results", f"/jobs/{job}/results?sort=wanted"):
        page = c.get(url).text
        assert "<main>" in page and "window.cgNav" in page, url
    home = c.get("/").text
    assert '<script data-cg-once>' in home and 'id="queue"' in home and 'id="file"' in home
    assert "keep going while you look around the app" in home


def test_the_visit_sort_links_change_the_order_when_followed(tmp_path, filmed):
    """Follow each sort link as the page writes it (escaping included): the sort named is
    the one shown, and the records come in its order."""
    import html
    import re
    app, c, _ = make(tmp_path)
    filmed[1] = (1_765_500_000.0, 60.0)
    job = upload(c, video(1))
    app.state.worker.run_one()
    run = app.state.store.run_dir(job)
    recs = json.loads((run / "ranked.json").read_text())
    sure = [r for r in recs if not r["check"]]
    assert len(sure) >= 2
    for i, r in enumerate(sure):   # the cheapest is the most wanted and the best keeper
        r["value"], r["want"], r["have"] = 10.0 * (len(sure) - i), 100 * (i + 1), 120
    (run / "ranked.json").write_text(json.dumps(recs))
    (run / "keepers.json").write_text(json.dumps({
        f"{r['kind']}-{r['id']}": {"keeper": float(i + 3), "why": "", "rating": 0,
                                    "votes": 0, "good_listen": None}
        for i, r in enumerate(sure)}))
    vid = app.state.store.db.execute("select id from visits").fetchone()[0]
    base = f"/visits/{vid}"
    page = c.get(f"{base}?view=records").text
    links = {html.unescape(n): html.unescape(h) for h, n in
                 re.findall(r'<a href="(\?view=records[^"]*)">([^<]+)</a>', page)}
    first, last = sure[0]["title"], sure[-1]["title"]
    assert page.index(first) < page.index(last)              # Price: dearest first
    assert {"Most wanted", "Keepers", "Good listen"} <= set(links)
    assert all("amp;" not in h for h in links.values()), links  # one escaping, not two
    for name in ("Most wanted", "Keepers"):
        href = links[name]
        assert "amp;" not in href, href
        got = c.get(base + href).text
        assert f"<b>{name}</b>" in got
        assert got.index(last) < got.index(first), name     # the order changed
