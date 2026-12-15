"""Finding a record again: its place in the crate, and the search over one's own records."""
import json

from crategoblin.web import place
from test_visits import filmed, make, upload, video  # noqa: F401

RECS = [
    {"t": 9.0, "artist": "Logos", "title": "Firesides And Guitars", "catno": "LP-101", "crop": "c3.jpg"},
    {"t": 0.5, "artist": "Jerry Clower", "title": "From Yazoo City", "crop": "c0.jpg"},
    {"t": 3.0, "artist": "Renata Tarragó", "title": "Concierto De Aranjuez", "catno": "CS 6322"},
    {"t": 5.0, "artist": "", "title": "", "why": ["seen, not named", "may say: Mel Lewis – Drum Suite"],
     "text": "DRUM SUITE | RAMA | RR-220"},
    {"t": 7.0, "artist": "Ronnie Self", "title": "Bop-A-Lena / I Ain't Goin' Nowhere", "catno": "4-41101"},
]


def spots(kind=None):
    recs = [dict(r) for r in RECS]
    place.annotate(recs, "job1", kind)
    return {r["t"]: r["spot"] for r in recs}


def test_a_record_knows_its_number_its_crate_and_its_neighbours():
    s = spots()
    assert (s[9.0]["n"], s[9.0]["of"], s[9.0]["from"]) == (5, 5, "from the front")
    assert s[9.0]["first"] == "Jerry Clower – From Yazoo City" and s[9.0]["pic"] == "c0.jpg"
    assert s[9.0]["before"] == ["not named, maybe Mel Lewis – Drum Suite",
                                "Ronnie Self – Bop-A-Lena / I Ain't Goin' Nowhere"]
    assert s[9.0]["after"] == [] and s[0.5]["before"] == []
    assert spots("45")[9.0]["from"] == "from the top" and spots("45")[9.0]["stack"]


def test_how_far_back():
    assert place.how_far(2, 76) == "near the front" and place.how_far(44, 49) == "near the back"
    assert place.how_far(33, 65) == "about halfway"


def find(q):
    sure, near = place.search([{"r": r} for r in RECS], q)
    return [x["r"]["t"] for x in sure], [x["r"]["t"] for x in near]


def test_search_forgives_accents_spelling_spaces_and_extra_words():
    for q, t in (("tarrago", 3.0), ("Renata Tarragó concierto", 3.0), ("taragó aranjuez", 3.0),
                 ("bopalena", 7.0), ("bop a lena", 7.0), ("ronie self", 7.0), ("logos white promo", 9.0),
                 ("fireside guitars", 9.0), ("41101", 7.0), ("cs6322", 3.0), ("CS-6322", 3.0),
                 ("LP 101", 9.0), ("drum suite", 5.0), ("rr220", 5.0), ("clow", 0.5)):
        assert find(q)[0][:1] == [t], q
    assert find("beatles abbey road") == ([], []) and find("") == ([], []) and find("!") == ([], [])


def test_a_wrong_name_is_not_what_it_is_found_by_first():
    recs = [{"t": 1.0, "artist": "Petra", "title": "Beyond Belief", "wrong_only": True}, RECS[2]]
    assert place.name_of(recs[0]) == "a record not named yet"
    assert place.search([{"r": r} for r in recs], "petra") == ([], [])


def test_the_pages(tmp_path, filmed):  # noqa: F811
    app, c, _ = make(tmp_path)
    filmed[1] = (1_765_500_000.0, 60.0)
    job = upload(c, video(1))
    app.state.worker.run_one()
    run = app.state.store.run_dir(job)
    recs = sorted(json.loads((run / "ranked.json").read_text()), key=lambda r: r["t"])
    (run / recs[0]["crop"]).write_bytes((run / "crop_0001_0001.0s.jpg").read_bytes())
    for url in ("/finds", "/visits"):
        assert c.get(url).text.count('class="finder"') == 1, url
    assert f"1 of {len(recs)}</b> from the front" in c.get("/finds").text
    named = next(r for r in recs if r.get("title"))
    page = c.get("/search", params={"q": named["title"], "from": "visits"}).text
    assert named["title"].replace("'", "&#39;").replace("&", "&amp;").split("&")[0] in page
    assert f"/jobs/{job}/front/{recs[0]['crop']}" in page and "In front:" in page
    assert "Nothing like" in c.get("/search?q=zzqqxx").text
    assert c.get("/search").status_code == 200
    sheet = c.get(f"/jobs/{job}/sheet?t={recs[1]['t']:.1f}").text
    assert f"2 of {len(recs)}</b> from the front" in sheet and "Next to it:" not in sheet
    small = c.get(f"/jobs/{job}/front/{recs[0]['crop']}")
    big = c.get(f"/jobs/{job}/front/{recs[0]['crop']}?big=1")
    assert small.status_code == big.status_code == 200 and len(small.content) <= len(big.content)
    assert c.get(f"/jobs/{job}/front/nope.jpg").status_code == 404


def test_a_record_filmed_twice_lists_the_newest_filming_first(tmp_path, filmed):  # noqa: F811
    app, c, _ = make(tmp_path)
    filmed[1], filmed[2] = (1_765_500_000.0, 60.0), (1_765_600_000.0, 60.0)
    new, old = upload(c, video(2)), upload(c, video(1))
    while app.state.worker.run_one():
        pass
    recs = json.loads((app.state.store.run_dir(new) / "ranked.json").read_text())
    q = next(r["title"] for r in recs if r.get("title"))
    page = c.get("/search", params={"q": q}).text
    assert 0 < page.index(f"/jobs/{new}/sheet") < page.index(f"/jobs/{old}/sheet")


def test_a_song_finds_the_record_it_is_on():
    rows = [{"r": RECS[0], "songs": ["Blue Moon", "Moon River"]},
            {"r": RECS[1], "songs": ["River of Blue", "Moonlight"]}, {"r": RECS[3]}]
    for q, song in (("moon river", "Moon River"), ("moon rivr", "Moon River"),
                    ("logos blue moon", "Blue Moon")):
        got = place.by_song(rows, q)
        assert [x["r"]["t"] for x in got] == [9.0] and got[0]["song"] == song, q
    assert place.by_song(rows, "logos") == []          # its own name is not a song
    assert place.by_song(rows, "the") == [] and place.by_song(rows, "blue river road") == []
    assert place.by_song(rows, "moon river", skip=[rows[0]]) == []
