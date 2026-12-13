"""Want-list finds: the owner's Discogs want list and collection, read-only (recorded)."""
import json
from pathlib import Path

from crategoblin.price import quest
from crategoblin.price.rank import Priced
from crategoblin.web.flow import badge, is_find
from crategoblin.web.push import alert_for

REC = json.loads((Path(__file__).parent / "fixtures" / "discogs_wants.json").read_text())


class Replay:
    """Answers GETs from the recording; anything else is an error (no writes, no network)."""

    def __init__(self):
        self.asked = []

    def get(self, path, params=None, max_age_days=None):
        self.asked.append((path, max_age_days))
        return REC[f"{path}?page={params['page']}"]


def lists():
    c = Replay()
    got = quest.load(c, "user", {"refresh_hours": 12, "owned": True})
    assert all(age == 0.5 for _, age in c.asked)            # [quest] refresh_hours
    assert [p for p, _ in c.asked].count("/users/user/wants") == 2   # both pages
    return got


def priced(kind, id_, master="", pressings=()):
    p = Priced(t=1.0, artist="A", title="T", kind=kind, id=str(id_), master_of=str(master))
    p.pressing_ids = list(map(str, pressings))
    return p


def test_the_lists_are_read_page_by_page():
    w = lists()
    assert w.want_masters == {"100", "300"} and w.want_releases == {"1001", "5001", "3003"}
    assert w.own_masters == {"200"} and w.wants == 5


def test_matches_by_pressing_and_by_album():
    w = lists()
    cases = [
        (priced("master", 100), "album on want list"),           # a pressing of it is wanted
        (priced("master", 100, pressings=[1001]), "this pressing"),   # settled: that one
        (priced("master", 100, pressings=[1009]), "album on want list"),
        (priced("release", 5001), "this pressing"),               # a single named off its label
        (priced("release", 7777, master=300), "album on want list"),
        (priced("master", 400), ""),
    ]
    for p, want in cases:
        quest.mark(p, w)
        assert (p.quest, p.quest_match) == (bool(want), want), (p.kind, p.id)
    p = priced("master", 200)
    quest.mark(p, w)
    assert not p.quest and p.owned == "another pressing of this album"
    p = priced("release", 2002, master=200)
    quest.mark(p, w)
    assert p.owned == "this pressing"


def test_want_list_beats_flip_and_unsure_names_never_alert():
    sure = {"title": "T", "artist": "A", "value": 30, "tier": "black", "quest": True, "flip": True}
    assert badge(sure) == "WANT LIST" and is_find(sure, "gold")
    unsure = {**sure, "check": True, "name_read": None}
    read = {**sure, "check": True, "name_read": True}
    assert not is_find(unsure, "gold") and is_find(read, "gold")
    assert alert_for([unsure], "gold", "Crate 1") is None
    assert "WANT LIST" in alert_for([read], "gold", "Crate 1")["body"]
    assert alert_for([{**sure, "quest": False, "tier": "black"}], "gold", "Crate 1") is None


def test_results_show_one_badge_and_the_want_and_owned_lines(tmp_path):
    from test_ratings import done_job

    app, c, job, recs = done_job(tmp_path)
    recs[0].update(quest=True, quest_match="this pressing", flip=True, owned="")
    recs[1].update(owned="another pressing of this album")
    (app.state.store.run_dir(job) / "ranked.json").write_text(json.dumps(recs))
    page = c.get(f"/jobs/{job}/results").text
    assert page.count(">WANT LIST<") == 1 and "this pressing · also a FLIP" in page
    assert "In your collection" in page and "another pressing of this album" in page
