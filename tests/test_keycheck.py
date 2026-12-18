from crategoblin.web import keycheck as K


def test_a_row_agrees_by_name_join_or_a_plain_wrong():
    key = K.words("Not Of This World")
    assert K.agrees({"t": 86.4, "title": "Not Of This World"}, key, {}, {})
    assert not K.agrees({"t": 87.9, "title": "Zoll"}, key, {}, {})
    assert K.agrees({"t": 87.9, "title": "Zoll"}, key, {"87.9": "repeat"}, {})
    assert K.agrees({"t": 87.9, "title": "Zoll"}, key, {}, {"87.9": {"verdict": -1}})
    assert not K.agrees({"t": 87.9, "title": "Zoll"}, key, {},
                        {"87.9": {"verdict": -1, "correction": "Ultra - Zoll"}})
    # a one-word title read as the act's name
    assert K.agrees({"t": 2.1, "artist": "Richard Wagner", "title": "Ride Of The Valkyries"},
                    K.words("Wagner"), {}, {})


def test_wrong_then_a_pressing_of_the_same_album_counts_as_shown():
    """pmg, 2026-12-18, IMG_5962 1:07: Wrong on The Twist, then its own release picked."""
    from crategoblin.web.answers import _shown
    assert _shown({"corrected": "Robby Robber - The Twist", "confirmed": True}, -1)
    assert not _shown({"title": "The Twist"}, -1)


def test_the_pressing_shown_is_the_marked_the_picked_or_its_own():
    r = {"t": 9.8, "kind": "release", "id": 5913606}
    assert K.pressing(r, {}, {}) == "5913606"
    assert K.pressing(r, {"9.8": "111"}, {}) == "111"
    assert K.pressing({"t": 9.8, "kind": "master", "id": 1}, {}, {"9.8": {"pick": "r222"}}) == "222"
    assert K.pressing({"t": 9.8, "kind": "master", "id": 1}, {}, {}) == ""


def test_a_reading_saved_as_the_name_shows_with_no_price(tmp_path):
    """"It's <what was read>, not on Discogs" (pmg 2026-12-18): Wrong with that name, no pick."""
    import json
    import os
    import time

    from crategoblin.web import answers
    from test_accounts import ALICE
    from test_review_queue import crate
    app, c, job, recs = crate(tmp_path)
    f = app.state.store.run_dir(job) / "ranked.json"
    f.write_text(json.dumps([{**recs[0], "t": 7.0, "artist": "", "title": "", "kind": "read",
                              "id": "t70", "check": True, "value": None, "tier": "",
                              "why": ["seen, not named", "may say: Joe E. Parks – Songs"]}]))
    os.utime(f, (time.time() + 5,) * 2)
    h = {**ALICE, "Content-Type": "application/x-www-form-urlencoded"}
    assert c.post(f"/jobs/{job}/rate", content="rkey=7.0&verdict=-1&correction=Joe%20E.%20Parks%20-%20Songs",
                  headers=h).status_code == 200
    flow = app.state.flow
    owner = next(iter(flow.store.db.execute("select owner from jobs where id = ?", (job,))))[0]
    n, bad, _ = answers.check(flow, owner)
    assert n >= 1 and bad == []
    assert "Joe E. Parks" in c.get(f"/jobs/{job}/results", headers=ALICE).text
