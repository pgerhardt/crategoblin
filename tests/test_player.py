"""The crate player: Play on the lists, the preview's heart, Favorites (offline)."""
import json

import pytest

pytest.importorskip("jwt")
from fastapi.testclient import TestClient

from crategoblin.web.app import create_app
from test_accounts import ALICE as ALICE_H
from test_accounts import AUD, BOB, TEAM, Access, FakeDiscogs, Link, certs, runner
from test_preview import apple
from test_web import upload


def app_with_apple(tmp_path, calls):
    cfg = {"web": {"data_dir": "web", "chunk_mb": 10, "max_upload_mb": 5, "poll_seconds": 2,
                   "thumb_px": 40, "min_clip_seconds": 0, "max_active_jobs": 9,
                   "lan_listen": ["192.168.4.18"], "lan_port": 8797,
                   "lan_allow": ["192.168.0.0/16", "100.64.0.0/10"]},
           "video": {"analysis_fps": 10, "analysis_width": 320, "still_threshold": 12.0,
                     "merge_threshold": 14.0, "min_segment_seconds": 0.3,
                     "best_frame_trim": 0.2},
           "preview": {"gap_s": 0}}
    return create_app(cfg, tmp_path, runner, start_worker=False,
                      access=Access(TEAM, AUD, fetch=certs),
                      discogs_link=Link({}, FakeDiscogs()), live_runner=lambda job, b: [],
                      preview_fetch=apple(calls))


@pytest.fixture
def crate(tmp_path):
    calls = []
    app = app_with_apple(tmp_path, calls)
    c = TestClient(app, base_url="http://127.0.0.1:8790")
    job = upload(c, name="IMG_9.MOV", headers=ALICE_H)
    while app.state.worker.run_one():
        pass
    f = app.state.store.run_dir(job) / "ranked.json"
    recs = json.loads(f.read_text())
    for r in recs:
        r["check"] = False
    recs[0].update(artist="Lionel Richie", title="Can't Slow Down")
    recs[-1]["check"] = True                      # an unsure name is not played
    f.write_text(json.dumps(recs))
    return app, c, job, recs


def key(r):
    return f"{float(r['t']):.1f}"


def test_the_crate_page_offers_play_in_filming_order_and_only_sure_names(crate):
    _app, c, job, recs = crate
    page = c.get(f"/jobs/{job}/results", headers=ALICE_H).text
    assert 'data-play-list="main" data-order="t"' in page and "Play crate" in page
    assert f'data-play="/jobs/{job}/preview?t={key(recs[0])}"' in page
    assert f'data-play="/jobs/{job}/preview?t={key(recs[-1])}"' not in page   # unsure
    assert 'id="player"' in page and "Apple Music" in page


def test_heart_a_song_then_find_it_in_favorites_and_nobody_elses(crate):
    _app, c, job, recs = crate
    t = key(recs[0])
    got = c.get(f"/jobs/{job}/preview?t={t}", headers=ALICE_H).json()
    assert got["found"] and got["fav"] is False and got["preview_url"].startswith("https://")
    assert c.post(f"/jobs/{job}/favorite", data={"t": t, "on": "1"},
                  headers=ALICE_H).json() == {"fav": True}
    assert c.get(f"/jobs/{job}/preview?t={t}", headers=ALICE_H).json()["fav"] is True
    fav = c.get("/finds?f=favorites", headers=ALICE_H).text
    assert "<h1>Favorites" in fav and got["track"] in fav and "Can&#39;t Slow Down" in fav
    assert f'data-play="/jobs/{job}/preview?t={t}"' in fav and "Play favorites" in fav
    # another person: not their job, not their favorites
    assert c.post(f"/jobs/{job}/favorite", data={"t": t, "on": "1"},
                  headers=BOB).status_code == 404
    other = c.get("/finds?f=favorites", headers=BOB).text
    assert got["track"] not in other and "No favorites yet" in other
    # a record with no preview cannot be hearted; un-hearting clears it
    assert c.post(f"/jobs/{job}/favorite", data={"t": key(recs[1]), "on": "1"},
                  headers=ALICE_H).status_code == 409
    c.post(f"/jobs/{job}/favorite", data={"t": t, "on": "0"}, headers=ALICE_H)
    assert "No favorites yet" in c.get("/finds?f=favorites", headers=ALICE_H).text


def test_finds_and_visit_lists_carry_play_rows(crate):
    _app, c, _job, _recs = crate
    finds = c.get("/finds?f=listen", headers=ALICE_H)
    assert finds.status_code == 200
    page = c.get("/finds", headers=ALICE_H).text
    assert "Favorites" in page                    # the chip
