"""Cloudflare Access check, offline: a key made here stands in for the team's certs."""
import json
import time

import pytest

jwt = pytest.importorskip("jwt")
pytest.importorskip("cryptography")
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jwt.algorithms import RSAAlgorithm

from crategoblin.web.access import HEADER, Access, AccessError
from crategoblin.web.app import create_app

TEAM, AUD = "example.cloudflareaccess.com", "aud-tag-123"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def certs(url):
    assert url == f"https://{TEAM}/cdn-cgi/access/certs"
    jwk = json.loads(RSAAlgorithm.to_jwk(KEY.public_key()))
    return {"keys": [{**jwk, "kid": "k1", "alg": "RS256"}]}


def token(email="a@example.com", key=KEY, aud=AUD, iss=f"https://{TEAM}", exp=300, kid="k1"):
    now = int(time.time())
    claims = {"email": email, "aud": [aud], "iss": iss, "iat": now, "exp": now + exp}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid})


def test_verify_accepts_only_the_teams_tokens_for_this_app():
    a = Access(TEAM, AUD, fetch=certs)
    assert a.verify(token()) == "a@example.com"
    for bad in (None, "", "junk", token(key=OTHER), token(aud="other-app"),
                token(iss="https://evil.example"), token(exp=-60), token(kid="k9"),
                token(email="")):
        with pytest.raises(AccessError):
            a.verify(bad)


def test_app_refuses_requests_without_access_and_keeps_jobs_apart(tmp_path):
    cfg = {"web": {"data_dir": "web", "chunk_mb": 10, "max_upload_mb": 5, "poll_seconds": 2,
                   "thumb_px": 40, "use_vlm": True, "use_claude": True}}
    app = create_app(cfg, tmp_path, lambda *a: None, start_worker=False,
                     access=Access(TEAM, AUD, fetch=certs))
    c = TestClient(app)
    assert c.get("/").status_code == 403                       # no token: straight to the port
    assert c.get("/", headers={HEADER: token(key=OTHER)}).status_code == 403
    alice, bob = {HEADER: token("alice@example.com")}, {HEADER: token("bob@example.com")}
    assert c.get("/", headers=alice).status_code == 200
    from test_web import upload

    job = upload(c, name="IMG_9.MOV", headers=alice)
    assert app.state.store.get(job).owner == "alice@example.com"
    assert c.get(f"/jobs/{job}", headers=alice).status_code == 200
    assert c.get(f"/jobs/{job}", headers=bob).status_code == 404  # not Bob's
    assert c.head(f"/files/{job}", headers=bob).status_code == 404
    assert "IMG_9" not in c.get("/", headers=bob).text            # nor in Bob's list


def test_require_access_needs_team_and_aud():
    with pytest.raises(ValueError):
        Access("", "")


def _app(tmp_path, adopt):
    cfg = {"web": {"data_dir": "web", "chunk_mb": 10, "max_upload_mb": 5, "poll_seconds": 2,
                   "thumb_px": 40, "use_vlm": True, "use_claude": True,
                   "adopt_ownerless": adopt}}
    return create_app(cfg, tmp_path, lambda *a: None, start_worker=False,
                      access=Access(TEAM, AUD, fetch=certs))


def test_first_and_only_person_adopts_jobs_from_before_sign_in(tmp_path):
    app = _app(tmp_path, True)
    old = app.state.store.create("IMG_1.MOV", 10).id          # made before sign-in: no owner
    c = TestClient(app)
    alice, bob = {HEADER: token("alice@example.com")}, {HEADER: token("bob@example.com")}
    assert c.get(f"/jobs/{old}", headers=alice).status_code == 200
    assert app.state.store.get(old).owner == "alice@example.com"
    late = app.state.store.create("IMG_2.MOV", 10).id         # one-time: not adopted later
    c.get("/", headers=bob)
    assert c.get(f"/jobs/{late}", headers=alice).status_code == 404
    assert app.state.store.get(late).owner == ""


def test_no_adoption_once_two_people_signed_in_or_when_off(tmp_path):
    app = _app(tmp_path, True)
    store = app.state.store
    store.seen("bob@example.com")                              # someone signed in before
    old = store.create("IMG_1.MOV", 10).id
    c = TestClient(app)
    c.get("/", headers={HEADER: token("alice@example.com")})
    assert store.get(old).owner == ""
    off = _app(tmp_path / "off", False)
    old = off.state.store.create("IMG_1.MOV", 10).id
    TestClient(off).get("/", headers={HEADER: token("alice@example.com")})
    assert off.state.store.get(old).owner == ""
