"""Every phone alert is kept, phone or not: Settings lists the latest, a test alert checks a
phone, and /api/alerts gives them to the native iPhone app to show as its own (2026-12-19)."""
import json

import pytest

pytest.importorskip("fastapi")
from test_visits import make


def test_alerts_are_kept_without_a_phone_and_listed(tmp_path):
    sent = []
    app, c, _ = make(tmp_path, sent)
    push = app.state.flow.push
    owner = ""  # the box's one person in tests
    assert push.send_all(owner, {"title": "Crate 1: Gold", "body": "Logos, $222",
                                 "url": "/r/j/master-1?t=9.0"}) == 0   # no phone yet
    got = c.get("/api/alerts").json()
    assert [a["title"] for a in got["alerts"]] == ["Crate 1: Gold"] and got["now"] > 0
    assert c.get("/api/alerts", params={"since": got["now"]}).json()["alerts"] == []
    page = c.get("/settings").text
    assert "Latest alerts" in page and "Logos, $222" in page and 'href="/r/j/master-1?t=9.0"' in page
    assert "Send a test alert" not in page and "Add to Home Screen" in page


def test_a_test_alert_reaches_the_phone_and_is_not_listed(tmp_path):
    sent = []
    app, c, _ = make(tmp_path, sent)
    push = app.state.flow.push
    push.subscribe("", {"endpoint": "https://push.example/a", "keys": {"p256dh": "x", "auth": "y"}})
    page = c.get("/settings").text
    assert "Send a test alert" in page and "Alerts go to 1 phone." in page
    r = c.post("/push/test", follow_redirects=False)
    assert r.status_code == 303 and "reached=1" in r.headers["location"]
    assert sent[0][1]["title"] == "crategoblin: test alert"
    assert "Sent: 1 phone reached" in c.get(r.headers["location"]).text
    assert c.get("/api/alerts").json()["alerts"] == []
    assert json.loads(json.dumps(push.recent(""))) == []


def test_the_feed_never_repeats_an_alert_at_since_and_is_404_while_alerts_are_off(tmp_path):
    sent = []
    app, c, _ = make(tmp_path, sent)
    push = app.state.flow.push
    push.send_all("", {"title": "a", "body": "", "url": "/r/j1/master-1?t=1.0"})
    at = c.get("/api/alerts").json()["alerts"][0]["at"]
    assert c.get("/api/alerts", params={"since": at}).json()["alerts"] == []   # not at since
    assert len(c.get("/api/alerts", params={"since": at - 0.001}).json()["alerts"]) == 1
    app2, c2, _ = make(tmp_path / "off")   # no push sender, and pywebpush off
    app2.state.flow.push.cfg = {**app2.state.flow.push.cfg, "enabled": False}  # a copy: CFG is shared
    assert c2.get("/api/alerts").status_code == 404
