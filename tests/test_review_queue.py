"""The Review tab: one queue of records waiting for this person's verdict, offline."""
import json
import os
import re
import time

import pytest

pytest.importorskip("jwt")
from fastapi.testclient import TestClient

from test_accounts import ALICE, BOB, app_for
from test_web import DATA, upload

WORTH = {"value": 25.0, "tier": "gold", "trust": "ok", "price_for_sale": 12, "price_have": 400,
         "want": 90, "why": ["unsure match"]}


def crate(tmp_path, name="IMG_9.MOV"):
    app = app_for(tmp_path)
    c = TestClient(app, base_url="http://127.0.0.1:8790")
    job = upload(c, name=name, headers=ALICE)
    while app.state.worker.run_one():
        pass
    run = app.state.store.run_dir(job)
    recs = json.loads((run / "ranked.json").read_text())
    for i, r in enumerate(recs):
        r["t"], r["check"] = float(10 * i + 5), i == 0  # the first is unsure
    recs[0].update(WORTH)  # and worth asking about
    (run / "ranked.json").write_text(json.dumps(recs))
    return app, c, job, recs


def cards(page):
    return re.findall(r'class="rv(?: rv-blank)?" id="rv-[^"]+" data-job="([^"]+)" data-rkey="([^"]+)"', page)


def test_unsure_records_wait_and_leave_once_rated(tmp_path):
    _app, c, job, _recs = crate(tmp_path)
    page = c.get("/review", headers=ALICE).text
    assert cards(page) == [(job, "5.0")]          # only the unsure one
    assert ">1 to review<" in page and "if right</b>" in page
    assert 'href="/review"' in page and "Review, 1 waiting" in page   # the tab, with a count
    c.post(f"/jobs/{job}/rate", data={"rkey": "5.0", "verdict": "2"}, headers=ALICE)
    page = c.get("/review", headers=ALICE).text
    assert cards(page) == [] and "Nothing to review" in page and ">0 to review<" in page
    assert cards(c.get("/review?show=held", headers=ALICE).text) == [(job, "5.0")]  # Hold
    assert cards(c.get("/review?rated=1", headers=ALICE).text) == []   # held, not reviewed
    c.post(f"/jobs/{job}/rate", data={"rkey": "5.0", "verdict": "1"}, headers=ALICE)
    assert cards(c.get("/review", headers=ALICE).text) == []
    assert cards(c.get("/review?show=done", headers=ALICE).text) == [(job, "5.0")]


def test_unsure_answer_key_rows_join_after_the_apps_own(tmp_path):
    _app, c, job, recs = crate(tmp_path, name="IMG_77.MOV")
    if len(recs) < 2:
        pytest.skip("fixture has one record")
    keys = tmp_path / "eval" / "truth"
    keys.mkdir(parents=True)
    (keys / "IMG_77.csv").write_text("t_start,t_end,artist,title,confidence\n"
                                     "14.5,15.5,A,B,medium\n24.5,25.5,C,D,high\n")
    assert cards(c.get("/review", headers=ALICE).text) == [(job, "5.0")]
    assert cards(c.get("/review?show=rest", headers=ALICE).text) == [(job, "15.0")]


def test_visit_chip_filters_the_same_queue_and_people_are_kept_apart(tmp_path):
    app, c, job, _ = crate(tmp_path)
    c.get("/visits", headers=ALICE)  # files the loose video into a visit
    vid = app.state.store.db.execute("select visit from crates where job = ?",
                                     (job,)).fetchone()[0]
    r = c.get(f"/visits/{vid}/review", headers=ALICE, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/review?visit={vid}"
    assert f'href="/review?visit={vid}"' in c.get(f"/visits/{vid}", headers=ALICE).text
    assert cards(c.get(f"/review?visit={vid}", headers=ALICE).text) == [(job, "5.0")]
    assert cards(c.get("/review", headers=BOB).text) == []
    assert c.get(f"/review?visit={vid}", headers=BOB).status_code == 404
    assert c.get("/review/count", headers=BOB).json()["waiting"] == 0
    assert c.get("/review/count", headers=ALICE).json()["waiting"] == 1


def test_money_at_stake_comes_first_and_the_badge_counts_every_card(tmp_path):
    app, c, job, recs = crate(tmp_path, name="IMG_88.MOV")
    if len(recs) < 2:
        pytest.skip("fixture has one record")
    from crategoblin.web.push import TIERS
    top = app.state.flow.min_tier
    run = app.state.store.run_dir(job)
    for i, r in enumerate(recs):  # every one unsure; the later ones dearer
        r["check"], r["value"] = True, float(5 + 50 * i)
        r["tier"] = top if i else TIERS[0]
        r.update({k: v for k, v in WORTH.items() if k not in ("value", "tier")})
    (run / "ranked.json").write_text(json.dumps(recs))
    os.utime(run / "ranked.json", (time.time() + 5, time.time() + 5))  # past the page cache
    got = [k for _, k in cards(c.get("/review", headers=ALICE).text)]
    assert len(got) == len(recs) - 1                     # the $5 one is not asked about
    assert cards(c.get("/review?show=rest", headers=ALICE).text) == [(job, "5.0")]
    assert got == sorted(got, key=lambda k: -float(k))   # dearest (latest) first
    assert c.get("/review/count", headers=ALICE).json()["waiting"] == len(recs) - 1


def test_the_phone_app_and_the_tab_show_the_same_number(tmp_path):
    """GET /api/review/waiting: this person's cards only, down by one after an answer."""
    _app, c, job, _recs = crate(tmp_path)
    page = c.get("/review", headers=ALICE).text
    got = c.get("/api/review/waiting", headers=ALICE)
    n = len(cards(page))
    assert got.json() == {"waiting": n, "rest": 0} and "no-store" in got.headers["cache-control"]
    assert re.search(r'data-tab="review".*?class="badge[^>]*>(\d+)<', page, re.DOTALL).group(1) == str(n)
    rk = cards(page)[0][1]
    c.post(f"/jobs/{job}/rate", data={"rkey": rk, "verdict": "1"}, headers=ALICE)
    assert c.get("/api/review/waiting", headers=ALICE).json()["waiting"] == n - 1
    assert c.get("/api/review/waiting", headers=BOB).json() == {"waiting": 0, "rest": 0}
    assert c.get("/api/review/waiting", headers={}).status_code in (401, 403)


def test_same_record_and_not_a_record_leave_the_counts_and_can_be_undone(tmp_path):
    app, c, job, recs = crate(tmp_path)
    if len(recs) < 2:
        pytest.skip("fixture has one record")
    flow, owner = app.state.flow, app.state.store.get(job).owner
    n = len(flow.fixed(owner, app.state.store.get(job), flow.ranked(app.state.store.get(job))))
    c.post(f"/jobs/{job}/rate", data={"rkey": "5.0", "verdict": "-1"}, headers=ALICE)
    assert c.post(f"/jobs/{job}/mark", data={"rkey": "5.0", "name": "row", "value": "none"},
                  headers=ALICE).status_code == 200
    j = app.state.store.get(job)
    assert len(flow.fixed(owner, j, flow.ranked(j))) == n - 1
    done = c.get("/review?show=done", headers=ALICE).text
    assert cards(done) == [(job, "5.0")] and "not a record (left out of the counts)" in done
    c.post(f"/jobs/{job}/mark", data={"rkey": "5.0", "name": "row", "value": ""}, headers=ALICE)
    assert len(flow.fixed(owner, j, flow.ranked(j))) == n
    assert c.post(f"/jobs/{job}/mark", data={"rkey": "5.0", "name": "row", "value": "x"},
                  headers=ALICE).status_code == 400


def test_an_old_cant_tell_answer_reads_as_unanswered():
    from crategoblin.web import upside
    r = {"check_pressing": True, "editions": [{"id": 1, "name": "a", "choice": "A 1"}]}
    upside.rule([r], {"5.0": "hold"}, lambda x: "5.0", None)
    assert not r.get("held") and r["check_pressing"]
    upside.rule([r], {"5.0": "held"}, lambda x: "5.0", None)
    assert r["held"] and r["check_pressing"]
    assert [v for v, _ in upside.choices(r)] == ["1", "held"]


def test_all_records_lists_the_sure_ones_too(tmp_path):
    """Review queues only unsure records; "All records" shows a visit's every record."""
    app, c, job, _ = crate(tmp_path)
    c.get("/visits", headers=ALICE)  # files the loose video into a visit
    vid = app.state.store.db.execute("select visit from crates where job = ?",
                                     (job,)).fetchone()[0]
    waiting = cards(c.get(f"/review?visit={vid}", headers=ALICE).text)
    every = cards(c.get(f"/review?visit={vid}&show=all", headers=ALICE).text)
    assert set(waiting) < set(every)
    assert every == sorted(every, key=lambda x: float(x[1]))  # in video order
    r = c.get("/review?show=all", headers=ALICE, follow_redirects=False)  # the newest visit
    assert r.status_code == 303 and r.headers["location"] == f"/review?visit={vid}&show=all"
    assert c.get(f"/review?visit={vid}&show=all", headers=BOB).status_code == 404


def test_records_without_a_name_have_their_own_list(tmp_path):
    _app, c, job, recs = crate(tmp_path)
    f = _app.state.store.run_dir(job) / "ranked.json"
    assert "Everything else" not in c.get("/review", headers=ALICE).text  # none: no button
    blank = {**recs[0], "t": 7.0, "artist": "", "title": "", "kind": "read", "id": "t70",
             "check": True, "why": ["seen, not named"], "value": None, "tier": ""}
    f.write_text(json.dumps([*recs, {**blank, "t": 9.0, "id": "t90"}, blank]))
    os.utime(f, (time.time() + 5,) * 2)
    page = c.get("/review", headers=ALICE).text
    assert "Everything else (2)" in page and len(cards(page)) == 1
    page = c.get("/review?show=unnamed", headers=ALICE).text
    assert cards(page) == [(job, "7.0"), (job, "9.0")]  # in video order
    assert page.count('class="rv rv-blank"') == 2 and "if right" not in page and "Name it" in page
    c.post(f"/jobs/{job}/rate", data={"rkey": "7.0", "verdict": "2"}, headers=ALICE)
    assert cards(c.get("/review?show=unnamed", headers=ALICE).text) == [(job, "9.0")]


def test_a_guess_is_asked_about_first_and_saves_nothing_by_itself(tmp_path):
    app, c, job, recs = crate(tmp_path)
    f = app.state.store.run_dir(job) / "ranked.json"
    blank = {**recs[0], "artist": "", "title": "", "kind": "read", "check": True, "value": None, "tier": ""}
    f.write_text(json.dumps([
        {**blank, "t": 7.0, "id": "t70", "why": ["seen, not named"]},
        {**blank, "t": 9.0, "id": "t90", "why": ["seen, not named", "may say: Her – First One"]}]))
    os.utime(f, (time.time() + 5,) * 2)
    page = c.get("/review?show=unnamed", headers=ALICE).text
    assert cards(page) == [(job, "9.0"), (job, "7.0")]  # the one with a guess first
    assert page.count('class="rv-isit"') == 1
    for word in (">Not a record<", ">Hold<", ">Same as before<", ">Same as after<"):
        n = page.count(word)
        assert n == (2 if word in (">Not a record<", ">Hold<") else 1), word
    assert c.get(f"/jobs/{job}/isit?artist=Nobody&title=zzqx", headers=ALICE).json() == {}
    assert not app.state.store.reviewed(app.state.store.get(job).owner, job)


def test_an_unknown_cover_is_not_kept_when_undone(tmp_path):
    app, c, job, recs = crate(tmp_path)
    f = app.state.store.run_dir(job) / "ranked.json"
    f.write_text(json.dumps([{**recs[0], "t": 7.0, "artist": "", "title": "", "kind": "read", "id": "t70"}]))
    os.utime(f, (time.time() + 5,) * 2)

    def known():
        return app.state.store.db.execute("select id from unknown where deleted_at is null").fetchall()
    c.post(f"/jobs/{job}/unknown", data={"t": "7.0"}, headers=ALICE)
    assert len(known()) == 1
    assert c.post(f"/jobs/{job}/unknown", data={"t": "7.0", "remove": "1"}, headers=ALICE).json() == {"removed": True}
    assert known() == []


def test_an_unnamed_card_shows_what_it_stood_between_and_discard_is_its_own_state(tmp_path):
    app, c, job, recs = crate(tmp_path)
    f = app.state.store.run_dir(job) / "ranked.json"
    blank = {"artist": "", "title": "", "kind": "read", "check": True, "why": ["seen, not named"]}
    f.write_text(json.dumps([
        {**recs[0], "t": 5.0, "title": "First One", "artist": "Her", "check": False},
        {**recs[0], **blank, "t": 8.0, "id": "t80"}, {**recs[0], **blank, "t": 9.0, "id": "t90"},
        {**recs[0], "t": 12.0, "id": "99", "title": "Last One", "artist": "Him", "check": True}]))
    os.utime(f, (time.time() + 5,) * 2)

    def sides(t, show="unnamed"):
        page = c.get(f"/review?show={show}", headers=ALICE).text
        card = page.split(f'data-rkey="{t}"', 1)[1].split("</section>")[0]
        return [re.sub(r"<[^>]+>|\s+", " ", x).split() for x in
                re.findall(r'class="rv-side[ "](.*?)</(?:a|p)>', card, re.DOTALL)], card
    (before, after), card = sides("8.0")
    assert ["Before", "0:05", "First", "One", "Her"] == [w for w in before if w in "Before 0:05 First One Her"]
    assert "Not named yet" in " ".join(after) and "0:09" in after
    assert 'data-row="none">Not a record<' in card and 'data-act="none"' not in card
    assert f'data-sheet-open="/jobs/{job}/sheet?t=5.0"' in card
    (_, after), _ = sides("9.0")
    assert "Last One" in " ".join(after) and "unsure" in after
    say = lambda v: c.post(f"/jobs/{job}/mark", data={"rkey": "9.0", "name": "row", "value": v},
                           headers=ALICE).status_code
    flow, j = app.state.flow, app.state.store.get(job)
    n = len(flow.fixed(j.owner, j, flow.ranked(j)))
    for v in ("discard", "after", "repeat"):
        assert say(v) == 200
        assert cards(c.get("/review?show=unnamed", headers=ALICE).text) == [(job, "8.0")]
        assert (job, "9.0") in cards(c.get("/review?show=done", headers=ALICE).text)
        assert len(flow.fixed(j.owner, j, flow.ranked(j))) == n - 1
        assert "Last One" in " ".join(sides("8.0")[0][1])  # the next real one
    say("discard")
    assert ">Put it back<" in sides("9.0", "done")[1] and "You discarded" in sides("9.0", "done")[1]
    assert say("") == 200 and len(cards(c.get("/review?show=unnamed", headers=ALICE).text)) == 2


def test_a_record_marked_wrong_drops_the_old_price_and_goes_by_the_owners_name(tmp_path):
    app, c, job, recs = crate(tmp_path)
    f = app.state.store.run_dir(job) / "ranked.json"
    f.write_text(json.dumps([
        {**recs[0], "t": 5.0, "title": "The Moon", "artist": "Les", "value": 21.49, "check": True},
        {**recs[0], "t": 6.0, "id": "99", "title": "Next", "artist": "Him", "check": True}]))
    os.utime(f, (time.time() + 5,) * 2)

    def card(t, show):
        page = c.get(f"/review?show={show}", headers=ALICE).text
        return page.split(f'data-rkey="{t}"', 1)[1].split("</section>")[0]
    assert "$21" in card("5.0", "all")
    c.post(f"/jobs/{job}/rate", data={"rkey": "5.0", "verdict": "-1", "correction": "Georges - Tango"},
           headers=ALICE)
    got = card("5.0", "done")
    assert "$" not in got and "Georges - Tango<span>The app said: The Moon" in got
    near = card("6.0", "all")
    assert "Georges - Tango" in near and "The Moon" not in near


def test_the_sheet_calls_a_star_a_star(tmp_path):
    app, c, job, recs = crate(tmp_path)
    run = app.state.store.run_dir(job)
    r = {**recs[0], "t": 5.0, "check": False}
    (run / "ranked.json").write_text(json.dumps([r]))
    (run / "gems.json").write_text(json.dumps({f"{r['kind']}-{r['id']}": {
        "gem": True, "gem_type": "star", "gem_why": "Barry Gibb produced it", "gem_who": []}}))
    os.utime(run / "ranked.json", (time.time() + 5,) * 2)
    app.state.flow.gem_types = {"star": {"key": "star", "name": "Star"}}
    assert "Star: Barry Gibb produced it" in c.get(f"/jobs/{job}/sheet?t=5.0", headers=ALICE).text


def test_pressing_questions_come_last_and_a_repeat_is_one_tap(tmp_path):
    app, c, job, recs = crate(tmp_path)
    f = app.state.store.run_dir(job) / "ranked.json"
    base = {**recs[0], "trust": "high", "price_for_sale": 12, "why": []}
    up = {"editions": [{"id": "1", "name": "original", "role": "up", "value": 90.0, "year": 1970},
                       {"id": "2", "name": "reissue", "role": "common", "value": 5.0, "year": 1980}],
          "check_pressing": True, "value_upside": 90.0, "upside_id": "1", "upside_year": 1970}
    f.write_text(json.dumps([{**base, "t": 5.0, "check": False, "value": 5.0, **up},
                             {**base, "t": 7.0, "id": "77", "check": True, "value": 30.0, "why": ["unsure match"]}]))
    os.utime(f, (time.time() + 5,) * 2)
    page = c.get("/review", headers=ALICE).text
    assert cards(page) == [(job, "7.0"), (job, "5.0")]     # $90 at stake, yet asked last
    direct = page.split('class="rv-btns')[0]               # before any Wrong
    assert '<button type="button" class="rv-as" data-row="repeat">Same record as' in direct
    assert 'data-n="2"' in page                            # the badge counts from this number


def test_review_asks_only_what_could_change_a_buy(tmp_path):
    """pmg, 2026-12-15: a few hundred records to review by hand "kind of blew up my app"."""
    app, c, job, recs = crate(tmp_path)
    f = app.state.store.run_dir(job) / "ranked.json"
    r = {**recs[0], **WORTH, "check": True}
    rows = [{**r, "t": 1.0, "id": "1"},                                   # $25 if right
            {**r, "t": 2.0, "id": "2", "value": 4.0, "tier": "bronze"},   # small money
            {**r, "t": 3.0, "id": "3", "value": None, "tier": ""},        # no price
            {**r, "t": 4.0, "id": "4", "value": 4.0, "tier": "bronze", "quest": True},  # want list
            {**r, "t": 5.0, "id": "5", "value": 50.0, "price_for_sale": 1,
             "why": ["price from one listing"]},                          # the name is not in doubt
            {**r, "t": 6.0, "id": "t60", "kind": "read", "artist": "", "title": "", "value": None}]
    f.write_text(json.dumps(rows))
    os.utime(f, (time.time() + 5,) * 2)
    assert {k for _, k in cards(c.get("/review", headers=ALICE).text)} == {"1.0", "4.0"}
    rest = [k for _, k in cards(c.get("/review?show=rest", headers=ALICE).text)]
    assert {"2.0", "3.0", "6.0"} <= set(rest) and rest[-1] == "6.0"  # kept, never homework
    got = c.get("/api/review/waiting", headers=ALICE).json()
    assert got == {"waiting": 2, "rest": len(rest)}
    # every record stays on its visit
    vid = app.state.store.db.execute("select visit from crates where job = ?", (job,)).fetchone()[0]
    page = c.get(f"/visits/{vid}", headers=ALICE).text
    assert "2 to review" in page and f"{len(rest)} unsure or not named" in page
    assert len(cards(c.get(f"/review?visit={vid}&show=all", headers=ALICE).text)) == len(rows)


def test_older_visits_are_listed_apart_and_not_counted(tmp_path):
    app, c, job, _ = crate(tmp_path)
    c.get("/visits", headers=ALICE)
    db, old = app.state.store.db, "0123456789ab"
    vid = db.execute("select visit from crates where job = ?", (job,)).fetchone()[0]
    c.post(f"/visits/{vid}/end", headers=ALICE)
    second = upload(c, data=DATA + b"2", name="IMG_10.MOV", chunks=(4, 99), headers=ALICE)
    while app.state.worker.run_one():
        pass
    c.get("/visits", headers=ALICE)
    with db:
        cols = [x[1] for x in db.execute("pragma table_info(visits)")]
        row = dict(zip(cols, db.execute("select * from visits where id = ?", (vid,)).fetchone(), strict=True))
        row.update(id=old, started=row["started"] - 9e5, ended=row["started"] - 8e5, name="Old shop")
        db.execute(f"insert into visits ({','.join(cols)}) values ({','.join('?' * len(cols))})",
                   [row[k] for k in cols])
        db.execute("update crates set visit = ? where job = ?", (old, job))
        db.execute("update crates set visit = ? where job = ?", (vid, second))
    app.state.flow._waiting.clear()  # the rows above were moved behind its back
    page = c.get("/review", headers=ALICE).text
    assert job not in [j for j, _ in cards(page)]
    older = page[page.index("Older visits"):]
    assert f'href="/review?visit={old}"' in older and "Old shop" in older and "1 to review" in older
    n = c.get("/api/review/waiting", headers=ALICE).json()["waiting"]
    assert f">{n} to review<" in page and " data-counted" in page
    page = c.get(f"/review?visit={old}", headers=ALICE).text
    assert cards(page) == [(job, "5.0")] and " data-counted" not in page


def test_a_price_from_an_entry_hardly_anyone_owns_is_thin():
    from crategoblin.web import market
    r = {"value": 1042.58, "price_for_sale": 4, "price_have": 1, "want": 3, "trust": "ok"}
    assert market.thin(r, 1, 5) and not market.thin(r, 1)
    assert not market.thin({**r, "price_have": 11, "want": 13}, 1, 5)
    assert not market.thin({**r, "want": 40}, 1, 5)           # rare, and sought: a real price
    assert not market.thin({**r, "price_have": None}, 1, 5)   # not known is not few


def test_six_at_a_time_offers_only_names_the_model_agreed_with(tmp_path):
    from crategoblin.identify import likely

    app, c, job, recs = crate(tmp_path)
    run = app.state.store.run_dir(job)
    r = {**recs[0], "check": True, "why": ["artist differs"], "artist": "Dion", "title": "Doo-Wop",
         "kind": "master", "value": 4.0}
    rows = [{**r, "t": 1.0, "id": "1"}, {**r, "t": 2.0, "id": "2"}, {**r, "t": 3.0, "id": "3"}]
    (run / "ranked.json").write_text(json.dumps(rows))
    assert "show=six" not in c.get("/review", headers=ALICE).text  # nothing to offer, no way in
    (run / likely.FILE).write_text(json.dumps({
        "1.0": {"kind": "master", "id": "1", "yes": True},
        "2.0": {"kind": "master", "id": "2", "yes": False},
        "3.0": {"kind": "master", "id": "99", "yes": True}}))  # about another match
    assert "Six at a time (1)" in c.get("/review", headers=ALICE).text
    page = c.get("/review?show=six", headers=ALICE).text
    assert cards(page) == [(job, "1.0")] and page.count('class="six-one"') == 1
    c.post(f"/jobs/{job}/rate", headers=ALICE, data={"rkey": "1.0", "verdict": "1"})
    assert cards(c.get("/review?show=six", headers=ALICE).text) == []


def test_a_name_read_but_not_found_is_asked_about_on_its_card_and_its_sheet(tmp_path):
    app, c, job, recs = crate(tmp_path)
    f = app.state.store.run_dir(job) / "ranked.json"
    read = {**recs[0], "artist": "Doris Day", "title": "Christmas Album", "kind": "read", "id": "t70", "t": 7.0,
            "check": True, "why": ["not found on Discogs"], "value": None, "tier": ""}
    f.write_text(json.dumps([read, {**recs[0], "t": 9.0}]))
    os.utime(f, (time.time() + 5,) * 2)
    page = c.get("/review?show=rest", headers=ALICE).text + c.get("/review", headers=ALICE).text
    assert page.count('class="rv-isit" data-artist="Doris Day" data-title="Christmas Album"') == 1
    sheet = f"/jobs/{job}/sheet?t="
    assert 'data-title="Christmas Album"' in c.get(sheet + "7.0", headers=ALICE).text
    assert "sh-isit" not in c.get(sheet + "9.0", headers=ALICE).text  # found on Discogs: not asked
    c.post(f"/jobs/{job}/rate", data={"rkey": "7.0", "verdict": "2"}, headers=ALICE)
    assert "sh-isit" not in c.get(sheet + "7.0", headers=ALICE).text  # ruled on: not asked again


def test_every_card_and_sheet_has_not_a_record_in_one_tap(tmp_path):
    """pmg, 2026-12-17: the back of the crate came up as "Ruth Brown" with only Right, Wrong
    and Hold. Named, unsure or not, every card and the sheet offer Not a record directly."""
    app, c, job, recs = crate(tmp_path)
    f = app.state.store.run_dir(job) / "ranked.json"
    f.write_text(json.dumps([
        {**recs[0], "t": 5.0, "title": "Ruth Brown", "artist": "Ruth Brown", "check": True,
         "why": ["no title read", "name only", "unsure match"]},
        {**recs[0], "t": 8.0, "id": "t80", "artist": "", "title": "", "kind": "read",
         "check": True, "why": ["seen, not named"]}]))
    os.utime(f, (time.time() + 5,) * 2)
    for show in ("", "?show=rest", "?show=unnamed", "?show=all"):
        page = c.get(f"/review{show}", headers=ALICE).text
        for part in page.split('<section class="rv')[1:]:
            card = part.split("</section>")[0]
            assert 'class="rv-out" data-row="none">Not a record<' in card, (show, card[:200])
    sheet = c.get(f"/jobs/{job}/sheet?t=5.0", headers=ALICE).text
    assert 'name="value" value="none"' in sheet and ">Not a record<" in sheet
    assert c.post(f"/jobs/{job}/mark", data={"rkey": "5.0", "name": "row", "value": "none"},
                  headers=ALICE).json() == {"name": "row", "value": "none"}
    page = c.get("/review?show=done", headers=ALICE).text
    assert "You said: not a record" in page and ">Put it back<" in page
