"""The shop's bin divider as a crate's name (identify/bins.py)."""
import json

import pytest

from crategoblin import config
from crategoblin.identify import bins
from crategoblin.web.store import Store
from crategoblin.web.visits import Visits

CFG = config.load()["bins"]


def pic(*tabs, cover="GREATEST HITS"):
    """One picture's lines: tabs from the far one to the near one, then the cover's print."""
    lines = [{"text": t, "conf": 0.95, "box": [0.6, 0.1 + 0.1 * i, 0.9, 0.15 + 0.1 * i]}
             for i, t in enumerate(tabs)]
    return [*lines, {"text": cover, "conf": 0.95, "box": [0.2, 0.7, 0.8, 0.8]}]


@pytest.mark.parametrize("text, name", [
    ("ROCK G-M", "Rock G-M"), ("ROCK A-F.", "Rock A-F"), ("R·B/SOUL", "R&B/Soul"),
    ("Claceical", "Classical"), ("MISC.", "Misc"), ("CHRISTIAM", "Christian"), ("CHRISTMAS", "Christmas"), ("ROCKET", ""), ("ROCK M-G", ""), ("", "")])
def test_a_tab_reads_as_its_section(text, name):
    assert bins.section(text, CFG) == name


def test_a_crate_is_called_after_the_tab_most_pictures_show():
    assert bins.crate([pic("ROCK G-M")] * 6 + [pic("ROCK")] * 2 + [pic("ROCK G-N"), pic()], CFG) == "Rock G-M"
    assert bins.crate([pic("ROCK G-M")] * 4 + [pic()] * 6, CFG) == ""                   # too few show it
    assert bins.crate([pic("MISC", "COUNTRY")] * 5 + [pic("MISC")] * 5, CFG) == ""      # two sections
    assert bins.crate([pic(cover="JAZZ")] * 9, CFG) == ""                               # on the covers


def test_a_typed_name_wins_over_the_divider(tmp_path):
    store = Store(tmp_path)
    visits = Visits(store, 0)
    job = store.create("crate.mov", "a@x")
    vid = visits.start("a@x").id
    visits.add(job.id, vid)
    run = store.run_dir(job.id)
    run.mkdir(parents=True, exist_ok=True)
    assert visits.crates(vid)[0].label == ""
    # a live crate's text is kept with its batches
    for n in (1, 2):
        (run.parent / f"live/b000{n}").mkdir(parents=True)
        (run.parent / f"live/b000{n}/ocr_cache_v2.json").write_text(
            json.dumps({f"c{n}{i}": pic("JAZZ") for i in range(3)}))
    assert bins.write(run, CFG) == "Jazz"
    assert visits.crates(vid)[0].label == "Jazz"
    visits.label(job.id, "By the door")
    assert visits.crates(vid)[0].label == "By the door"
