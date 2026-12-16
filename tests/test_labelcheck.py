"""Which pressing a 45 is, by its label beside each entry's own (identify/labelcheck.py)."""
import json
import sqlite3

import pytest

from crategoblin.identify import labelcheck as lc
from crategoblin.identify.labelcheck import Look

TEXT = "PURPLE NOTE | 45-1001 | Harbor Lights | The Example Four"


def look(i, n, **k):
    return Look(i, **{"points": n, "spread": 0.6, "pic": f"{i}-0.jpg", "pics": 1, "side": 0.8, **k})


def pick(text, looks, own_side=True):
    why, best = lc.first_look(text, looks, {})
    return why or lc.settled(best, own_side, text, looks, {}) or best.id


def test_only_a_label_clearly_ahead_is_picked():
    assert pick(TEXT, [look("1", 200), look("2", 40)]) == "1"
    assert pick(TEXT, [look("1", 50), look("2", 5)]) == "the label is not clear enough"
    assert pick(TEXT, [look("1", 200), look("2", 150)]) == "two labels look alike"
    assert pick(TEXT, [look("1", 200), look("2", 0, pics=0)]) == "one has no picture"
    assert pick(TEXT, [look("1", 200), look("2", 20, side=0.1)]) == "one shows only its other side"
    assert pick(TEXT, [look("1", 200, side=0.1), look("2", 0)]) == "only the other side is pictured"
    assert pick(TEXT, [look("1", 200), look("2", 40)], own_side=False) == "the side was not read"


def test_entries_whose_own_pictures_look_alike_stay_open():
    assert pick(TEXT, [look("1", 200), look("2", 40, own=140)]) == "two labels look alike"
    assert pick(TEXT, [look("1", 200), look("2", 5, own=20, other_side=True)]
                ) == "one shows only its other side"


def test_a_promo_needs_its_words_and_its_words_need_a_promo():
    both = [look("promo", 300, promo=True), look("shop", 90)]
    assert pick(TEXT, both) == "shop"
    assert pick(TEXT + " | NOT FOR SALE", both) == "promo"
    assert pick(TEXT, both[:1]).startswith("only promos")


@pytest.fixture
def crate(tmp_path):
    run = tmp_path / "jobs" / "j1" / "run"
    run.mkdir(parents=True)
    rows = [{"t": t, "crop": f"{i}.jpg", "kind": "release", "id": "1", "artist": "The Example Four",
             "title": "Harbor Lights", "text": TEXT, "check": False, "value": 4.0, "tier": "bronze",
             "store_price": 1.0} for i, t in enumerate((3.0, 9.0))]
    (run / "ranked.json").write_text(json.dumps(rows))
    (run / "predictions_vlm.json").write_text(json.dumps(
        [{"crop": r["crop"], "t": r["t"], "artist": r["artist"], "title": r["title"],
          "release_id": 1} for r in rows]))
    for r in rows:
        (run / r["crop"]).write_bytes(b"x")
    db = sqlite3.connect(tmp_path / "jobs.db")
    db.execute("create table ratings (job, rkey, verdict)")
    db.execute("insert into ratings values ('j1', '9.0', 1)")
    db.commit()
    return run


class Labels:
    def release(self, rid):
        return {"labels": [{"name": "Purple Note", "catno": "45-1001"}], "country": "US",
                "year": 1961, "formats": [{"descriptions": ['7"', "45 RPM"]}]}


def test_the_pressing_changes_but_never_on_a_row_the_owner_ruled_on(crate, monkeypatch):
    looks = [look("2", 200), look("1", 20)]
    monkeypatch.setattr(lc, "entries", lambda *a: (["1", "2"], True))
    monkeypatch.setattr(lc, "compare", lambda *a: ("", looks[0], looks))
    changed = lc.run(crate, None, Labels(), {}, log=lambda s: None)
    assert [(e["row"], e["release_id"], e["master_id"]) for e in changed] == [("3.0", 2, None)]
    priced = [{"kind": "release", "id": "2", "title": "Harbor Lights", "artist": "The Example Four",
               "t": 0.0, "crop": "x", "check": False, "value": 9.0, "tier": "silver"}]
    assert lc.put_back(crate, priced, changed) == 1
    rows = {r["t"]: r for r in json.loads((crate / "ranked.json").read_text())}
    assert (rows[3.0]["id"], rows[3.0]["value"], rows[3.0]["store_price"]) == ("2", 9.0, 1.0)
    assert (rows[9.0]["id"], rows[9.0]["value"]) == ("1", 4.0)
    shown = {r["t"]: r for r in lc.annotate(crate, list(rows.values()))}
    assert shown[3.0]["label_match"] == {"id": "2", "of": 2,
                                         "line": "Purple Note 45-1001 · US 1961"}
    assert "label_match" not in shown[9.0]
    assert "label_match" not in lc.annotate(crate, [{**priced[0], "t": 3.0, "id": "7"}])[0]  # renamed since


def test_an_open_row_lists_its_entries_and_stays(crate, monkeypatch):
    looks = [look("1", 200), look("2", 180)]
    monkeypatch.setattr(lc, "entries", lambda *a: (["1", "2"], True))
    monkeypatch.setattr(lc, "compare", lambda *a: ("two labels look alike", None, looks))
    assert lc.run(crate, None, Labels(), {}, log=lambda s: None) == []
    rows = lc.annotate(crate, json.loads((crate / "ranked.json").read_text()))
    said = next(r for r in rows if r["t"] == 3.0)["label_match"]
    assert said["why"] == "two labels look alike" and [e["id"] for e in said["entries"]] == ["1", "2"]
    plain = lc.annotate(crate, json.loads((crate / "ranked.json").read_text()), on=False)
    assert not any("label_match" in r for r in plain)
