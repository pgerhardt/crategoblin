"""Hidden stars (price/stars.py) and the checked line saying who they are (web/who.py)."""
import json
import sqlite3

import pytest

from crategoblin import config
from crategoblin.price import gems, stars
from crategoblin.web import who
from crategoblin.web.stories import Stories


@pytest.fixture
def con():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE artists (id INTEGER PRIMARY KEY, name TEXT, realname TEXT)")
    c.execute("CREATE TABLE links (a INTEGER, b INTEGER, kind TEXT)")
    c.executemany("INSERT INTO artists VALUES (?,?,'')", [
        (1, "Mac Rebennack"), (2, "Dr. John"), (3, "Henry John Deutschendorf Jr."),
        (4, "John Denver"), (5, "Tulio Trapani"), (6, "Mantovani"), (7, "John Denver (9)"),
        (8, "The DeFranco Family"), (9, "Peter, Paul & Mary"), (10, "Mantovani And His Orchestra")])
    c.executemany("INSERT INTO links VALUES (?,?,'alias')", [(1, 2), (3, 4), (5, 6), (7, 4)])
    return c


def rel(artist, tracks):
    return {"artists": [{"id": artist[0], "name": artist[1]}],
            "tracklist": [{"title": t, "extraartists": [
                {"id": i, "name": n, "anv": a, "role": role}] if i else []}
                for t, i, n, a, role in tracks]}


FAME = {"Dr. John": 490, "John Denver": 1426, "Mantovani": 460}


def find(con, *rels, least=420):
    return stars.found(list(rels), con, lambda i, n: FAME.get(n, 0), least)


def test_a_pen_name_on_the_records_own_track_is_found_and_said_plainly(con):
    lp = rel((8, "The DeFranco Family"), [
        ("Hold Me", None, "", "", ""),
        ("Poor Boy", 1, "Mac Rebennack", "M. Rebennack", "Written-By")])
    hits = find(con, lp)
    assert stars.why(hits) == 'Written by Dr. John, credited as "M. Rebennack", on "Poor Boy"'
    assert find(con, lp, least=500) == []


def test_a_foreign_singles_other_b_side_does_not_count(con):
    us = rel((9, "Peter, Paul & Mary"), [("I Dig Rock And Roll Music", None, "", "", ""),
                                        ("The Great Mandella", None, "", "", "")])
    spain = rel((9, "Peter, Paul & Mary"), [
        ("Comprendo El Rock And Roll Music", None, "", "", ""),
        ("For Baby (For Bobbie)", 3, "Henry John Deutschendorf Jr.", "H.J. Deutschendorf Jr.",
         "Written-By")])
    assert find(con, us, spain) == []
    assert find(con, spain)  # on that pressing it is his


def test_the_acts_own_pen_names_open_credits_and_paper_work_are_no_hidden_stars(con):
    assert find(con, rel((10, "Mantovani And His Orchestra"),
                         [("Candlelight", 5, "Tulio Trapani", "Trapani", "Written-By")])) == []
    assert find(con, rel((8, "X"), [("A", 7, "John Denver (9)", "J. Denver", "Written-By")])) == []
    assert find(con, rel((8, "X"), [("A", 1, "Mac Rebennack", "", "Design")])) == []


def test_the_rule_ships_off_and_a_ruling_names_its_people():
    cfg = config.load()["gems"]
    assert cfg["stars"]["auto"] is False
    for r in (x for x in cfg["rulings"] if x["signal"] in ("hidden_talent", "star")):
        assert r["people"] and all(p["name"] in r["why"] for p in r["people"])


def test_a_gem_carries_the_line_about_its_star_or_none():
    cfg = {"rulings": [{"kind": "master", "id": "1", "signal": "hidden_talent", "why": "w",
                        "people": [{"id": 2, "name": "Dr. John"}]}]}

    def missing(rid):
        raise KeyError(rid)
    row = {"kind": "master", "id": "1", "common_ids": []}
    def made(line):
        return gems.for_run([row], missing, None, cfg, {}, None, lambda a: 0,
                            who=lambda i, n: line)["master-1"]["gem_who"]
    assert made("Singer.") == ["Dr. John: Singer."] and made("") == []


def test_a_star_is_its_own_kind_and_brings_the_line_the_owner_saw():
    cfg = config.load()["gems"]

    def missing(rid):
        raise KeyError(rid)
    rows = [{"kind": x["kind"], "id": x["id"], "common_ids": []} for x in cfg["rulings"]]
    out = gems.for_run(rows, missing, None, cfg, {}, None, lambda a: 0)
    gibb, cramer = out["release-588644"], out["master-686718"]
    assert (gibb["gem_type"], cramer["gem_type"]) == ("star", "garnet")
    assert gibb["gem_who"] == ["Barry Gibb: Guitarist, vocalist and songwriter of the Bee Gees."]
    assert cramer["gem_who"] == []                        # no checked line read here: none shown


WIKI = ('Malcolm John Rebennack, known as Dr. John, was an American singer and pianist from New '
        'Orleans. His hit "Right Place Wrong Time" reached the top ten.')
GOOD = 'Singer and pianist from New Orleans, known for the hit "Right Place Wrong Time".'


def stories(tmp_path, said, verdict="pass", checker=True):
    calls = []

    def llm(prompt):
        calls.append(prompt)
        return json.dumps({"sentences": said})

    def wiki(params):
        if params.get("list") == "search":
            return {"query": {"search": [{"title": "Dr. John"}]}}
        return {"query": {"pages": [{"extract": WIKI}]}}

    class NoDiscogs:
        def get(self, path):
            raise OSError
    st = Stories({"stories": {"cache_dir": "s", "wiki_gap_s": 0}}, tmp_path, client=NoDiscogs(),
                 wiki_fetch=wiki, llm=llm)
    st._checker = (lambda text, s, spent: [{"verdict": verdict}] * len(s) if checker else None)
    return st, calls


def test_the_line_is_written_from_the_facts_checked_twice_and_kept_per_artist(tmp_path):
    st, calls = stories(tmp_path, ['Known for "Such A Night".', GOOD])
    assert who.write(st, 2, "Dr. John")["line"] == GOOD  # the one not in the facts is dropped
    n = len(calls)
    assert who.write(st, 2, "Dr. John")["line"] == GOOD and len(calls) == n
    assert who.line(st.dir, 2) == GOOD


@pytest.mark.parametrize("verdict, checker", [("drop", True), ("fix", True), ("pass", False)])
def test_no_line_rather_than_an_unchecked_one(tmp_path, verdict, checker):
    st, _ = stories(tmp_path, [GOOD], verdict, checker)
    assert who.write(st, 2, "Dr. John")["line"] == "" and who.line(st.dir, 2) == ""
