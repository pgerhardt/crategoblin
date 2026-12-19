"""A record with nothing written gets at most two plain sentences from the box's own
Discogs data, each tied to the field it comes from, and nothing else (2026-12-19)."""
from crategoblin.web.stories import local_facts


def people(table):
    return lambda aid: table.get(aid, {})


def test_wanted_first_then_who_they_are_and_never_more_than_two():
    d = {"artists": [{"id": 1, "name": "Peter & Gordon"}], "want": 143, "have": 35,
         "credits": [("Frank Zappa", "Producer, Arranged By"), ("X", "Engineer")]}
    got = local_facts(d, people({1: {"members": ["Gordon Waller", "Peter Asher"]}}),
                      known=lambda n: n == "Frank Zappa")
    assert [x["sentence"] for x in got] == [
        "More collectors want it than have it on Discogs: 143 want it, 35 have it.",
        "Peter & Gordon were Gordon Waller and Peter Asher."]
    assert [x["from"] for x in got] == ["Discogs community: want, have",
                                        "Discogs artist data: members"]
    alone = local_facts({**d, "want": 3}, people({}), known=lambda n: n == "Frank Zappa")
    assert [x["sentence"] for x in alone] == ["Produced by Frank Zappa."]


def test_a_producer_only_when_another_known_name():
    d = {"artists": [{"id": 1, "name": "Frank Zappa"}],
         "credits": [("Frank Zappa", "Producer"), ("Nobody Known", "Producer")]}
    assert local_facts(d, people({}), known=lambda n: n == "Frank Zappa") == []
    assert local_facts(d, people({}), known=lambda n: False) == []
    alpert = {"artists": [{"id": 1, "name": "Herb Alpert & The Tijuana Brass"}],
              "credits": [("Herb Alpert", "Producer")]}
    assert local_facts(alpert, people({}), known=lambda n: True) == []


def test_nothing_is_said_that_the_data_does_not_hold():
    assert local_facts({"artists": [{"id": 1, "name": "Logos"}], "want": 3, "have": 9},
                       people({})) == []
    many = {"members": ["A", "B", "C", "D", "E"]}   # a long line-up is not who they "were"
    assert local_facts({"artists": [{"id": 1, "name": "The Mothers"}]}, people({1: many})) == []
    own = {"groups": ["Ronnie Self & His Rock-A-Billy Rebels"], "realname": "Ronald Keith Self"}
    assert local_facts({"artists": [{"id": 2, "name": "Ronnie Self"}]}, people({2: own})) == []
    tz = {"groups": ["George Tzipine And His Paris Symphony", "The Falcons"]}
    assert [x["sentence"] for x in local_facts({"artists": [{"id": 4, "name": "Georges Tzipine"}]},
                                               people({4: tz}))] == [
        "Georges Tzipine was also in The Falcons."]


def test_a_well_owned_record_is_said_wanted_only_when_many_want_it_and_last():
    d = {"artists": [{"id": 5, "name": "Wilson Pickett"}], "want": 473, "have": 908}
    assert [x["sentence"] for x in local_facts(d, people({5: {"groups": ["The Falcons"]}}))] == [
        "Wilson Pickett was also in The Falcons.", "473 collectors want it on Discogs (908 have it)."]
    assert local_facts({"artists": [], "want": 120, "have": 900}) == []


def test_a_note_from_discogs_alone_names_only_discogs(tmp_path):
    from crategoblin.web.stories import Stories
    st = Stories({"stories": {"local_facts": True}}, tmp_path)
    got = st._facts({"sentences": [], "by": "plain", "sources": [
        {"name": "Wikipedia", "url": "w"}, {"name": "Discogs", "url": "d"}]},
        {"artists": [], "want": 143, "have": 35})
    assert got["by"] == "facts" and got["sources"] == [{"name": "Discogs", "url": "d"}]
