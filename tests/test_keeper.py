import json

from crategoblin import config
from crategoblin.price import keeper


def rel(year, styles, genres=(), desc=("Single",), rating=(4.5, 12)):
    return {"year": year, "styles": list(styles), "genres": list(genres),
            "formats": [{"name": "Vinyl", "descriptions": list(desc)}],
            "community": {"rating": {"average": rating[0], "count": rating[1]}}}


def test_a_period_rockabilly_45_outranks_a_budget_easy_listening_comp():
    cfg = config.load()["keeper"]
    ronnie = keeper.facts(rel(1957, ["Rockabilly"], ["Rock"]), 1957, 12)
    comp = keeper.facts(rel(1962, ["Easy Listening"], ["Pop"], ("LP", "Compilation"),
                            (3.2, 4)), 1962, 0)
    hi, why = keeper.score(ronnie, 365, 393, cfg)
    lo, low_why = keeper.score(comp, 3, 40, cfg)
    assert hi > lo + 3
    assert why == "1957 original · rockabilly · 365 want · ★ 4.5 (12)"
    assert "compilation" in low_why and "easy listening" in low_why


def test_a_late_reissue_counts_less_than_the_original():
    cfg = config.load()["keeper"]
    orig = keeper.facts(rel(1965, ["Soul-Jazz"]), 1965, 30)
    late = keeper.facts(rel(1985, ["Soul-Jazz"], desc=("LP", "Reissue")), 1965, 30)
    assert keeper.score(orig, 100, 100, cfg)[0] > keeper.score(late, 100, 100, cfg)[0]
    assert keeper.score(late, 100, 100, cfg)[1].startswith("1985 reissue of 1965")


def test_keepers_merge_into_records(tmp_path):
    (tmp_path / keeper.FILE).write_text(json.dumps({"master-1": {
        "keeper": 4.2, "why": "1957 original", "rating": 4.5, "votes": 12,
        "good_listen": 4.4}}))
    recs = keeper.merge([{"kind": "master", "id": "1", "good_listen": None},
                         {"kind": "master", "id": "2"}], tmp_path)
    assert recs[0]["keeper"] == 4.2 and recs[0]["good_listen"] == 4.4   # 45s get Good listen
    assert "keeper" not in recs[1]


def test_an_album_with_no_priced_pressing_uses_its_main_release():
    import sqlite3
    con = sqlite3.connect(":memory:")
    con.execute("create table masters (master_id integer, main_release_id integer)")
    con.execute("insert into masters values (187024, 555)")
    r = {"kind": "master", "id": "187024", "common_ids": []}
    assert keeper.release_of(r, con) == ("555", True)
    assert keeper.release_of({**r, "common_ids": ["7", "8"]}, con) == ("7", False)
    assert keeper.release_of({**r, "pressing_ids": ["9"]}, con) == ("9", False)
    assert keeper.release_of({"kind": "release", "id": 3}, con) == ("3", False)
    assert keeper.release_of({"kind": "read", "id": "t75"}, con) == (None, False)
    assert keeper.release_of({**r, "id": "1"}, con) == (None, False)


def test_wants_against_owners_count_only_from_twenty_owners():
    f = {"rating": 0.0, "votes": 0, "year": 1962, "master_year": 1962, "reissue": False,
         "styles": [], "genres": [], "compilation": False, "artist_masters": 0}
    cfg = {"ratio_weight": 0.8, "ratio_min_have": 20, "want_weight": 0.35}
    few, many = keeper.score(f, 6, 19, cfg)[0], keeper.score(f, 6, 20, cfg)[0]
    assert round(many - few, 2) == round(0.8 * 7 / 21, 2)
    assert keeper.stars(4.67, 3) == "★ 4.7 (3)" and keeper.stars(3.87, 15287) == "★ 3.9 (15,287)"
    assert keeper.stars(4.0, 0) == "★ 4.0"
