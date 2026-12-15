"""Records the owner added to a crate (identify/added.py)."""
import json

from crategoblin.identify import added
from crategoblin.price import rank


def _job(tmp_path, items):
    run = tmp_path / "job" / "run"
    run.mkdir(parents=True)
    (run.parent / added.NAME).write_text(json.dumps(items))
    (run / "predictions.json").write_text(json.dumps([{"t": 34.0, "crop": "a.jpg"}]))
    return run


BELOVED = {"t": 34.5, "artist": "Various", "title": "25 Most Beloved Melodies",
           "master_id": "449810"}


def test_an_added_record_is_its_own_row_and_counted_once(tmp_path):
    run = _job(tmp_path, [BELOVED])
    kost = {"t": 34.9, "t_start": 33.5, "t_end": 34.2, "master_id": "321446", "title": "Wonderland"}
    again = {"t": 35.1, "master_id": "449810", "title": "25 Most Beloved Melodies"}  # found later
    got = added.apply(run, [kost, again])
    assert [(e["t"], e["master_id"]) for e in got] == [(34.5, "449810"), (34.9, "321446")]
    assert added.apply(run, got) == got  # a second pass adds nothing
    segs = json.loads((run / "predictions.json").read_text())
    assert [s["crop"] for s in segs] == ["a.jpg", "crop_added_0034.5s.jpg"]


def test_no_added_file_changes_nothing(tmp_path):
    preds = [{"t": 1.0, "title": "x"}]
    assert added.apply(tmp_path, preds) is preds


def test_an_added_record_is_sure_and_one_without_an_entry_stays_listed(tmp_path):
    ep = {"t": 7.5, "artist": "Luis Oliveira", "title": "Latin Dance Set", "why": "part to confirm"}
    got = added.apply(_job(tmp_path, [BELOVED, ep]), [])
    from crategoblin import config
    named = rank.records(got, config.load()["confidence"])
    assert [(p.id, p.conf, p.why) for p in named] == [("449810", 1.0, [])]
    rows = rank.read_rows(got, named, {"enabled": True})
    assert [(p.kind, p.title, p.value, p.why) for p in rows] == [
        ("read", "Latin Dance Set", None, ["part to confirm"])]


def test_who_added_a_record(tmp_path):
    (tmp_path / "run").mkdir()
    assert added.who(tmp_path / "run", "27.9") == ""
    (tmp_path / "added.json").write_text('[{"t": 27.9, "by": "build"}, {"t": 7.5, "by": "pmg"}]')
    assert added.who(tmp_path / "run", "27.9") == "build"
    assert added.who(tmp_path / "run", "7.5") == "pmg"
    assert added.who(tmp_path / "run", "9.0") == ""
