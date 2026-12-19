"""A record with nothing written gets plain sentences from the box's own Discogs data,
each tied to the field it comes from, and nothing else (2026-12-19)."""
from crategoblin.web.stories import local_facts


def people(table):
    return lambda aid: table.get(aid, {})


def test_who_they_are_who_produced_it_and_how_wanted_it_is():
    d = {"artists": [{"id": 1, "name": "Peter & Gordon"}], "want": 143, "have": 35,
         "credits": [("Frank Zappa", "Producer, Arranged By"), ("X", "Engineer")]}
    got = local_facts(d, people({1: {"members": ["Gordon Waller", "Peter Asher"]}}))
    assert [x["sentence"] for x in got] == [
        "Peter & Gordon were Gordon Waller and Peter Asher.", "Produced by Frank Zappa.",
        "More collectors want it than have it on Discogs: 143 want it, 35 have it."]
    assert [x["from"] for x in got] == ["Discogs artist data: members", "Discogs credits: Producer",
                                        "Discogs community: want, have"]


def test_nothing_is_said_that_the_data_does_not_hold():
    assert local_facts({"artists": [{"id": 1, "name": "Logos"}], "want": 3, "have": 9},
                       people({})) == []
    many = {"members": ["A", "B", "C", "D", "E"]}   # a long line-up is not who they "were"
    assert local_facts({"artists": [{"id": 1, "name": "The Mothers"}]}, people({1: many})) == []
    own = {"groups": ["Ronnie Self & His Rock-A-Billy Rebels"], "realname": "Ronald Keith Self"}
    tz = {"groups": ["George Tzipine And His Paris Symphony", "The Falcons"]}
    assert [x["sentence"] for x in local_facts({"artists": [{"id": 4, "name": "Georges Tzipine"}]},
                                               people({4: tz}))] == [
        "Georges Tzipine also played in The Falcons."]
    got = local_facts({"artists": [{"id": 2, "name": "Ronnie Self"}]}, people({2: own}))
    assert [x["sentence"] for x in got] == ["Ronnie Self's real name is Ronald Keith Self."]
    assert local_facts({"artists": [{"id": 3, "name": "Various"}], "want": 0},
                       people({3: own})) == []


def test_a_well_owned_record_is_said_wanted_only_when_many_want_it():
    d = {"artists": [], "want": 473, "have": 908}
    assert [x["sentence"] for x in local_facts(d)] == [
        "473 collectors want it on Discogs (908 have it)."]
    assert local_facts({**d, "want": 120}) == []
