"""Record stories: grounded facts, a write-up, and a check that drops what is not in them."""
import json

from crategoblin.web.stories import Stories, notable, quoted, supported

WIKI_TEXT = ("Ronald Keith \"Ronnie\" Self (July 5, 1938 - August 28, 1981) was an American "
             "singer-songwriter known as Mr. Frantic.\n== Career ==\nA subsequent single, "
             "\"Ain't I'm a Dog,\" actively promoted by Columbia in September 1957, achieved "
             "success in New Orleans, Chicago, and Canada.\nHe later wrote songs for others.")


class FakeDiscogs:
    def master(self, mid):
        return {"id": int(mid), "main_release": 5, "year": 1957, "styles": ["Rockabilly"],
                "genres": ["Rock"]}

    def release(self, rid):
        return {"id": 5, "artists": [{"name": "Ronnie Self"}], "title": "Ain't I'm A Dog",
                "labels": [{"name": "Columbia", "catno": "4-40989"}], "country": "US",
                "formats": [{"name": "Vinyl", "descriptions": ['7"', "45 RPM"]}],
                "community": {"want": 102, "have": 244}, "notes": ""}


def wiki(calls):
    def fetch(params):
        calls.append(params)
        if params.get("list") == "search":
            return {"query": {"search": [{"title": "Ronnie Self"}]}}
        return {"query": {"pages": [{"title": params["titles"], "extract": WIKI_TEXT}]}}
    return fetch


def writer(sentences):
    def llm(prompt):
        if prompt.startswith("Facts:"):  # the check: quote what the facts say
            s = prompt.split("Sentence: ", 1)[1].split("\n", 1)[0]
            ok = "Columbia in September 1957" in s
            q = "actively promoted by Columbia in September 1957" if ok else "nowhere"
            return json.dumps({"claims": [{"claim": s, "quote": q}], "supported": ok})
        return json.dumps({"sentences": sentences})
    return llm


REC = {"kind": "master", "id": "811091", "artist": "Ronnie Self",
       "title": "Ain't I'm A Dog / Rocky Road Blues"}


def test_a_story_keeps_only_what_the_facts_say(tmp_path):
    calls = []
    s = Stories({"stories": {"wiki_gap_s": 0}}, tmp_path, client=FakeDiscogs(),
                wiki_fetch=wiki(calls), llm=writer([
                    "\"Ain't I'm a Dog\" was promoted by Columbia in September 1957.",
                    "It sold a million copies in 1959.",                 # not in the facts
                    "Elvis Presley covered it.",                         # a name not there
                ]))
    got = s.story(REC, kind45=True)
    assert got["sentences"] == ["\"Ain't I'm a Dog\" was promoted by Columbia in September 1957."]
    assert len(got["dropped"]) == 2 and got["by"] == "local"
    assert [x["name"] for x in got["sources"]] == ["Wikipedia", "Discogs"]
    # cached per master: asked once
    n = len(calls)
    assert s.story(REC, kind45=True) == got and len(calls) == n
    # only artist and title text left the box
    sent = " ".join(str(v) for c in calls for v in c.values())
    assert "811091" not in sent


def test_too_little_to_say_is_one_plain_line(tmp_path):
    def nothing(params):
        return {"query": {"search": []}}
    s = Stories({"stories": {"wiki_gap_s": 0}}, tmp_path, client=FakeDiscogs(),
                wiki_fetch=nothing, llm=writer(["Anything."]))
    got = s.story(REC, kind45=True)
    assert got["sentences"] == [] and got["plain"] == "Columbia · 1957 · US · Rockabilly"


def test_wikipedia_refusing_leaves_discogs_only(tmp_path):
    def refuse(params):
        raise RuntimeError("wikipedia refused (403)")
    s = Stories({"stories": {"wiki_gap_s": 0}}, tmp_path, client=FakeDiscogs(),
                wiki_fetch=refuse, llm=writer([]))
    got = s.story(REC, kind45=True)
    assert got["sentences"] == [] and got["pending"]            # the plain line for now
    assert got["plain"] == "Columbia · 1957 · US · Rockabilly"
    assert not (tmp_path / "data/stories/wiki").exists()        # a refusal is not cached
    assert not list((tmp_path / "data/stories").glob("*.json"))  # nor the story
    assert s.refused                                            # and no asking for a while


def test_sheets_queue_stories_and_wikipedia_is_asked_one_at_a_time_with_back_off(tmp_path):
    import threading
    import time

    asked, inside, most = [], [0], [0]
    gate = threading.Lock()
    refuse_first = [True]

    def wiki(params):
        with gate:
            inside[0] += 1
            most[0] = max(most[0], inside[0])
        time.sleep(0.01)
        with gate:
            inside[0] -= 1
        asked.append(time.time())
        if refuse_first[0]:
            refuse_first[0] = False
            raise RuntimeError("wikipedia refused (429)")
        return {"query": {"search": []}}

    s = Stories({"stories": {"wiki_gap_s": 0, "wiki_backoff_s": 0.3}}, tmp_path,
                client=FakeDiscogs(), wiki_fetch=wiki, llm=writer([]))
    recs = [{**REC, "id": str(1000 + i)} for i in range(4)]
    first = [s.request(r, kind45=True) for r in recs + recs]   # opened twice each
    assert all(g["pending"] and g["plain"] for g in first)     # the plain line at once
    deadline = time.time() + 10
    while time.time() < deadline and not all(s.cached(r) for r in recs):
        time.sleep(0.05)
    assert all(s.cached(r) for r in recs)                      # all written in the end
    assert most[0] == 1                                        # never two at once
    assert asked[1] - asked[0] >= 0.29                         # waited out the 429
    assert s.request(recs[0], kind45=True).get("pending") is None


def test_the_check_looks_at_years_names_quotes_and_praise():
    facts = "Released by Columbia in 1957. \"Bop-A-Lena\" charted. Neil Young bought it."
    assert supported("Columbia released it in 1957.", facts)[0]
    assert not supported("Columbia released it in 1958.", facts)[0]
    assert not supported("It is the greatest rockabilly record.", facts)[0]
    assert not supported("Its B-side \"Big Fool\" charted.", facts)[0]
    assert not supported("Bob Dylan played it.", facts)[0]
    assert supported("Neil Young bought it.", facts)[0]
    assert supported('A 7" single on Columbia.', facts)[0]
    assert quoted("neil young bought it", facts) and not quoted("Neil Young sold it", facts)


def test_claude_fallback_is_off_unless_turned_on(tmp_path):
    asked = []
    s = Stories({"stories": {"wiki_gap_s": 0}}, tmp_path, client=FakeDiscogs(),
                wiki_fetch=wiki([]), llm=writer(["It sold a million in 1959."]),
                claude=lambda p, spent: asked.append(p) or "")
    got = s.story(REC, kind45=True, notable=True)
    assert not asked and got["sentences"] == []
    s2 = Stories({"stories": {"wiki_gap_s": 0, "claude_fallback": True,
                              "cache_dir": "other"}}, tmp_path, client=FakeDiscogs(),
                 wiki_fetch=wiki([]), llm=writer(["It sold a million in 1959."]),
                 claude=lambda p, spent: spent.append(0.0004) or json.dumps({"sentences": [
                     "It was promoted by Columbia in September 1957."]}))
    got = s2.story(REC, kind45=True, notable=True)
    assert got["by"] == "claude" and got["usd"] == 0.0004


def test_notable_records_are_flips_wanted_and_the_tops():
    recs = [{"kind": "master", "id": str(i), "want": i, "flip": i == 3} for i in range(20)]
    recs.append({"kind": "master", "id": "x", "want": 999, "check": True})
    ids = {r["id"] for r in notable(recs, top=2)}
    assert ids == {"3", "19", "18"}


def test_the_details_ask_for_a_story_and_the_route_is_owner_only(tmp_path):
    import pytest

    pytest.importorskip("jwt")
    from fastapi.testclient import TestClient

    from test_accounts import ALICE, BOB, app_for
    from test_web import upload

    app = app_for(tmp_path)
    c = TestClient(app, base_url="http://127.0.0.1:8790")
    job = upload(c, name="IMG_9.MOV", headers=ALICE)
    while app.state.worker.run_one():
        pass
    f = app.state.store.run_dir(job) / "ranked.json"
    recs = json.loads(f.read_text())
    for r in recs:
        r.update(check=False, kind="master")
    f.write_text(json.dumps(recs))
    page = c.get(f"/jobs/{job}/results", headers=ALICE).text
    k = f"{float(recs[0]['t']):.1f}"
    assert f'class="story" data-url="/jobs/{job}/story?t={k}"' in page
    r = c.get(f"/jobs/{job}/story?t={k}", headers=ALICE)
    assert r.status_code == 200 and r.json() == {"sentences": [], "sources": [], "plain": "",
                                                 "checked": False}
    assert c.get(f"/jobs/{job}/story?t={k}", headers=BOB).status_code == 404


def test_claude_checks_each_kept_sentence_pass_fix_or_drop(tmp_path):
    seen = []

    def checker(facts, sentences, spent):
        seen.append(sentences)
        spent.append(0.0005)
        return [{"verdict": "fix", "fixed": "Columbia promoted it in September 1957."},
                {"verdict": "drop", "why": "the wrong subject"}]

    s = Stories({"stories": {"wiki_gap_s": 0}}, tmp_path, client=FakeDiscogs(),
                wiki_fetch=wiki([]), llm=lambda p: json.dumps({"claims": [
                    {"claim": "x", "quote": "actively promoted by Columbia in September 1957"}],
                    "supported": True}) if p.startswith("Facts:") else json.dumps(
                    {"sentences": ["It was promoted by Columbia in September 1957.",
                                   "Columbia promoted it in September 1957."]}),
                checker=checker)
    got = s.story(REC, kind45=True)
    assert len(seen) == 1 and got["checked"] and got["usd"] == 0.0005
    assert got["sentences"] == ["Columbia promoted it in September 1957."]
    assert len(got["dropped"]) == 2


def test_no_answer_from_claude_keeps_the_local_check(tmp_path):
    s = Stories({"stories": {"wiki_gap_s": 0}}, tmp_path, client=FakeDiscogs(),
                wiki_fetch=wiki([]), llm=writer([
                    "\"Ain't I'm a Dog\" was promoted by Columbia in September 1957."]),
                checker=lambda facts, sentences, spent: None)
    got = s.story(REC, kind45=True)
    assert got["sentences"] and got["checked"] is False
    assert s.cached(REC) is None          # not kept: checked when it is next opened


def test_discogs_notes_only_gives_a_plain_line_over_pressing_trivia(tmp_path):
    class Notes(FakeDiscogs):
        def release(self, rid):
            return {**super().release(rid), "notes": "Columbia red label, 170 grams."}

    def nothing(params):
        return {"query": {"search": []}}
    llm = writer(["Columbia in September 1957 pressed it on a red label."])
    s = Stories({"stories": {"wiki_gap_s": 0}}, tmp_path, client=Notes(),
                wiki_fetch=nothing, llm=llm)
    got = s.story(REC, kind45=True)
    assert got["sentences"] == [] and got["plain"]


def test_the_daily_ceiling_holds_across_restarts(tmp_path):
    from crategoblin.web.stories import Day

    d = Day(tmp_path / "day.json", 0.25)
    assert d.allows(0.2)
    d.add(0.2)
    d2 = Day(tmp_path / "day.json", 0.25)
    assert d2.allows(0.05) and not d2.allows(0.06)
