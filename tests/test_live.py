"""Live crates from the iPhone app, offline: the naming worker is stubbed."""
import base64
import json
import shutil
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from crategoblin.web.app import create_app
from crategoblin.web.live import merge

FIX = Path(__file__).parent / "fixtures"
CFG = {"web": {"data_dir": "web", "chunk_mb": 10, "max_upload_mb": 5, "poll_seconds": 2,
               "thumb_px": 40, "min_clip_seconds": 5, "max_active_jobs": 9},
       "video": {"analysis_fps": 10, "analysis_width": 320, "still_threshold": 12.0,
                 "merge_threshold": 14.0, "min_segment_seconds": 0.3, "best_frame_trim": 0.2},
       "places": {"provider": "none"}, "push": {"min_tier": "gold"},
       "live": {"batch_max": 2, "same_seconds": 4.0, "retries": 1}}
JPEG = (FIX / "web_crop.jpg").read_bytes()
RANKED = json.loads((FIX / "web_ranked.json").read_text())


def by_title(title):
    return next(r for r in RANKED if r["title"].startswith(title))


class Namer:
    """Stands in for `cg live-worker`: names each still from a table keyed by seq."""

    def __init__(self):
        self.names, self.calls, self.fail = {}, [], 0

    def __call__(self, job, batch):
        preds = json.loads((batch / "predictions.json").read_text())
        self.calls.append([p["crop"] for p in preds])
        if self.fail:
            self.fail -= 1
            raise RuntimeError("model server down")
        out = []
        for p in preds:
            seq = int(p["crop"][5:9])
            if seq in self.names:
                out.append({**self.names[seq], "t": p["t"], "crop": p["crop"]})
        return out


def stub_runner(job, video_path, run_dir, progress):
    run_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(FIX / "web_ranked.json", run_dir / "ranked.json")
    shutil.copy(FIX / "web_crop.jpg", run_dir / "crop_0001_0001.0s.jpg")


@pytest.fixture
def filmed(monkeypatch):
    from crategoblin.video import decode
    monkeypatch.setattr(decode, "recorded", lambda path: (1_000_000.0, 42.0))
    monkeypatch.setattr(decode, "located", lambda path: None)


def make(tmp_path, sent=None):
    namer = Namer()

    def send(sub, payload):
        sent.append(json.loads(payload))
        return 201

    app = create_app(CFG, tmp_path, stub_runner, start_worker=False, live_runner=namer,
                     push_send=send if sent is not None else None)
    c = TestClient(app)
    if sent is not None:
        c.post("/push/subscribe", content=json.dumps(
            {"endpoint": "https://push.example/phone", "keys": {"p256dh": "x", "auth": "y"}}))
    return app, c, namer


def still(c, job, seq, t, body=JPEG, text=None):
    h = {"Content-Type": "image/jpeg"}
    if text:
        h["X-CG-Text"] = base64.urlsafe_b64encode(json.dumps(text).encode()).decode()
    return c.post(f"/api/live/crates/{job}/stills?seq={seq}&t={t}&sharp=500", content=body,
                  headers=h)


def wait_for(sent, n):
    for _ in range(100):
        if len(sent) >= n:
            return
        time.sleep(0.02)


def test_hello_serves_the_segmenter_settings_and_open_visit(tmp_path):
    _, c, _ = make(tmp_path)
    h = c.get("/api/live/hello").json()
    assert h["visit"] is None and h["segment"]["still_threshold"] == 12.0
    assert h["still"]["long_side"] == 1024 and h["alert_tier"] == "gold"
    v = c.post("/api/live/visits", content=json.dumps({"name": "Goodwill on Lamar"})).json()
    assert v["name"] == "Goodwill on Lamar"
    assert c.get("/api/live/hello").json()["visit"]["id"] == v["id"]


def test_the_phone_gets_the_finds_count_of_the_visits_card(tmp_path):
    app, c, namer = make(tmp_path)
    v = c.post("/api/live/visits", content=b'{"name": "Books"}').json()
    assert v["finds"] == 0
    job = c.post("/api/live/crates", content=json.dumps({"visit": v["id"]})).json()["id"]
    namer.names = {0: by_title("Love Is"), 1: by_title("Four Centuries")}  # a find, an unsure one
    still(c, job, 0, 1.0)
    still(c, job, 1, 9.0)
    assert app.state.live.step()
    visit = c.get("/api/live/hello").json()["visit"]
    assert visit["finds"] == 1 and visit["crates"] == 1
    assert "1 find<" in c.get("/visits").text.replace("1 find ", "1 find<")


def test_the_shops_price_and_notes_show_on_the_row_and_the_sheet(tmp_path):
    app, c, namer = make(tmp_path)
    vid = c.post("/api/live/visits", content=b'{"name": "Books"}').json()["id"]
    job = c.post("/api/live/crates", content=json.dumps({"visit": vid})).json()["id"]
    uk = {"note": "UK import", "sure": True, "country": "UK"}
    namer.names = {0: {**by_title("Love Is"), "store_price": 12.0,
                       "store_notes": [uk, {"note": "Promo", "sure": False}]},
                   1: {**by_title("Concierto"), "store_unread": True}}
    still(c, job, 0, 1.0)
    still(c, job, 1, 9.0)
    assert app.state.live.step()
    assert "Store $12" in c.get(f"/visits/{vid}").text
    row = next(r for r in c.get(f"/api/live/crates/{job}").json()["records"] if r["store"])
    assert row["store"] == 12.0 and row["title"].startswith("Love Is")
    sheet = c.get(f"/jobs/{job}/sheet?t=1.0").text
    assert "Store: $12, online from $" in sheet and "UK import · Promo (possible)" in sheet
    assert "Store note: not read" in c.get(f"/jobs/{job}/sheet?t=9.0").text


def test_stills_are_named_in_batches_and_alerted_once_each(tmp_path):
    sent = []
    app, c, namer = make(tmp_path, sent)
    live = app.state.live
    vid = c.post("/api/live/visits", content=b'{"name": "Hillcrest"}').json()["id"]
    crate = c.post("/api/live/crates", content=json.dumps({"visit": vid})).json()
    assert crate["n"] == 1 and crate["visit"] == vid
    job = crate["id"]
    namer.names = {0: by_title("Love Is"), 1: by_title("Concierto"),
                   2: by_title("Love Is"), 3: by_title("Four Centuries")}
    for seq, t in ((0, 1.0), (1, 2.5), (2, 3.0), (3, 9.0)):
        assert still(c, job, seq, t, text=["LOVE IS"]).json()["new"]
    assert not still(c, job, 1, 2.5).json()["new"]          # a retry of the same still
    assert still(c, job, 4, 5.0, body=b"GIF89a").status_code == 415
    assert live.busy() and not app.state.worker.run_one()   # live stills go first
    assert live.step() and namer.calls[0] == ["crop_0000_0001.0s.jpg", "crop_0001_0002.5s.jpg"]
    wait_for(sent, 1)
    time.sleep(0.1)
    titles = sorted(m["title"] for m in sent)
    assert titles == ["Crate 1: FLIP"], titles   # Concierto: gold, but a thin market
    assert "Love Is" in next(m for m in sent if "FLIP" in m["title"])["body"]
    assert live.step()                                       # seq 2 (same album, 2 s on) + 3
    recs = json.loads((app.state.store.run_dir(job) / "ranked.json").read_text())
    assert [r["title"][:10] for r in recs] == ["Love Is...", "Concierto ", "Four Centu"]
    assert not live.step()
    time.sleep(0.1)
    assert len(sent) == 1                                    # no repeat, no alert for "check"
    st = c.get(f"/api/live/crates/{job}").json()
    assert st["status"] == "live" and st["received"] == 4 and st["waiting"] == 0
    assert st["records"][0]["badge"] == "FLIP" and st["records"][0]["find"]
    assert st["records"][-1]["check"]
    # pages still work for a crate that has no video
    for page in ("/", f"/visits/{vid}", f"/jobs/{job}/results", f"/jobs/{job}"):
        assert c.get(page).status_code == 200, page
    assert "Live" in c.get(f"/jobs/{job}/results").text
    assert c.get(f"/jobs/{job}/thumb/crop_0000_0001.0s.jpg").status_code == 200
    # the crate ends: done, and nothing more is accepted
    assert c.post(f"/api/live/crates/{job}/end?seconds=12.5").json()["ok"]
    assert live.step() and app.state.store.get(job).status == "done"
    assert app.state.store.get(job).seconds == 12.5
    assert still(c, job, 9, 10.0).status_code == 409
    assert still(c, job, 3, 9.0).json() == {"ok": True, "new": False}
    time.sleep(0.1)
    assert len(sent) == 1                                    # crate_done sends nothing new


def test_a_failing_batch_is_retried_then_skipped(tmp_path):
    app, c, namer = make(tmp_path)
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    still(c, job, 0, 1.0)
    namer.fail = 5
    assert app.state.live.step() and app.state.live.counts(job) == (1, 1)
    assert "1 batch failed" in app.state.store.get(job).detail   # on the crate's chip
    assert app.state.live.step() and app.state.live.counts(job) == (1, 0)
    failed = c.get(f"/api/live/crates/{job}").json()["failed"]   # and in the API's status
    assert failed["batches"] == 2 and failed["stills"] == 1 and failed["last"]
    c.post(f"/api/live/crates/{job}/end")
    app.state.live.step()
    assert "could not be read" in app.state.store.get(job).error


def test_full_video_follows_and_its_run_alerts_only_new_finds(tmp_path, filmed):
    sent = []
    app, c, namer = make(tmp_path, sent)
    job = c.post("/api/live/crates", content=b'{"kind": "lp"}').json()["id"]
    namer.names = {0: by_title("Concierto")}
    still(c, job, 0, 1.0)
    app.state.live.step()
    data = b"\x00\x00\x00\x18ftypqt  " + b"v" * 30
    assert c.get(f"/api/live/crates/{job}/video").json()["offset"] == 0
    r = c.put(f"/api/live/crates/{job}/video?offset=0&size={len(data)}&name=IMG_1.MOV",
              content=data[:20])
    assert r.json() == {"offset": 20, "complete": False}
    assert "Full video on its way: 47%" in c.get(f"/jobs/{job}/results").text
    assert c.put(f"/api/live/crates/{job}/video?offset=5&size={len(data)}",
                 content=data[5:]).status_code == 409           # wrong offset: told where
    assert c.get(f"/api/live/crates/{job}/video").json()["offset"] == 20
    r = c.put(f"/api/live/crates/{job}/video?offset=20&size={len(data)}&name=IMG_1.MOV",
              content=data[20:])
    assert r.json()["complete"]
    s = app.state.store
    assert s.get(job).status == "live" and s.get(job).rerun == "full"   # stills first
    c.post(f"/api/live/crates/{job}/end?seconds=40")
    app.state.live.step()
    assert s.get(job).status == "queued"
    assert app.state.worker.run_one() and s.get(job).status == "done"
    wait_for(sent, 1)
    time.sleep(0.1)
    # the full run (with the Claude fallback) finds Love Is: one message for it
    assert len(sent) == 1 and "1 find" in sent[0]["title"] and "Love Is" in sent[0]["body"]
    app.state.worker.on_done(s.get(job))
    time.sleep(0.1)
    assert len(sent) == 1
    assert s.get(job).seconds == 42.0 and (s.dir(job) / "run.prev").is_dir()
    assert c.get(f"/jobs/{job}/results").status_code == 200
    assert c.get(f"/api/live/crates/{job}/video").json()["complete"]


def test_end_can_come_before_the_last_stills(tmp_path):
    app, c, namer = make(tmp_path)
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    still(c, job, 0, 1.0)
    c.post(f"/api/live/crates/{job}/end?seconds=5&stills=2")
    while app.state.live.step():
        pass
    assert app.state.store.get(job).status == "live"        # one still still on its way
    still(c, job, 1, 3.0)
    while app.state.live.step():
        pass
    assert app.state.store.get(job).status == "done" and len(namer.calls) == 2


def test_a_crate_left_open_closes_itself(tmp_path):
    app, c, _ = make(tmp_path)
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    assert not app.state.live.step()
    app.state.store.update(job, created=time.time() - 3600)
    assert app.state.live.step() and app.state.store.get(job).status == "done"


def test_other_peoples_crates_are_not_found(tmp_path):
    app, c, _ = make(tmp_path)
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    app.state.store.update(job, owner="someone@else")
    assert still(c, job, 0, 1.0).status_code == 404
    assert c.get(f"/api/live/crates/{job}").status_code == 404


def test_merge_keeps_one_row_per_cover():
    a = {**by_title("Love Is"), "t": 1.0}
    b = {**by_title("Love Is"), "t": 30.0}          # same album later: a second copy
    recs, added = merge([a], [{**a, "t": 2.0}, b], 4.0)
    assert added == [b] and len(recs) == 2


CHILD = r'''
import json, sys
from pathlib import Path
for line in sys.stdin:
    req = json.loads(line)
    run = Path(req["run"])
    print("naming", run.name, flush=True)
    if req["kind"] == "45":
        print("@@live " + json.dumps({"ok": False, "error": "no 45s here"}), flush=True)
        continue
    preds = json.loads((run / "predictions.json").read_text())
    (run / "ranked.json").write_text(json.dumps([{"title": p["crop"], "t": p["t"]} for p in preds]))
    print("@@live " + json.dumps({"ok": True}), flush=True)
'''


def test_resident_worker_answers_batch_after_batch(tmp_path):
    import sys

    from crategoblin.web.live import Resident
    from crategoblin.web.store import Job

    r = Resident({"web": {}}, cmd=[sys.executable, "-c", CHILD])
    job = Job("a" * 12, "live.mov", 0, 0, "live", "", "", "", 0.0, 0.0, None)
    for n in (1, 2):
        b = tmp_path / f"b{n}"
        b.mkdir()
        (b / "predictions.json").write_text(json.dumps([{"crop": f"c{n}.jpg", "t": float(n)}]))
        assert r(job, b) == [{"title": f"c{n}.jpg", "t": float(n)}]
        assert "naming" in (b / "log.txt").read_text()
    first = r.p.pid
    job.kind = "45"
    with pytest.raises(RuntimeError, match="no 45s"):
        r(job, tmp_path / "b1")
    assert r.p.pid == first                      # the same process all along
    r.stop()


def test_live_worker_command_runs_identify_then_rank(tmp_path, monkeypatch, capsys):
    import io

    from crategoblin import cli

    seen = []
    monkeypatch.setattr(cli, "_keep_open", lambda: None)
    monkeypatch.setattr(cli, "cmd_identify", lambda a: seen.append(("identify", a.vlm,
                                                                     a.claude)) or 0)
    monkeypatch.setattr(cli, "cmd_rank", lambda a: seen.append(("rank", a.video)) or 0)
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"run": str(tmp_path)}) + "\n"))
    assert cli.main(["live-worker"]) == 0
    assert seen == [("identify", True, False), ("rank", None)]
    assert '@@live {"ok": true}' in capsys.readouterr().out


def test_merge_keeps_the_earlier_sighting_whatever_order_batches_finish():
    a = {"kind": "master", "id": 7, "t": 74.9, "title": "Gold"}
    b = {"kind": "master", "id": 7, "t": 77.0, "title": "Gold"}
    one, _ = merge([], [a, b], 4.0)
    late, added = merge([b], [a], 4.0)
    assert [r["t"] for r in one] == [r["t"] for r in late] == [74.9]
    assert added == []                      # the row was already alerted once


def test_two_workers_name_each_still_once(tmp_path):
    import threading

    seen, lock = [], threading.Lock()

    def slow(job, batch):
        preds = json.loads((batch / "predictions.json").read_text())
        time.sleep(0.05)
        with lock:
            seen.extend(p["crop"] for p in preds)
        return []

    app = create_app(CFG, tmp_path, stub_runner, start_worker=False, live_runner=[slow, slow])
    c = TestClient(app)
    job = c.post("/api/live/crates", json={}).json()["id"]
    for i in range(7):
        still(c, job, i, float(i))
    live = app.state.live
    threads = [threading.Thread(target=lambda r=r: [live.step(r) for _ in range(6)])
               for r in live.runners]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(seen) == sorted(set(seen)) and len(seen) == 7
    assert live.counts(job) == (7, 0)


def test_each_live_request_leaves_one_journal_line_without_identities(tmp_path, capsys):
    _app, c, _namer = make(tmp_path)
    capsys.readouterr()
    c.get("/api/live/hello")
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    c.post(f"/api/live/crates/{job}/stills?seq=1&t=1&sharp=500", content=b"not a jpeg",
           headers={"Content-Type": "image/jpeg"})
    c.get("/api/live/crates/ffffffffffff")
    lines = [x for x in capsys.readouterr().out.splitlines() if x.startswith("live api:")]
    assert lines[0].startswith("live api: GET /api/live/hello 200 ")
    assert any(" 415 " in x and "refused=bad content type" in x for x in lines)
    assert any(" 404 " in x and "refused=" in x for x in lines)
    assert all("@" not in x and "127.0.0.1" not in x and "testclient" not in x for x in lines)


def test_names_show_before_their_prices(tmp_path):
    """A batch named but still being priced: its names are on the phone already, once, and
    give way to the priced rows."""
    app, c, namer = make(tmp_path)
    live = app.state.live
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    namer.names = {0: by_title("Love Is")}
    still(c, job, 0, 1.0)
    still(c, job, 1, 9.0)
    seen = []

    def slow(j, batch):
        pred = json.loads((batch / "predictions.json").read_text())
        named = {"artist": "A", "title": "Love Is...", "master_id": "7"}
        assert c.get(f"/api/live/crates/{job}").json()["records"] == []
        (batch / "predictions_vlm.json").write_text(json.dumps([{**pred[0], **named}, pred[1]]))
        seen.extend(c.get(f"/api/live/crates/{job}").json()["records"])
        return namer(j, batch)

    assert live.step(slow)
    assert [(r["title"], r["money"], r["find"]) for r in seen] == [("Love Is...", "…", False)]
    after = c.get(f"/api/live/crates/{job}").json()["records"]
    assert len(after) == 1 and after[0]["money"] != "…"


def test_naming_runs_ahead_of_pricing(tmp_path):
    """With pricers of their own, stills are named while the ones before them wait for
    Discogs; the crate closes, and its extras start, only when all are priced."""
    app, c, namer = make(tmp_path)
    live = app.state.live
    live.batch_max = 1
    ran = []
    live.after = lambda j: ran.append(j.id)
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    namer.names = {0: by_title("Love Is"), 1: next(r for r in RANKED if not r["title"].startswith("Love Is"))}

    def name(j, batch):
        pred = json.loads((batch / "predictions.json").read_text())
        (batch / "predictions_vlm.json").write_text(json.dumps(
            [{**p, "artist": "A", "title": f"T{p['t']:.0f}", "master_id": f"9{p['t']:.0f}"} for p in pred]))
        return []

    live.pricers = [namer]
    for n, t in ((0, 1.0), (1, 20.0)):
        still(c, job, n, t)
    c.post(f"/api/live/crates/{job}/end", json={"seconds": 30, "stills": 2})
    assert live.step(name) and live.step(name)          # both named, none priced
    got = c.get(f"/api/live/crates/{job}").json()
    assert (got["waiting"], [r["money"] for r in got["records"]]) == (0, ["…", "…"])
    assert not live.step(name) and live.busy()          # not closed: prices are still due
    boom = live.price_step(lambda j, b: 1 / 0)          # a failed try is tried again
    assert boom and len(live._state(job)["unpriced"]) == 2
    assert live.price_step(namer) and live.price_step(namer) and not live.price_step(namer)
    assert not live.busy() or live.step(name)
    live.step(name)
    assert live.store.get(job).status == "done"
    rows = c.get(f"/api/live/crates/{job}").json()["records"]
    assert len(rows) == 2 and all(r["money"] != "…" for r in rows)
    for _ in range(50):
        if ran:
            break
        time.sleep(0.02)
    assert ran == [job]


def test_a_batch_that_cannot_be_priced_still_lists_its_names(tmp_path):
    app, c, _ = make(tmp_path)
    live = app.state.live
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    still(c, job, 0, 1.0)

    def name(j, batch):
        pred = json.loads((batch / "predictions.json").read_text())
        (batch / "predictions_vlm.json").write_text(json.dumps(
            [{**p, "artist": "A", "title": "T", "master_id": 9} for p in pred]))
        return []

    live.pricers = [lambda j, b: 1 / 0]
    assert live.step(name)
    while live.price_step(live.pricers[0]):
        pass
    row = c.get(f"/api/live/crates/{job}").json()["records"][0]
    assert (row["title"], row["value"]) == ("T", None)
    assert live._state(job)["unpriced"] == []


def test_extras_cut_off_by_a_restart_run_at_the_next_start(tmp_path):
    app, c, _ = make(tmp_path)
    live = app.state.live
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    live.store.update(job, status="done")
    due = live.dir(job) / "extras_due"
    due.touch()
    ran = []
    live.after, live.runners = (lambda j: ran.append(j.id)), []
    live.start()
    for _ in range(100):
        if not due.exists():
            break
        time.sleep(0.02)
    assert ran == [job] and not due.exists()


def test_every_crates_names_come_before_any_crates_cover_checks(tmp_path):
    app, c, _ = make(tmp_path)
    live, ran = app.state.live, []
    jobs = [c.post("/api/live/crates", content=b"{}").json()["id"] for _ in range(3)]
    for j in jobs:
        live.store.update(j, status="done")
        (live.dir(j) / "extras_due").touch()

    def both(job):
        raise AssertionError("the two parts run apart")

    both.first = lambda j: (time.sleep(0.02), ran.append("first"))
    both.rest = lambda j: ran.append("rest")
    live.after, live.runners = both, []
    live.start()
    for _ in range(400):
        if len(ran) == 6:
            break
        time.sleep(0.02)
    assert ran == ["first"] * 3 + ["rest"] * 3


def test_a_piece_bigger_than_the_advertised_size_is_still_taken(tmp_path):
    """An app build from before the pieces got smaller sends the old size."""
    cfg = {**CFG, "web": {**CFG["web"], "max_upload_mb": 50},
           "live": {**CFG["live"], "video_chunk_mb": 4, "video_piece_max_mb": 32}}
    c = TestClient(create_app(cfg, tmp_path, stub_runner, start_worker=False,
                              live_runner=Namer()))
    assert c.get("/api/live/hello").json()["video_chunk_mb"] == 4
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    mb = 1024 * 1024
    piece = b"\0\0\0\x14ftypqt  " + b"\0" * (16 * mb - 12)
    url = f"/api/live/crates/{job}/video?offset=0&size={40 * mb}"
    assert c.put(url, content=piece).json() == {"offset": 16 * mb, "complete": False}
    assert c.put(f"/api/live/crates/{job}/video?offset={16 * mb}&size={40 * mb}",
                 content=b"\0" * (33 * mb)).status_code == 413


def test_one_still_is_one_row_whichever_batch_names_it():
    """Basement Books, 2026-12-15: ten pictures stood twice, named and "Not named yet"."""
    named = {**by_title("Love Is"), "t": 1.0, "crop": "a.jpg", "check": False}
    ghost = {"t": 1.0, "crop": "a.jpg", "kind": "read", "id": "t10", "artist": "", "title": "",
             "check": True}
    other = {**ghost, "t": 5.0, "id": "t50", "crop": "b.jpg"}
    for have, new in (([], [named, ghost, other]), ([ghost, other], [named]),
                      ([named, other], [ghost])):
        recs, added = merge(have, new, 4.0)
        assert sorted(r["crop"] for r in recs) == ["a.jpg", "b.jpg"], (have, new)
        assert named in recs and ghost not in recs + added


def test_a_record_the_ranking_named_is_not_listed_as_unnamed_too():
    from crategoblin.price.rank import read_rows
    e = {"t": 1.0, "crop": "a.jpg", "unnamed": "show"}
    assert len(read_rows([e], [], {"enabled": True})) == 1
    assert read_rows([{**e, "master_id": 7, "artist": "A", "title": "B"}], [], {"enabled": True}) == []


def test_with_auto_redo_off_the_video_is_kept_and_the_list_stays(tmp_path, filmed, monkeypatch):
    monkeypatch.setitem(CFG, "live", {**CFG.get("live", {}), "auto_redo": False})
    app, c, namer = make(tmp_path)
    job = c.post("/api/live/crates", content=b'{"kind": "lp"}').json()["id"]
    namer.names = {0: by_title("Concierto")}
    still(c, job, 0, 1.0)
    app.state.live.step()
    crop = json.loads((app.state.store.run_dir(job) / "ranked.json").read_text())[0]["crop"]
    r = c.get(f"/jobs/{job}/still/{crop}")     # no video yet: the phone's own picture
    assert r.status_code == 200 and r.content == JPEG
    assert c.get(f"/jobs/{job}/still/crop_0099_0099.0s.jpg").status_code == 404
    c.post(f"/api/live/crates/{job}/end?seconds=40")
    app.state.live.step()
    data = b"\x00\x00\x00\x18ftypqt  " + b"v" * 30
    assert c.put(f"/api/live/crates/{job}/video?offset=0&size={len(data)}&name=IMG_1.MOV",
                 content=data).json()["complete"]
    s = app.state.store
    assert s.get(job).status == "done" and not s.get(job).rerun
    assert not app.state.worker.run_one() and s.video(s.get(job)).exists()
    assert c.get(f"/api/live/crates/{job}/video").json()["complete"]


def test_the_whole_rest_of_a_video_goes_in_one_piece(tmp_path):
    """In the background the app sends everything left as one request."""
    cfg = {**CFG, "web": {**CFG["web"], "max_upload_mb": 50},
           "live": {**CFG["live"], "video_chunk_mb": 4, "video_save_mb": 1}}
    c = TestClient(create_app(cfg, tmp_path, stub_runner, start_worker=False,
                              live_runner=Namer()))
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    mb = 1024 * 1024
    data = b"\0\0\0\x14ftypqt  " + bytes(range(256)) * (40 * mb // 256) + b"tail"
    size = len(data)
    url = f"/api/live/crates/{job}/video?offset=0&size={size}&name=IMG_2.MOV"
    assert c.put(url, content=data[:4 * mb]).json() == {"offset": 4 * mb, "complete": False}

    def pieces():  # streamed, as iOS sends a file
        rest = data[4 * mb:]
        for i in range(0, len(rest), 300_000):
            yield rest[i:i + 300_000]

    r = c.put(f"/api/live/crates/{job}/video?offset={4 * mb}&size={size}&name=IMG_2.MOV",
              content=pieces())
    assert r.json()["complete"]
    assert c.get(f"/api/live/crates/{job}/video").json()["complete"]


def test_a_tiny_first_piece_must_still_look_like_a_video(tmp_path):
    c = TestClient(create_app(CFG, tmp_path, stub_runner, start_worker=False,
                              live_runner=Namer()))
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    r = c.put(f"/api/live/crates/{job}/video?offset=0&size=100&name=a.mov", content=b"<html>")
    assert r.status_code == 415


def test_a_video_that_would_fill_the_disk_is_not_taken(tmp_path, monkeypatch):
    import shutil
    from collections import namedtuple

    c = TestClient(create_app(CFG, tmp_path, stub_runner, start_worker=False,
                              live_runner=Namer()))
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    disk = namedtuple("disk", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: disk(0, 0, 10e9 + 50))
    url = f"/api/live/crates/{job}/video?offset=0&size=100&name=a.mov"
    piece = b"\0\0\0\x14ftypqt  "
    assert c.put(url, content=piece).status_code == 507          # 100 to come, 50 to spare
    monkeypatch.setattr(shutil, "disk_usage", lambda p: disk(0, 0, 11e9))
    assert c.put(url, content=piece).json() == {"offset": 12, "complete": False}


class Pricer:
    """A `cg live-worker` that prices: quick prices, full ones, and the closer look."""

    def __init__(self, quick, full):
        self.quick, self.full, self.did = quick, full, []

    def _rows(self, batch, table):
        f = batch / "predictions_vlm.json"
        f = f if f.exists() else batch / "predictions.json"
        return [{**table[int(p["crop"][5:9])], "t": p["t"], "crop": p["crop"]}
                for p in json.loads(f.read_text())]

    def rough(self, job, batch):
        self.did.append(("rough", batch.name))
        return self._rows(batch, self.quick)

    def check(self, job, batch, crops):
        self.did.append(("check", batch.name, len(crops)))
        return [{**r, "store_price": 35.0} for r in self._rows(batch, self.full)]

    def __call__(self, job, batch):
        self.did.append(("full", batch.name))
        return self._rows(batch, self.full)


def row(title, value, **more):
    return {"artist": "A", "title": title, "kind": "master", "id": title, "value": value,
            "tier": "gold" if value >= 10 else "bronze", "check": False, "score": value, **more}


def test_every_record_gets_a_quick_price_first_and_a_possible_find_is_worked_out_next(tmp_path):
    sent = []
    app, c, _ = make(tmp_path, sent)
    live = app.state.live
    live.batch_max, live.rough_first, live.check_first = 1, True, True
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    full = {0: row("Cheap", 2.0), 1: row("Dear", 28.0), 2: row("Plain", 3.0)}
    p = Pricer({k: {**r, "value": r["value"] + 1, "rough": True} for k, r in full.items()}, full)
    live.pricers = [p]
    for n in range(3):
        still(c, job, n, 10.0 * n)
        assert live.step(lambda j, b: [])
    for _ in range(3):
        assert live.price_step(p)
    got = c.get(f"/api/live/crates/{job}").json()["records"]
    assert [(r["title"], r["money"], r["find"]) for r in got] == [
        ("Dear", "checking…", False), ("Plain", "~$4", False), ("Cheap", "~$3", False)]
    assert live.price_step(p) and live.price_step(p) and live.price_step(p)
    assert p.did == [("rough", "b0001"), ("rough", "b0002"), ("rough", "b0003"),
                     ("full", "b0002"), ("check", "b0002", 1), ("full", "b0001"),
                     ("full", "b0003")]
    got = c.get(f"/api/live/crates/{job}").json()["records"]
    # the shop asks $35 for a $28 record: never called a find, nor sent to the phone as one
    assert [(r["title"], r["money"], r["store"], r["find"]) for r in got] == [
        ("Dear", "$28", 35.0, False), ("Plain", "$3", None, False),
        ("Cheap", "$2", None, False)]
    assert not live.price_step(p) and not live.busy()


def test_a_crate_goes_on_without_quick_prices_or_the_closer_look(tmp_path):
    app, c, _ = make(tmp_path)
    live = app.state.live
    live.rough_first = live.check_first = True
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    p = Pricer({}, {0: row("Dear", 28.0)})  # its quick price fails
    p.check = lambda *a: 1 / 0
    still(c, job, 0, 1.0)
    live.pricers = [p]
    assert live.step(lambda j, b: [])
    assert live.price_step(p) and live.price_step(p) and not live.price_step(p)
    got = c.get(f"/api/live/crates/{job}").json()["records"]
    assert [(r["title"], r["money"], r["find"]) for r in got] == [("Dear", "$28", True)]


def test_an_unsure_record_with_a_high_quick_price_has_its_cover_compared(tmp_path):
    app, c, _ = make(tmp_path)
    live = app.state.live
    live.batch_max, live.rough_first, live.check_first = 1, True, True
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    full = {0: row("Debut", 1.9, check=True), 1: row("Plain", 1.9, check=True)}
    p = Pricer({0: row("Debut", 25.0, check=True), 1: row("Plain", 3.0, check=True)}, full)
    live.pricers = [p]
    for n in range(2):
        still(c, job, n, 10.0 * n)
        assert live.step(lambda j, b: [])
    while live.price_step(p):
        pass
    assert [d for d in p.did if d[0] == "check"] == [("check", "b0001", 1)]


def test_a_cheap_listed_find_leads_the_phones_list_and_is_never_cut_off(tmp_path):
    app, c, _ = make(tmp_path)
    live = app.state.live
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    rows = [{**row(f"R{n}", 9.0 - n / 10), "t": float(n)} for n in range(70)]
    rows += [{**row("Song Book", 1.5), "t": 80.0, "check_pressing": {"value": 79.0}}]
    live._write_ranked(job, rows)
    got = c.get(f"/api/live/crates/{job}").json()["records"]
    assert (got[0]["title"], got[0]["find"], got[1]["title"]) == ("Song Book", True, "R0")


def test_a_crate_is_listed_with_its_first_picture_whole(tmp_path):
    """Which crate is crate 1: its first still, small, on every list of crates; a tap shows
    it large and the phone gets its address."""
    _, c, _ = make(tmp_path)
    vid = c.post("/api/live/visits", json={"name": "Here"}).json()["id"]
    job = c.post("/api/live/crates", json={"visit": vid}).json()["id"]
    assert c.get(f"/api/live/crates/{job}").json()["first_still"] == ""
    assert 'class="cfirst"' not in c.get(f"/visits/{vid}").text
    still(c, job, 3, 9.0)
    still(c, job, 0, 1.0)  # a still that came late is the first all the same
    got = c.get(f"/api/live/crates/{job}").json()
    url = f"/jobs/{job}/front/crop_0000_0001.0s.jpg"
    assert (got["first_still"], got["first_still_big"]) == (url, url + "?big=1")
    for u in (url, url + "?big=1"):
        assert c.get(u).headers["content-type"] == "image/jpeg"
    for page in (f"/visits/{vid}", f"/visits/{vid}/crates", f"/jobs/{job}/results", "/upload"):
        assert f'data-front="{url}?big=1"' in c.get(page).text, page


def test_a_worker_does_not_hoard_memory_per_thread(tmp_path, monkeypatch):
    """2026-12-16: naming workers grew to 7 GB in nine minutes of filming."""
    import sys

    from crategoblin.web.live import Resident

    monkeypatch.delenv("MALLOC_ARENA_MAX", raising=False)
    r = Resident({"web": {}}, cmd=[sys.executable, "-c",
                                   "import os; print(os.environ.get('MALLOC_ARENA_MAX'))"])
    assert r._start().communicate()[0].strip() == "2"


def spare_batches(reads):
    """A naming worker that reads spares: {seq: (title or "", price on the sticker)}."""
    def run(job, batch):
        preds = json.loads((batch / "predictions.json").read_text())
        notes, lines = {}, {}
        for p in preds:
            title, price = reads.get(int(p["crop"][5:9]), ("", None)) if "b_" in p["crop"] else ("", None)
            if title:
                p.update(artist="Ry Cooder", title=title, master_id=77, method="vlm", score=100,
                         ocr_text=f"RY COODER {title}")
            if price:
                notes[p["crop"]] = {"price": price, "notes": []}
                lines[p["crop"]] = [{"text": title, "box": [0.6, 0.5, 0.8, 0.52]},
                                    {"text": f"${price:.0f}", "box": [0.8, 0.54, 0.9, 0.56]}]
        (batch / "predictions_vlm.json").write_text(json.dumps(preds))
        (batch / "storenotes.json").write_text(json.dumps(notes))
        (batch / "ocr_cache_v2.json").write_text(json.dumps(lines))
        return []
    return run


def spare(c, job, seq, t, **more):
    return c.post(f"/api/live/crates/{job}/stills", params={"seq": seq, "t": t, "sharp": 9, "alt": 1, **more},
                  content=JPEG, headers={"Content-Type": "image/jpeg"})


def test_a_record_that_needs_another_picture_is_asked_for_and_settled_by_it(tmp_path):
    app, c, _ = make(tmp_path)
    live = app.state.live
    live.spares.on = True
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    unsure = {"check": True, "why": ["no title read"]}
    full = {0: row("Got Rhythm", 1.0, **unsure), 1: row("Plain", 3.0, store_unread=True), 2: row("Sure", 2.0),
            3: row("Ruled", 1.0, **unsure)}
    p = Pricer({}, full)
    live.pricers = [p]
    for n in range(4):
        still(c, job, n, 10.0 * n)
    while live.step(lambda j, b: []):
        pass
    while live.price_step(p):
        pass
    c.post(f"/jobs/{job}/rate", data={"rkey": "30.0", "verdict": "1"})
    got = c.get(f"/api/live/crates/{job}").json()
    assert got["want"] == [{"seq": 0, "why": "title not read"}, {"seq": 1, "why": "price sticker not read"}]
    assert {r["title"]: r["seq"] for r in got["records"]} == {"Got Rhythm": 0, "Plain": 1, "Sure": 2, "Ruled": 3}
    for n, new in ((0, True), (0, False), (1, True), (2, True)):  # 2 was never asked for: taken too
        assert spare(c, job, n, 10.0 * n).json() == {"ok": True, "new": new}
    got = c.get(f"/api/live/crates/{job}").json()
    assert "want" not in got and (got["received"], got["waiting"]) == (4, 0)  # the spares are not counted
    live.confidence = None  # every name read here is sure
    name = spare_batches({0: ("Get Rhythm", None), 1: ("Plain", 8.0), 2: ("Other", None)})
    p.full = {0: row("Get Rhythm", 4.0)}
    while live.step(name):
        pass
    while live.price_step(p):
        pass
    got = c.get(f"/api/live/crates/{job}").json()["records"]
    assert {(r["title"], r["seq"], r["t"], r["store"]) for r in got} == {
        ("Get Rhythm", 0, 0.0, None), ("Plain", 1, 10.0, 8.0), ("Sure", 2, 20.0, None), ("Ruled", 3, 30.0, None)}
    thumb = next(r["thumb"] for r in got if r["title"] == "Get Rhythm")
    assert "crop_0000b_" in thumb and c.get(thumb).status_code == 200


def test_a_spare_after_the_crate_closed_is_taken_and_changes_nothing(tmp_path):
    app, c, _ = make(tmp_path)
    live = app.state.live
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    still(c, job, 0, 1.0)
    namer = Namer()
    namer.names[0] = row("Debut", 1.0, check=True, why=["no title read"])
    assert live.step(namer)
    assert "want" not in c.get(f"/api/live/crates/{job}").json()  # off in this config
    c.post(f"/api/live/crates/{job}/end", params={"seconds": 5, "stills": 1})
    assert live.step(namer) and not live.step(namer)
    assert spare(c, job, 0, 1.0).json() == {"ok": True, "new": True}
    assert not live.step(namer) and len(namer.calls) == 1
    assert [r["title"] for r in c.get(f"/api/live/crates/{job}").json()["records"]] == ["Debut"]


def test_a_crate_waits_a_moment_for_the_spares_it_asked_for(tmp_path):
    app, c, _ = make(tmp_path)
    live = app.state.live
    live.spares.on = True
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    namer = Namer()
    for n in range(2):
        still(c, job, n, 10.0 * n)
        namer.names[n] = row(f"R{n}", 1.0, check=True, why=["no title read"])
    assert live.step(namer)
    c.post(f"/api/live/crates/{job}/end", params={"seconds": 5, "stills": 2})
    assert len(c.get(f"/api/live/crates/{job}").json()["want"]) == 2
    spare(c, job, 0, 0.0)  # this phone sends spares, so the other one is on its way
    assert live.step(spare_batches({})) and not live.step(namer)
    live.spares.wait = 0
    assert live.step(namer) and app.state.store.get(job).status == "done"


def test_a_quick_price_near_a_finds_is_worked_out_before_the_rest(tmp_path):
    app, c, _ = make(tmp_path)
    live = app.state.live
    live.batch_max, live.rough_first, live.near = 1, True, 7.0
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    full = {0: row("Cheap", 2.0), 1: row("Gold", 10.75), 2: row("Dear", 28.0)}
    p = Pricer({0: row("Cheap", 2.0), 1: row("Gold", 7.0), 2: row("Dear", 28.0)}, full)
    live.pricers = [p]
    for n in range(3):
        still(c, job, n, 10.0 * n)
        assert live.step(lambda j, b: [])
    for _ in range(3):
        assert live.price_step(p)
    got = {r["title"]: r for r in c.get(f"/api/live/crates/{job}").json()["records"]}
    assert (got["Gold"]["money"], got["Gold"]["find"], got["Gold"].get("checking")) == ("~$7", False, None)
    assert (got["Dear"]["checking"], got["Dear"]["find"]) == (True, False)
    while live.price_step(p):
        pass
    assert [b for k, b in p.did if k == "full"] == ["b0003", "b0002", "b0001"]


def test_a_spare_that_shows_the_next_record_takes_nothing_from_this_one(tmp_path):
    app, c, _ = make(tmp_path)
    live = app.state.live
    live.spares.on = True
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    p = Pricer({}, {0: {**row("Martika", 1.0, check=True, why=["no title read"]), "artist": "Martika"},
                    1: {**row("Plain", 3.0, store_unread=True), "artist": "Somebody"}})
    live.pricers = [p]
    for n in range(2):
        still(c, job, n, 10.0 * n)
    while live.step(lambda j, b: []) or live.price_step(p):
        pass
    for n in range(2):
        assert spare(c, job, n, 10.0 * n + 0.6).json()["new"]
    live.confidence = None
    name = spare_batches({0: ("Get Rhythm", 9.0), 1: ("Bop Till You Drop", 8.0)})
    p.full = {0: {**row("Get Rhythm", 4.0), "artist": "Ry Cooder"}}
    while live.step(name) or live.price_step(p):
        pass
    got = c.get(f"/api/live/crates/{job}").json()["records"]
    assert {(r["title"], r["t"], r["store"]) for r in got} == {
        ("Martika", 0.0, None), ("Get Rhythm", 0.6, None), ("Plain", 10.0, None)}


def test_a_cover_that_gave_no_name_is_asked_for_too(tmp_path):
    app, c, _ = make(tmp_path)
    live = app.state.live
    live.spares.on = True
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    still(c, job, 4, 2.0)
    assert "want" not in c.get(f"/api/live/crates/{job}").json()  # not read yet
    p = Pricer({}, {})
    live.pricers = [p]
    while live.step(spare_batches({})):
        pass
    assert c.get(f"/api/live/crates/{job}").json()["want"] == [{"seq": 4, "why": "cover not read"}]
    spare(c, job, 4, 2.5)
    live.confidence, p.full = None, {4: row("Get Rhythm", 4.0)}
    while live.step(spare_batches({4: ("Get Rhythm", None)})) or live.price_step(p):
        pass
    got = c.get(f"/api/live/crates/{job}").json()
    assert [(r["title"], r["seq"]) for r in got["records"]] == [("Get Rhythm", 4)] and "want" not in got


def test_a_spares_name_must_be_all_there_in_print():
    from crategoblin.web.spare import spelled

    def r(artist, title):
        return {"artist": artist, "title": title}
    assert spelled(r("Steely Dan", "Gold"), "STEELY DAN GOLD mca")
    assert spelled(r("Mason Proffit", "Wanted"), "MASON PROFFITT WANTED")
    assert spelled(r("Jan & Dean", "The Little Old Lady (From Pasadena)"), "jan dean little old lady")
    assert spelled(r("Unknown Artist", "90 Minutes Of Christmas Music"), "90 Minutes of Christmas Music")
    assert not spelled(r("Joe Stereo", "Stereotyp"), "STEREO VANGUARD")
    assert not spelled(r("The Christmas Strings", "Merry Christmas"), "Merry Christmas Capitol")
    assert not spelled(r("Mom's Apple Pie", "Mom's Apple Pie"), "MOM'S APPLE PIE #2")


def test_the_act_alone_does_not_make_two_pictures_one_record():
    from crategoblin.web.spare import read_on, same_record
    walls = {"artist": "Dan Fogelberg", "title": "Windows And Walls"}
    assert not same_record(walls, {"artist": "Dan Fogelberg", "title": "Dan Fogelberg"})
    assert same_record({"artist": "The Kinks", "title": "Low Budget"},
                       read_on({"why": ["seen, not named", "may say: THE KINKS – FROM BUDGET"]}))


def test_a_price_on_the_cover_behind_is_not_this_records():
    from crategoblin.web.spare import own_sticker

    def ln(text, y):
        return {"text": text, "box": [0.7, y, 0.8, y + 0.02]}
    r = {"artist": "Windham Hill Artists", "title": "A Winter's Solstice"}
    behind = [ln('"Tarkus"', 0.35), ln("$16", 0.37), ln("AWINTER'S SOLSTICE", 0.54)]
    assert not own_sticker(r, behind) and own_sticker({"artist": "", "title": "Tarkus"}, behind)
    assert own_sticker(r, [ln("A Winter's Solstice", 0.6), ln("$3", 0.64)])
    assert not own_sticker(r, [ln("SOLSTICE", 0.6)])


def test_spares_never_hold_up_the_next_record(tmp_path):
    app, c, namer = make(tmp_path)
    live = app.state.live
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    for n in range(5):
        still(c, job, n, 10.0 * n)
    while live.step(namer):
        pass
    for n in range(5):
        spare(c, job, n, 10.0 * n + 1)
    namer.calls.clear()
    seen = []

    def during(j, batch):  # another worker, while this one reads spares
        still(c, job, 5, 60.0)
        seen.append((live.step(namer), live.step(namer)))
        return []
    assert live.step(during)
    assert seen == [(True, False)]  # the new record is read; no second batch of spares
    assert namer.calls == [["crop_0005_0060.0s.jpg"]]
    while live.step(namer):
        pass
    assert [len(x) for x in namer.calls[1:]] == [2, 1]


def test_a_spares_record_shows_its_quick_price_before_the_full_one(tmp_path):
    app, c, _ = make(tmp_path)
    live = app.state.live
    live.spares.on = live.rough_first = True
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    first = {0: {**row("Rhythm", 1.0, check=True, why=["no title read"]), "artist": "Ry Cooder"}}
    p = Pricer(first, first)
    live.pricers = [p]
    still(c, job, 0, 5.0)
    while live.step(lambda j, b: []) or live.price_step(p):
        pass
    spare(c, job, 0, 5.5)
    live.confidence = None
    p.quick = {0: {**row("Get Rhythm", 4.0), "artist": "Ry Cooder"}}
    p.full = {0: {**row("Get Rhythm", 3.0), "artist": "Ry Cooder"}}
    assert live.step(spare_batches({0: ("Get Rhythm", None)})) and live.price_step(p)

    def shown():
        return [(r["title"], r["money"], r["seq"], r["t"])
                for r in c.get(f"/api/live/crates/{job}").json()["records"]]
    assert shown() == [("Get Rhythm", "~$4", 0, 5.0)]
    assert live.price_step(p) and shown() == [("Get Rhythm", "$3", 0, 5.0)]


def test_a_closed_crate_says_which_covers_showed_no_title(tmp_path, monkeypatch):
    rows = [{**RANKED[0], "t": 1.0}, {**RANKED[1], "t": 30.0, "check": True,
                                     "why": ["no title read"], "crop": "crop_0001_0030.0s.jpg"}]
    for on in (False, True):
        monkeypatch.setitem(CFG["web"], "untitled_line", on)
        app, c, _ = make(tmp_path / str(on))
        vid = c.post("/api/live/visits", json={"name": "Store"}).json()["id"]
        job = c.post("/api/live/crates", json={"visit": vid}).json()["id"]
        run = app.state.store.run_dir(job)
        run.mkdir(parents=True, exist_ok=True)
        (run / "ranked.json").write_text(json.dumps(rows))
        assert "untitled" not in c.get(f"/api/live/crates/{job}").json()  # still filming
        app.state.store.update(job, status="done")
        got = c.get(f"/api/live/crates/{job}").json()
        page = c.get(f"/visits/{vid}").text
        said = "1 cover never showed a title we could read"
        assert (said in page) == on and ("untitled" in got) == on
    assert got["untitled"]["line"] == said and got["untitled"]["covers"][0]["t"] == 30.0


def test_a_record_still_without_a_title_is_asked_for_its_next_view_only_after_the_last_is_read(tmp_path):
    app, c, _ = make(tmp_path)
    live = app.state.live
    live.spares.on, live.spares.most = True, 3
    assert c.get("/api/live/hello").json()["spares"] == 3
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    p = Pricer({}, {0: row("Got Rhythm", 1.0, check=True, why=["no title read"])})
    live.pricers = [p]
    still(c, job, 0, 1.0)
    while live.step(lambda j, b: []):
        pass
    while live.price_step(p):
        pass
    want = lambda: c.get(f"/api/live/crates/{job}").json().get("want", [])
    assert want() == [{"seq": 0, "why": "title not read"}]
    assert spare(c, job, 0, 1.2).json()["new"]
    assert want() == []  # the phone polls every 3 s: never asked again before this one is read

    def reads(title):
        def run(j, batch):
            preds = json.loads((batch / "predictions.json").read_text())
            for e in preds:
                if title and "b" in e["crop"][9:11]:
                    e.update(artist="Ry Cooder", title=title, master_id=77, method="vlm", score=100,
                             ocr_text=f"RY COODER {title}")
            (batch / "predictions_vlm.json").write_text(json.dumps(preds))
            return []
        return run
    live.confidence = None
    while live.step(reads("")):  # the first spare read nothing
        pass
    assert want() == [{"seq": 0, "why": "title not read"}]
    assert not spare(c, job, 0, 1.2).json()["new"]  # the same view again is taken once
    assert spare(c, job, 0, 1.6, alt=2).json()["new"] and want() == []
    assert spare(c, job, 0, 1.9, alt=4).status_code == 400  # past second_most
    p.full = {0: row("Get Rhythm", 4.0)}
    while live.step(reads("Get Rhythm")):
        pass
    while live.price_step(p):
        pass
    assert want() == []  # settled by its second view
    assert [r["title"] for r in c.get(f"/api/live/crates/{job}").json()["records"]] == ["Get Rhythm"]


def test_the_installed_app_sending_one_view_is_never_asked_again(tmp_path):
    app, c, _ = make(tmp_path)
    live = app.state.live
    live.spares.on = True  # second_most 1, as in config.toml today
    job = c.post("/api/live/crates", content=b"{}").json()["id"]
    p = Pricer({}, {0: row("Debut", 1.0, check=True, why=["no title read"])})
    live.pricers = [p]
    still(c, job, 0, 1.0)
    while live.step(lambda j, b: []):
        pass
    while live.price_step(p):
        pass
    assert spare(c, job, 0, 1.2).json()["new"]
    while live.step(spare_batches({})):
        pass
    assert "want" not in c.get(f"/api/live/crates/{job}").json()
    assert spare(c, job, 0, 1.6, alt=2).status_code == 400
