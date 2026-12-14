"""Gems (price/gems.py): good records that never got popular, offline on fixtures."""
import json
import sqlite3
from pathlib import Path

from crategoblin import config
from crategoblin.price import gems

CFG = config.load()["gems"]
TAGS = {"albums": 100_000,
        "tags": {"g:Jazz": 20_000, "s:Disco": 8_000, "g:Rock": 40_000, "s:Hard Rock": 9_000,
                 "s:Rockabilly": 2_500},
        "pairs": {"g:Jazz|s:Disco": 40, "g:Rock|s:Hard Rock": 8_500}, "sampled": {"m7"}}


def facts(**k):
    f = {"rating": 4.0, "votes": 10, "want": 100, "have": 100, "tags": [], "odd": None,
         "sampled": False, "sample_src": None, "compilation": False, "artist_masters": 3,
         "first_year": 1975, "gap": None, "wiki": None}
    return {**f, **k}


def test_a_best_seller_is_no_gem_and_a_loved_rare_record_is():
    assert gems.classify(facts(rating=4.5, votes=900, want=3_000, have=40_000,
                               artist_masters=60), CFG) is None
    got = gems.classify(facts(rating=4.7, votes=30, want=400, have=120), CFG)
    assert "loved_rare" in got and "Rated 4.7 by 30 owners" in got["loved_rare"]


def test_merely_unpopular_is_not_a_gem():
    assert gems.classify(facts(rating=3.2, votes=3, want=2, have=10), CFG) is None
    assert gems.classify(facts(rating=5.0, votes=1, want=5, have=3), CFG) is None  # one vote


def test_an_odd_pair_is_rare_together_and_common_apart():
    assert gems.odd_pair(["g:Jazz", "s:Disco"], TAGS, CFG) == ("Jazz", "Disco")
    assert gems.odd_pair(["g:Rock", "s:Hard Rock"], TAGS, CFG) is None   # usual together
    assert gems.odd_pair(["g:Jazz", "s:Rockabilly"], TAGS, CFG) is None  # a rare style alone
    got = gems.classify(facts(odd=("Jazz", "Disco"), rating=4.1, votes=12, have=300), CFG)
    assert "odd_mix" in got and "Jazz meets Disco" in got["odd_mix"]


def test_a_chart_hit_is_never_in_the_rough():
    f = facts(rating=4.4, votes=6, want=300, have=90, artist_masters=2)
    assert "rough" in gems.classify(f, CFG)
    hit = gems.classify({**f, "wiki": "It peaked at number 12 on the Billboard Hot 100."}, CFG)
    assert not hit or "rough" not in hit


def test_compilations_and_types_from_config():
    assert gems.classify(facts(rating=4.8, votes=40, have=50, compilation=True), CFG) is None
    sig = {"loved_rare": "x", "rough": "y"}
    assert gems.gem_type(sig, []) == ""
    types = [{"key": "a", "signal": "rough"}, {"key": "b", "signal": "loved_rare"}]
    assert gems.gem_type(sig, types) == "a"


def test_for_run_writes_signals_and_raw_facts(tmp_path):
    con = sqlite3.connect(":memory:")
    con.execute("create table releases (release_id, master_id, year)")
    con.executemany("insert into releases values (?,?,?)", [(1, 7, 1957), (2, 7, 1985)])
    rel = {"master_id": 7, "genres": ["Rock"], "styles": ["Rockabilly"], "year": 1957,
           "community": {"rating": {"average": 4.6, "count": 25}}, "formats": [],
           "notes": ""}
    recs = [{"kind": "release", "id": "1", "want": 365, "have": 120, "artist": "Ronnie Self"},
            {"kind": "release", "id": "9", "check": True}]
    out = gems.for_run(recs, lambda rid: rel, con, CFG, TAGS, tmp_path, lambda a: 4)
    g = out["release-1"]
    assert g["gem"] is True and g["gem_type"] == "" and "sampled" in g["gem_signals"]  # m7
    assert g["gem_facts"]["gap"] == 28 and g["gem_facts"]["first_year"] == 1957
    assert "release-9" not in out
    gems.write(tmp_path, out)
    r = gems.merge([{"kind": "release", "id": "1"}], tmp_path)[0]
    assert r["gem"] and r["gem_why"].startswith("Sampled")
    assert json.loads((tmp_path / gems.FILE).read_text())


def test_build_counts_each_album_once(tmp_path):
    rows = [("m1", ["g:Jazz", "s:Disco"], False), ("m1", ["g:Jazz", "s:Disco"], True),
            ("r5", ["g:Rock"], False)]
    d = gems.build(None, tmp_path / "t.json", rows=rows, log=lambda s: None)
    assert d["albums"] == 2 and d["tags"]["g:Jazz"] == 1 and d["pairs"]["g:Jazz|s:Disco"] == 1
    assert gems.load_tags(tmp_path / "t.json")["sampled"] == {"m1"}


def test_merge_handles_several_gems_and_plain_records(tmp_path):
    import json as _json

    from crategoblin.price import gems as g
    (tmp_path / g.FILE).write_text(_json.dumps({
        "master-1": {"gem": True, "gem_why": "a"}, "master-3": {"gem": True, "gem_why": "c"}}))
    recs = [{"kind": "master", "id": i} for i in (1, 2, 3)]
    g.merge(recs, tmp_path)
    assert [r.get("gem_why") for r in recs] == ["a", None, "c"]


def test_an_owners_ruling_makes_a_gem_at_any_price_but_never_when_unsure():
    cfg = {"rulings": [{"kind": "master", "id": "279399", "signal": "hidden_talent",
                        "why": 'Written by Paul McCartney as "A. Smith"'}],
           "types": [{"key": "garnet", "signal": "hidden_talent"}]}
    row = {"kind": "master", "id": "279399", "value": 0.42, "check": False, "common_ids": [1]}
    assert gems.ruled(row, cfg) == {"hidden_talent": 'Written by Paul McCartney as "A. Smith"'}
    assert gems.ruled({**row, "check": True}, cfg) == {}
    assert gems.ruled({**row, "id": "1"}, cfg) == {}

    def missing(rid):
        raise KeyError(rid)
    out = gems.for_run([row], missing, None, cfg, {}, Path("/nonexistent"), lambda a: 0)
    assert out["master-279399"]["gem_type"] == "garnet"
    assert "McCartney" in out["master-279399"]["gem_why"]
