"""Prices per person: own caches, OAuth box fetch, client-posted answers (offline)."""
import json

import pytest

from crategoblin.price import peruser
from crategoblin.price.discogs import DiscogsError

CFG = {"cache_days": 30, "cache_days_for": {"/marketplace/stats/{id}": 2},
       "requests_per_minute": 6000, "retries": 0, "backoff_seconds": 0}


class FakeLink:
    on = True

    def header(self, token="", token_secret="", **extra):
        return {"Authorization": f'OAuth oauth_token="{token}"', "Content-Type": "x"}


def test_the_owner_keeps_the_box_cache_and_others_get_their_own(tmp_path):
    base = tmp_path / "discogs_api"
    assert peruser.cache_dir_for(base, "owner@x", "owner@x") == base
    assert peruser.cache_dir_for(base, "", "owner@x") == base
    a = peruser.cache_dir_for(base, "alice@x", "owner@x")
    b = peruser.cache_dir_for(base, "bob@x", "owner@x")
    assert a != b and a.parent == base / "users"
    assert "alice" not in str(a)                     # no sign-in name in a path


def test_one_persons_answers_never_reach_another(tmp_path):
    base = tmp_path / "discogs_api"
    alice = peruser.cache_only(CFG, base, "alice@x", "owner@x")
    bob = peruser.cache_only(CFG, base, "bob@x", "owner@x")
    owner = peruser.cache_only(CFG, base, "owner@x", "owner@x")
    n, refused = peruser.ingest(alice, {"/marketplace/stats/1": {"num_for_sale": 3}})
    assert (n, refused) == (1, [])
    assert alice.get("/marketplace/stats/1")["num_for_sale"] == 3
    for c in (bob, owner):                            # cache only, no token: no request
        with pytest.raises(DiscogsError):
            c.get("/marketplace/stats/1")


def test_the_box_lists_what_a_client_should_fetch_and_takes_only_those_kinds(tmp_path):
    c = peruser.cache_only(CFG, tmp_path, "alice@x", "owner@x")
    peruser.ingest(c, {"/releases/5": {"id": 5}})
    assert peruser.wanted(c, ["/releases/5", "/releases/6", "/marketplace/stats/6",
                              "/users/someone/wants", "/releases/6"]) == [
        "/releases/6", "/marketplace/stats/6"]
    n, refused = peruser.ingest(c, {"/users/someone/wants": {}, "/releases/7": [1],
                                    "/oauth/identity": {"username": "x"},
                                    "/releases/8": {"id": 8, "_status": 500}})
    assert n == 1 and len(refused) == 3
    assert c.get("/releases/8") == {"id": 8}         # a posted "_status" is not trusted


def test_box_fetch_asks_as_the_person_into_their_cache(tmp_path):
    seen = []

    def fetch(url, headers):
        seen.append((url, headers))
        return 200, {}, json.dumps({"id": 9, "lowest_price": None}).encode()

    with pytest.raises(ValueError):
        peruser.box_client(CFG, tmp_path, "alice@x", "owner@x", "", "", FakeLink())
    c = peruser.box_client(CFG, tmp_path, "alice@x", "owner@x", "tok", "sec", FakeLink())
    c.fetch = fetch
    assert c.get("/releases/9")["id"] == 9
    _url, headers = seen[0]
    assert headers["Authorization"].startswith("OAuth ") and "Discogs token" not in str(headers)
    assert "Content-Type" not in headers
    assert (tmp_path / "users").exists()
