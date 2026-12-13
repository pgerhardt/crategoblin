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
    assert "IMG_9" not in c.get("/upload", headers=bob).text            # nor in Bob's list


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


def lan_app(tmp_path, **web):
    cfg = {"web": {"data_dir": "web", "chunk_mb": 10, "max_upload_mb": 5, "poll_seconds": 2,
                   "thumb_px": 40, "use_vlm": True, "use_claude": True,
                   "lan_listen": ["192.168.4.18"], "lan_port": 8797,
                   "lan_allow": ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
                                 "100.64.0.0/10"], **web}}
    return create_app(cfg, tmp_path, lambda *a: None, start_worker=False,
                      access=Access(TEAM, AUD, fetch=certs))


def test_lan_listener_skips_access_for_private_sources_as_the_one_person(tmp_path):
    app = lan_app(tmp_path)
    online = TestClient(app, base_url="http://127.0.0.1:8790")
    user = {HEADER: token("user@example.com")}
    from test_web import upload

    job = upload(online, name="IMG_1.MOV", headers=user)       # signs in once online
    for peer in ("192.168.4.50", "10.0.0.7", "100.85.36.76"):  # home LAN, VPN (Tailscale)
        home = TestClient(app, base_url="http://192.168.4.18:8797", client=(peer, 50000))
        r = home.get("/upload")
        assert r.status_code == 200 and "IMG_1" in r.text       # the user's own videos
        assert home.get(f"/jobs/{job}").status_code == 200


def test_lan_listener_refuses_public_sources_and_forged_forwarding(tmp_path):
    app = lan_app(tmp_path)
    TestClient(app, base_url="http://127.0.0.1:8790").get(
        "/", headers={HEADER: token("user@example.com")})
    for peer in ("8.8.8.8", "2606:4700::1", "testclient"):
        c = TestClient(app, base_url="http://192.168.4.18:8797", client=(peer, 50000))
        assert c.get("/").status_code == 403
    # a forwarded-for header is ignored unless the peer is a trusted proxy
    c = TestClient(app, base_url="http://192.168.4.18:8797", client=("8.8.8.8", 50000))
    assert c.get("/", headers={"X-Forwarded-For": "192.168.4.50"}).status_code == 403
    app2 = lan_app(tmp_path / "b", lan_trusted_proxies=["192.168.4.2"])
    TestClient(app2, base_url="http://127.0.0.1:8790").get(
        "/", headers={HEADER: token("user@example.com")})
    via = TestClient(app2, base_url="http://192.168.4.18:8797", client=("192.168.4.2", 1))
    assert via.get("/", headers={"X-Forwarded-For": "192.168.4.50"}).status_code == 200
    assert via.get("/", headers={"X-Forwarded-For": "8.8.8.8"}).status_code == 403


def test_access_still_enforced_on_loopback_with_lan_mode_on(tmp_path):
    app = lan_app(tmp_path)
    for peer in ("127.0.0.1", "192.168.4.50"):  # even from a private address
        c = TestClient(app, base_url="http://127.0.0.1:8790", client=(peer, 50000))
        assert c.get("/").status_code == 403
        assert c.get("/", headers={"X-Forwarded-For": "192.168.4.50"}).status_code == 403
    # the LAN port on another address is not a LAN listener either
    c = TestClient(app, base_url="http://127.0.0.1:8797", client=("192.168.4.50", 1))
    assert c.get("/").status_code == 403


def test_lan_listener_needs_a_signed_in_person_and_stays_the_first(tmp_path):
    app = lan_app(tmp_path)
    home = TestClient(app, base_url="http://192.168.4.18:8797", client=("192.168.4.50", 1))
    assert home.get("/").status_code == 403                     # nobody yet
    online = TestClient(app, base_url="http://127.0.0.1:8790")
    for who in ("a@example.com", "b@example.com"):
        online.get("/", headers={HEADER: token(who)})
    assert home.get("/").status_code == 200                     # the first: the box's owner
    assert app.state.accounts.lan_user() == "a@example.com"


def every_route(app):
    """Each route of the app with made-up path values (a new route is covered as added)."""
    from starlette.routing import Mount, Route

    out = []
    for r in app.routes:
        if isinstance(r, Mount):
            out.append(("GET", r.path + "/app.css"))
        elif isinstance(r, Route):
            path = r.path.replace("{job_id}", "0123456789ab").replace("{vid}", "0123456789ab")
            path = path.replace("{name}", "x.jpg")
            for m in sorted(r.methods or {"GET"}):
                out.append((m, path))
    return out


def test_no_route_is_open_without_access_or_from_outside_the_lan(tmp_path):
    app = lan_app(tmp_path)
    TestClient(app, base_url="http://127.0.0.1:8790").get(
        "/", headers={HEADER: token("user@example.com")})          # one person signed in
    routes = every_route(app)
    paths = {p for _, p in routes}
    for p in ("/", "/visits", "/finds", "/places", "/jobs/0123456789ab/first.jpg",
              "/push/key", "/push/subscribe", "/sw.js", "/manifest.webmanifest",
              "/api/live/hello", "/api/live/crates/0123456789ab/stills",
              "/api/live/crates/0123456789ab/video", "/api/live/visits"):
        assert p in paths, p
    loopback = TestClient(app, base_url="http://127.0.0.1:8790")
    outside = TestClient(app, base_url="http://192.168.4.18:8797", client=("8.8.8.8", 1))
    for c in (loopback, outside):
        for method, path in routes:
            assert c.request(method, path).status_code == 403, (method, path)


def test_service_token_signs_in_as_its_owner():
    now = int(time.time())
    claims = {"common_name": "abc.access", "aud": [AUD], "iss": f"https://{TEAM}",
              "iat": now, "exp": now + 300}
    svc = jwt.encode(claims, KEY, algorithm="RS256", headers={"kid": "k1"})
    assert Access(TEAM, AUD, fetch=certs, services={"abc.access": "Me@Example.com"}
                  ).verify(svc) == "me@example.com"
    with pytest.raises(AccessError):
        Access(TEAM, AUD, fetch=certs).verify(svc)          # no mapping: refused


def test_a_service_token_not_signed_by_access_or_for_another_app_is_refused():
    now = int(time.time())
    mapped = Access(TEAM, AUD, fetch=certs, services={"abc.access": "me@example.com"})
    base = {"common_name": "abc.access", "iss": f"https://{TEAM}", "iat": now, "exp": now + 300}
    forged = jwt.encode({**base, "aud": [AUD]}, OTHER, algorithm="RS256", headers={"kid": "k1"})
    other_app = jwt.encode({**base, "aud": ["another-app"]}, KEY, algorithm="RS256",
                           headers={"kid": "k1"})
    unsigned = jwt.encode({**base, "aud": [AUD]}, None, algorithm="none")
    for t in (forged, other_app, unsigned, "abc.access"):
        with pytest.raises(AccessError):
            mapped.verify(t)
