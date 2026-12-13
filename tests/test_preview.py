"""Listen: iTunes previews, matched strictly, cached and paced; recorded answers only."""
import json
from pathlib import Path

import pytest

from crategoblin.web.preview import Preview, same_title, spotify_url

FIX = json.loads((Path(__file__).parent / "fixtures" / "itunes_lionel.json").read_text())


def apple(calls, refuse=False):
    def fetch(params):
        calls.append(params)
        if refuse:
            raise RuntimeError("itunes 403")
        if params.get("attribute") == "artistTerm":
            return FIX["artist"]
        if "Lionel" in params["term"] and "Slow" in params["term"]:
            return FIX["album"]
        return {"results": []}
    return fetch


def test_the_album_hit_is_the_best_known_track_and_cached(tmp_path):
    calls = []
    p = Preview({"gap_s": 0}, tmp_path, fetch=apple(calls))
    got = p.find("Lionel Richie", "Can't Slow Down")
    assert got["track"] == "Stuck On You"   # highest in the artist's own song list
    assert got["preview_url"].startswith("https://") and "apple.com" in got["apple_url"]
    n = len(calls)
    assert p.find("Lionel Richie", "Can't Slow Down") == got and len(calls) == n  # cached
    assert all(set(c) <= {"term", "entity", "limit", "country", "attribute"} for c in calls)


def test_misses_are_safe(tmp_path):
    p = Preview({"gap_s": 0}, tmp_path, fetch=apple([]))
    assert p.find("Lionel Richie (2)", "Can't Slow Down") is not None    # Discogs suffix
    assert p.find("Lionel Richie", "Dancing on the Ceiling") is None     # other album
    assert p.find("Kenny Rogers", "Can't Slow Down") is None             # other artist
    assert p.find("Various", "Can't Slow Down") is None
    assert not same_title("Gold", "Gold: Greatest Hits", 90)
    assert not same_title("Class Of '65", "Class Of '68", 90)
    assert same_title("Can't Slow Down", "Can't Slow Down (Deluxe Edition)", 90)


def test_a_45_matches_its_song(tmp_path):
    p = Preview({"gap_s": 0}, tmp_path, fetch=lambda params: FIX["album"])
    assert p.find("Lionel Richie", "Penny Lover", kind="45")["track"] == "Penny Lover"
    assert p.find("Lionel Richie", "Penny Lover / Tell Me", kind="45")["track"] == "Penny Lover"


def test_apple_refusing_pauses_lookups_without_caching(tmp_path):
    calls = []
    p = Preview({"gap_s": 0}, tmp_path, fetch=apple(calls, refuse=True))
    assert p.find("Lionel Richie", "Can't Slow Down") is None
    assert p.find("Lionel Richie", "Can't Slow Down") is None
    assert len(calls) == 1 and not list(tmp_path.rglob("*.json"))   # paused, nothing kept


def test_spotify_is_a_search_link():
    assert spotify_url("Floyd Cramer (2)", "Last Date") == \
        "https://open.spotify.com/search/Floyd%20Cramer%20Last%20Date"


def test_the_details_offer_listen_and_the_route_is_owner_only(tmp_path):
    pytest.importorskip("jwt")
    from fastapi.testclient import TestClient

    from test_accounts import ALICE, BOB, app_for
    from test_web import upload

    app = app_for(tmp_path)
    c = TestClient(app, base_url="http://127.0.0.1:8790")
    job = upload(c, name="IMG_9.MOV", headers=ALICE)
    while app.state.worker.run_one():
        pass
    page = c.get(f"/jobs/{job}/results", headers=ALICE).text
    assert 'class="listen"' in page and "open.spotify.com/search/" in page
    t = json.loads((app.state.store.run_dir(job) / "ranked.json").read_text())[0]["t"]
    r = c.get(f"/jobs/{job}/preview?t={float(t):.1f}", headers=ALICE)
    assert r.status_code == 200 and r.json() == {"found": False, "fav": False}  # never Apple
    assert c.get(f"/jobs/{job}/preview?t={float(t):.1f}", headers=BOB).status_code == 404


def test_a_45_apple_misses_by_song_is_found_among_the_artists_songs_either_side(tmp_path):
    calls = []
    p = Preview({"gap_s": 0}, tmp_path, fetch=apple(calls))
    # the song search answers nothing; the artist's own songs have the second side
    got = p.find("Lionel Richie", "Not A Song He Sang / Stuck On You", "45")
    assert got and got["track"] == "Stuck On You"
    assert calls[-1].get("attribute") == "artistTerm"
    assert p.find("Kenny Rogers", "Stuck On You", "45") is None        # the gates still hold
    off = Preview({"gap_s": 0, "single_fallback": False}, tmp_path / "off", fetch=apple([]))
    assert off.find("Lionel Richie", "Not A Song He Sang / Stuck On You", "45") is None


def test_a_re_recording_is_not_offered_and_a_live_take_comes_last():
    from crategoblin.web.preview import original
    songs = [{"trackName": "Funny Face (Re-Recorded)", "collectionName": "Hits"},
             {"trackName": "Funny Face (Live)", "collectionName": "Live"},
             {"trackName": "Funny Face", "collectionName": "All-Time Greatest Hits"},
             {"trackName": "Funny Face", "collectionName": "Hits (Rerecorded Versions)"}]
    assert [s["collectionName"] for s in original(songs)] == ["All-Time Greatest Hits", "Live"]
