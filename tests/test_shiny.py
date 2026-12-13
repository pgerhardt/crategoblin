import sqlite3

from crategoblin import config
from crategoblin.price import shiny
from crategoblin.web.flow import badge

ROWS = [(1, 100, "cut", "Robert Ludwig", "Columbia", "KCS 9914", 1969),
        (2, 100, "runout", "KCS 9914 1A RL", "Columbia", "KCS 9914", 1969),
        (3, 100, "promo", "promo", "Columbia", "KCS 9914", 1969),
        (4, 200, "cut", "Some Local Cutter", "Dot", "DLP 1", 1960),
        (5, 300, "audiophile", "Mobile Fidelity Sound Lab", "Mobile Fidelity Sound Lab",
         "MFSL 1-001", 1979),
        (6, 400, "runout", "CURLEW 12", "X", "1", 1970),           # "RL" inside a word
        (7, 500, "runout", "RL 43519 A", "RCA Red Seal", "RL 43519", 1980),  # RCA number
        (8, 600, "cut", "Kevin Gray", "Sundazed", "LP 5433", 2017)]


def table(tmp_path):
    db = tmp_path / "shiny.db"
    shiny.build(tmp_path / "none.xml", db, rows=ROWS, log=lambda s: None)
    return db


def test_hints_say_what_to_look_for(tmp_path):
    cfg = config.load()["shiny"]
    con = sqlite3.connect(table(tmp_path))
    h = shiny.hints(con, 100, cfg)
    assert h[0] == "cut by Robert Ludwig (look for RL in the runout): Columbia KCS 9914, 1969"
    assert h[1].startswith("RL (Robert Ludwig) in the runout")
    assert not any("promo" in x for x in h)                       # promos off by default
    assert shiny.hints(con, 200, cfg) == []                        # not a listed engineer
    assert shiny.hints(con, 300, cfg)[0].startswith("Mobile Fidelity Sound Lab pressing")
    assert shiny.hints(con, 400, cfg) == []                        # CURLEW is not RL
    assert shiny.hints(con, 500, cfg) == []                        # nor is RCA's RL 43519
    assert shiny.hints(con, 600, cfg, first_year=1969) == []       # a 2017 reissue
    assert shiny.hints(con, 600, cfg)                              # (year unknown: shown)


def test_shiny_only_on_sure_albums_and_after_money_words(tmp_path):
    s = shiny.Shiny(table(tmp_path), config.load()["shiny"])
    recs = s.annotate([{"kind": "master", "id": "100"}, {"kind": "master", "id": "100",
                                                         "check": True},
                       {"kind": "release", "id": "1"}])
    assert [bool(r.get("shiny")) for r in recs] == [True, False, False]
    assert badge(recs[0]) == "SHINY?" and badge({**recs[0], "flip": True}) == "FLIP"
    assert badge({**recs[0], "check_pressing": True}) == "PRESSING"
    assert shiny.Shiny(tmp_path / "missing.db", {}).annotate([{"kind": "master",
                                                                "id": "1"}]) == [
        {"kind": "master", "id": "1"}]
