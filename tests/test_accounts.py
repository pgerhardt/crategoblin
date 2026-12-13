"""Accounts: one per Access identity, data kept apart, the LAN user, Discogs linking and
usage, offline (Access keys made here, Discogs answers from a fixture)."""
import json
import shutil
from pathlib import Path

import pytest

pytest.importorskip("jwt")
from fastapi.testclient import TestClient

from crategoblin.web.access import HEADER, Access
from crategoblin.web.accounts import Accounts
from crategoblin.web.app import create_app
from crategoblin.web.discogs_link import Link
from crategoblin.web.store import Store
from test_access import AUD, TEAM, certs, token
from test_web import upload

FIX = Path(__file__).parent / "fixtures"
OAUTH = json.loads((FIX / "discogs_oauth.json").read_text())
ALICE, BOB = {HEADER: token("alice@example.com")}, {HEADER: token("bob@example.com")}


def runner(job, video_path, run_dir, progress):
    run_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(FIX / "web_ranked.json", run_dir / "ranked.json")
    shutil.copy(FIX / "web_crop.jpg", run_dir / "crop_0001_0001.0s.jpg")
    (run_dir / "usage.json").write_text(json.dumps({"discogs_requests": 7}))


class FakeDiscogs:
    def __init__(self):
        self.calls = []

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers))
        if url.endswith("/oauth/request_token"):
            return 200, OAUTH["request_token"]
        if url.endswith("/oauth/access_token"):
            return 200, OAUTH["access_token"]
        if url.endswith("/oauth/identity"):
            return 200, json.dumps(OAUTH["identity"])
        return 404, ""


def app_for(tmp_path, env=None, transport=None, foryou_src=None, **web):
    cfg = {"web": {"data_dir": "web", "chunk_mb": 10, "max_upload_mb": 5, "poll_seconds": 2,
                   "thumb_px": 40, "min_clip_seconds": 0, "max_active_jobs": 9,
                   "lan_listen": ["192.168.4.18"], "lan_port": 8797,
                   "lan_allow": ["192.168.0.0/16", "100.64.0.0/10"], **web},
           "video": {"analysis_fps": 10, "analysis_width": 320, "still_threshold": 12.0,
                     "merge_threshold": 14.0, "min_segment_seconds": 0.3,
                     "best_frame_trim": 0.2}}
    link = Link(env or {}, transport or FakeDiscogs())
    return create_app(cfg, tmp_path, runner, start_worker=False,
                      access=Access(TEAM, AUD, fetch=certs), discogs_link=link,
                      live_runner=lambda job, batch: [], foryou_src=foryou_src)


def test_existing_owners_become_users_and_the_lan_user_is_the_one_person(tmp_path):
    store = Store(tmp_path)
    store.seen("pmg@example.com")
    store.create("IMG_1.MOV", 10, "pmg@example.com")
    acc = Accounts(store)
    assert acc.get("pmg@example.com") and acc.lan_user() == "pmg@example.com"
    assert acc.migrate() == 0                                 # runs again: nothing new
    acc.signed_in("bob@example.com")
    assert acc.lan_user() == "pmg@example.com"                # stays after a second person
    two = Store(tmp_path / "two")
    two.seen("a@example.com")
    two.seen("b@example.com")
    assert Accounts(two).lan_user() == ""                     # nobody to choose: no LAN user


def test_one_person_never_reaches_anothers_pages_files_or_routes(tmp_path):
    app = app_for(tmp_path)
    c = TestClient(app, base_url="http://127.0.0.1:8790")
    job = upload(c, name="IMG_7.MOV", headers=ALICE)
    while app.state.worker.run_one():
        pass
    vid = app.state.store.db.execute("select visit from crates where job = ?",
                                     (job,)).fetchone()[0]
    crop = "crop_0001_0001.0s.jpg"
    gets = [f"/jobs/{job}", f"/jobs/{job}/progress", f"/jobs/{job}/results",
            f"/jobs/{job}/review", f"/jobs/{job}/thumb/{crop}", f"/jobs/{job}/still/{crop}",
            f"/jobs/{job}/frame/1000", f"/jobs/{job}/labelimg/{crop}", f"/jobs/{job}/first.jpg",
            f"/jobs/{job}/delete", f"/visits/{vid}", f"/visits/{vid}/crates",
            f"/visits/{vid}/review", f"/visits/{vid}/delete", f"/stores/{vid}"]
    assert c.get(f"/jobs/{job}/results", headers=ALICE).status_code == 200
    assert c.get(f"/visits/{vid}", headers=ALICE).status_code == 200
    for url in gets:
        assert c.get(url, headers=BOB).status_code == 404, url
    posts = [(f"/jobs/{job}/rerun", {"what": "prices"}), (f"/jobs/{job}/rate", {"verdict": "1"}),
             (f"/jobs/{job}/label", {"label": "x"}), (f"/jobs/{job}/delete", {}),
             (f"/jobs/{job}/restore", {}), (f"/visits/{vid}/name", {"name": "x"}),
             (f"/visits/{vid}/end", {}), (f"/visits/{vid}/store", {"to": "-"}),
             (f"/visits/{vid}/delete", {}), (f"/visits/{vid}/restore", {})]
    for url, data in posts:
        assert c.post(url, data=data, headers=BOB).status_code == 404, url
    assert c.head(f"/files/{job}", headers=BOB).status_code == 404
    assert c.patch(f"/files/{job}", content=b"x", headers={
        **BOB, "Tus-Resumable": "1.0.0", "Content-Type": "application/offset+octet-stream",
        "Upload-Offset": "0"}).status_code == 404
    for page in ("/visits", "/finds", "/upload", "/"):
        assert "IMG_7" not in c.get(page, headers=BOB).text and \
            "Love Is" not in c.get(page, headers=BOB).text, page
    assert c.get("/lookup", params={"name": "IMG_7.MOV", "size": 16}, headers=BOB).json() == {}
    assert app.state.store.get(job).owner == "alice@example.com"     # nothing changed hands
    assert app.state.store.get(job).deleted_at is None
    bob_settings = c.get("/settings", headers=BOB).text
    assert "bob@example.com" in bob_settings and "alice@" not in bob_settings
    assert "0 crates" in bob_settings
    mine = c.get("/settings", headers=ALICE).text
    assert "1 crate ·" in mine and "7 Discogs lookups" in mine and "Sign out" in mine
    assert {r[0] for r in app.state.store.db.execute("select identity from users")} == {
        "alice@example.com", "bob@example.com"}


def test_the_lan_listener_stays_the_first_person_after_another_signs_in(tmp_path):
    app = app_for(tmp_path)
    online = TestClient(app, base_url="http://127.0.0.1:8790")
    job = upload(online, name="IMG_1.MOV", headers=ALICE)
    home = TestClient(app, base_url="http://192.168.4.18:8797", client=("192.168.4.50", 5000))
    online.get("/", headers=BOB)                       # a second person signs in online
    assert home.get(f"/jobs/{job}").status_code == 200  # the LAN is still Alice's
    page = home.get("/settings").text
    assert "home network" in page and "Sign out" not in page


def test_discogs_linking_is_off_without_the_app_keys(tmp_path):
    app = app_for(tmp_path)
    c = TestClient(app, base_url="http://127.0.0.1:8790")
    page = c.get("/settings", headers=ALICE).text
    assert "Link my Discogs" not in page and "not set up yet" in page
    r = c.post("/settings/discogs/link", headers=ALICE, follow_redirects=False)
    assert r.headers["location"] == "/settings?discogs=failed"


def test_discogs_link_flow_stores_tokens_per_person_and_never_shows_them(tmp_path):
    fake = FakeDiscogs()
    env = {"DISCOGS_CONSUMER_KEY": "ck123", "DISCOGS_CONSUMER_SECRET": "cs456"}
    app = app_for(tmp_path, env, fake)
    c = TestClient(app, base_url="https://app.example.com")
    assert "Link my Discogs" in c.get("/settings", headers=ALICE).text
    r = c.post("/settings/discogs/link", headers=ALICE, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "https://www.discogs.com/oauth/authorize?oauth_token=reqTOKENabc123"
    auth = fake.calls[0][2]["Authorization"]
    assert 'oauth_signature="cs456%26"' in auth and "PLAINTEXT" in auth
    assert "https%3A%2F%2Fapp.example.com%2Fsettings%2Fdiscogs%2Fdone" in auth
    done = "/settings/discogs/done?oauth_token=reqTOKENabc123&oauth_verifier=v999"
    # Bob cannot finish Alice's link, and a wrong token is refused
    assert c.get(done, headers=BOB, follow_redirects=False).headers["location"].endswith("failed")
    bad = "/settings/discogs/done?oauth_token=other&oauth_verifier=v999"
    assert c.get(bad, headers=ALICE, follow_redirects=False).headers["location"].endswith("failed")
    r = c.get(done, headers=ALICE, follow_redirects=False)
    assert r.headers["location"] == "/settings?discogs=linked"
    assert 'oauth_signature="cs456%26reqSECRETxyz789"' in fake.calls[1][2]["Authorization"]
    assert 'oauth_verifier="v999"' in fake.calls[1][2]["Authorization"]
    assert fake.calls[2][1].endswith("/oauth/identity") and fake.calls[2][0] == "GET"
    user = app.state.accounts.get("alice@example.com")
    assert user["discogs_user"] == "goblin_tester" and user["discogs_token"] == "accTOKENdef456"
    page = c.get("/settings", headers=ALICE).text
    assert "Linked as goblin_tester" in page
    assert "accTOKEN" not in page and "accSECRET" not in page and "reqSECRET" not in page
    assert app.state.accounts.get("bob@example.com")["discogs_user"] == ""
    c.post("/settings/discogs/unlink", headers=ALICE)
    assert app.state.accounts.get("alice@example.com")["discogs_token"] == ""


def test_a_failed_discogs_step_names_the_step_not_the_secrets(tmp_path, capsys):
    env = {"DISCOGS_CONSUMER_KEY": "ck123", "DISCOGS_CONSUMER_SECRET": "cs456"}
    app = app_for(tmp_path, env, lambda m, u, h, b: (401, "oauth_problem=nope"))
    c = TestClient(app, base_url="https://app.example.com")
    r = c.post("/settings/discogs/link", headers=ALICE, follow_redirects=False)
    assert r.headers["location"] == "/settings?discogs=failed"
    out = capsys.readouterr().out
    assert "request token failed (HTTP 401)" in out and "cs456" not in out


def test_one_persons_live_crates_and_visits_are_not_anothers(tmp_path):
    app = app_for(tmp_path)
    c = TestClient(app, base_url="http://127.0.0.1:8790")
    jpeg = (FIX / "web_crop.jpg").read_bytes()
    vid = c.post("/api/live/visits", json={"name": "Shop"}, headers=ALICE).json()["id"]
    job = c.post("/api/live/crates", json={"visit": vid, "kind": "lp"}, headers=ALICE).json()["id"]
    assert c.post(f"/api/live/crates/{job}/stills?seq=0&t=1.0", content=jpeg,
                  headers=ALICE).json()["new"] is True
    for method, url in [("GET", f"/api/live/crates/{job}"),
                        ("POST", f"/api/live/crates/{job}/stills?seq=1&t=2.0"),
                        ("POST", f"/api/live/crates/{job}/end?stills=1"),
                        ("GET", f"/api/live/crates/{job}/video"),
                        ("PUT", f"/api/live/crates/{job}/video?offset=0&size=16&name=a.mov"),
                        ("POST", f"/api/live/visits/{vid}/end"),
                        ("GET", f"/jobs/{job}/still/crop_0000_0001.0s.jpg"),
                        ("GET", f"/jobs/{job}/results")]:
        assert c.request(method, url, content=jpeg, headers=BOB).status_code == 404, url
    # Bob's crate sent "into" Alice's visit lands in his own visit instead
    bobs = c.post("/api/live/crates", json={"visit": vid}, headers=BOB).json()
    assert bobs["visit"] != vid
    assert (c.get("/api/live/hello", headers=BOB).json()["visit"] or {}).get("id") != vid
    assert app.state.store.get(job).owner == "alice@example.com"
    assert app.state.live.counts(job) == (1, 1)


def test_live_stills_have_a_size_and_count_cap(tmp_path):
    app = app_for(tmp_path, max_upload_mb=5)
    c = TestClient(app, base_url="http://127.0.0.1:8790")
    job = c.post("/api/live/crates", json={}, headers=ALICE).json()["id"]
    big = b"\xff\xd8\xff" + b"0" * (6 * 1024 * 1024)
    assert c.post(f"/api/live/crates/{job}/stills?seq=0&t=1", content=big,
                  headers=ALICE).status_code == 413
    assert c.post(f"/api/live/crates/{job}/stills?seq=0&t=1", content=b"GIF89a",
                  headers=ALICE).status_code == 415
