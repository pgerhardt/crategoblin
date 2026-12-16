"""Marker writing on a cover never names the record; an act it names is "Check inside"."""
import json
import sqlite3

from PIL import Image

from crategoblin import config
from crategoblin.identify import catalog, handwriting
from crategoblin.price import confidence
from crategoblin.web import copyfact


def make(tmp_path):
    con = sqlite3.connect(tmp_path / "c.db")
    con.executescript(catalog.SCHEMA)
    rows = [(i, "Conway Twitty & Loretta Lynn", f"Duets {i}", 1973) for i in range(1, 5)]
    rows += [(9, "Helen Reddy", "Long Hard Climb", 1973)]
    con.executemany("INSERT INTO masters (master_id, artist, title, year, fmts) "
                    "VALUES (?,?,?,?,'LP')", rows)
    con.execute("INSERT INTO masters_fts(masters_fts) VALUES ('rebuild')")
    con.commit()
    con.close()
    for n in ("a.jpg", "b.jpg", "c.jpg"):
        Image.new("RGB", (60, 60), (ord(n[0]), 9, 9)).save(tmp_path / n)
    return catalog.Catalog(tmp_path / "c.db", ["LP"])


def test_handwriting_takes_back_the_name_and_tries_the_printed_title(tmp_path):
    con = make(tmp_path)
    said = iter([])

    def transport(messages, _cfg):
        prompt = messages[0]["content"][1]["text"]
        if prompt == handwriting.PROMPT:
            return next(said)
        return '{"choice": 1}'
    said = iter(['{"handwriting": true, "text": "Conway Twitty & Loretta Lynn"}',
                 '{"handwriting": true, "text": "Happy Birthday Jack"}',
                 '{"handwriting": false, "text": "Conway Twitty Loretta Lynn"}',
                 '{"handwriting": true, "text": "Conway Twitty Loretta Lynn"}'])  # looked closer
    cfg = {**config.load(config.DEFAULT_PATH)["vlm"], "workers": 0.5, "answer_cache": ""}
    wrong = {"artist": "Conway Twitty & Loretta Lynn", "title": "Duets 1", "master_id": "1",
             "method": "vlm"}
    es = [{"t": 8.5, "crop": "a.jpg", **wrong,
           "vlm_read": {"is_record": True, "artist": "Loretta Lynn", "title": "Long Hard Climb"}},
          {"t": 9.0, "crop": "b.jpg", **wrong}, {"t": 9.9, "crop": "c.jpg", **wrong}]
    assert handwriting.mark(tmp_path, con, es, cfg, 4, transport) == 1
    a, b, c = es
    assert (a["artist"], a["title"]) == ("Helen Reddy", "Long Hard Climb")
    assert a["handwriting"] == "Conway Twitty & Loretta Lynn" and a["handwriting_named"]
    assert b["title"] == c["title"] == "Duets 1" and "handwriting" not in {**b, **c}
    got = copyfact.annotate("j", json.loads(json.dumps(es)), None)
    assert got[0]["copy_fact"] == ("Check inside: handwriting says Conway Twitty & Loretta Lynn")
    assert "copy_fact" not in got[1]


def test_the_printed_name_stands_when_the_covers_own_text_gave_it(tmp_path):
    e = {"artist": "Hank Thompson", "title": "X", "method": "ocr", "handwriting": "Hank Thompson"}
    handwriting.take_back(e)
    assert e["method"] == "ocr"
    script = {"artist": "Hank Thompson", "title": "The Best Of Hank Thompson", "method": "vlm",
              "handwriting": "Hank Thompson", "handwriting_text": "HANK THOMPSON",
              "vlm_read": {"title": "The Best of Hank Thompson"}}
    handwriting.take_back(script)  # printed script the model calls handwriting
    assert script["method"] == "vlm"
    assert "copy_fact" not in copyfact.annotate("j", [e], None)[0]


def test_a_title_only_one_act_made_is_named():
    def c(i, artist, title="Long Hard Climb"):
        return catalog.Candidate("master", i, artist, title, None, 0.0)
    reddy, ink = c(1, "Helen Reddy"), "Conway Twitty Loretta Lynn"
    assert handwriting.only_act("LONG HARD CLIMB", [reddy], ink) is reddy
    assert handwriting.only_act("LONG HARD CLIMB", [reddy, c(2, "Ron Davies")], ink) is None
    assert handwriting.only_act("Greatest Hits", [c(3, "Helen Reddy", "Greatest Hits")], ink) is None


def test_a_shops_note_that_names_the_record_takes_nothing_away():
    """Basement Books, 2026-12-15: the note beside the title repeated it, and the name went."""
    cfg = config.load(config.DEFAULT_PATH)["confidence"]
    e = {"artist": "Mike Oldfield", "title": "Tubular Bells", "master_id": "15016", "method": "vlm",
         "handwriting": "Mike Oldfield", "handwriting_text": '1973 MIKE OLDFIELD "TUBULAR BELLS" VG $6',
         "vlm_read": {"artist": "Mike Oldfield", "title": "Tubular Bells"}}
    handwriting.take_back(e)
    assert e["title"] == "Tubular Bells" and e["note_named"] and "handwriting" not in e
    conf, why = confidence.confidence(e, 1, cfg)
    assert (conf, why) == (1.0, [])  # the cover gives the name too: the note takes nothing away
    e.update(year=1972, ocr_text='1973 | MIKE OLDFIELD | "TUBULAR BELLS"')  # about another one?
    conf, why = confidence.confidence(e, 1, cfg)
    assert conf < cfg["min"] and why == ["the store's note gives another year"]
    e.update(year=1973, vlm_read={"artist": "Mike Oldfield", "title": ""})  # the note alone
    assert confidence.confidence(e, 1, cfg)[0] < cfg["min"]
    own = {"artist": "Lionel Richie", "title": "Lionel Richie", "method": "vlm",
           "handwriting": "Lionel Richie"}
    for text, stays in (("1982 LIONEL RICHIE VG/NM $8", True), ("LIONEL RICHIE", False)):
        x = {**own, "handwriting_text": text}
        handwriting.take_back(x)
        assert bool(x.get("method")) is stays
