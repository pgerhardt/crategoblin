import sqlite3

from crategoblin.identify import merge
from crategoblin.identify.merge import identity, merge_adjacent


def e(t, mid=None, title=None):
    d = {"t": t}
    if mid:
        d["master_id"] = mid
    if title:
        d.update(artist="A", title=title)
    return d


def test_identity():
    assert identity(e(1, "7")) == "m7"
    assert identity(e(1, title="Mr. Piano")) == "ta mr piano"
    assert identity(e(1)) is None


def test_merges_neighbours_naming_the_same_record():
    out = merge_adjacent([e(1, "7"), e(2, "7"), e(3, "8"), e(4, "7")])
    assert [x["t"] for x in out] == [2, 3, 4]  # 4 is the same as 1 but not adjacent
    assert out[0]["merged_t"] == [2] and out[0]["t_first"] == 1


def test_unnamed_between_same_record_is_absorbed():
    out = merge_adjacent([e(1, "7"), e(2), e(3, "7"), e(4)])
    assert [x["t"] for x in out] == [2, 4]  # timed at the middle of 1, 2, 3
    assert out[0]["merged_t"] == [2, 3]
    kept = merge_adjacent([e(1, "7"), e(2), e(3, "7")], absorb_unnamed=False)
    assert [x["t"] for x in kept] == [1, 2, 3]


def test_far_apart_is_not_merged():
    assert len(merge_adjacent([e(1, "7"), e(9, "7")], max_gap=3)) == 2


def test_merge_keeps_entries_sorted_by_time():
    out = merge_adjacent([e(3, "8"), e(1, "7"), e(2, "7")])
    assert [x.get("master_id") for x in out] == ["7", "8"]


def test_one_cover_filed_twice_is_one_row():
    def e(t, artist, title, mid, text=""):
        return {"t": t, "artist": artist, "title": title, "master_id": mid, "method": "vlm",
                "ocr_text": text}
    a = e(39.4, "Boston Pops Orchestra, Arthur Fiedler", "Jalousie", 1, "JALOUSIE PURE GOLD LATIN")
    b = e(40.8, "Arthur Fiedler / Boston Pops Orchestra", "Jalousie: Pure Gold Latin", 2)
    out = merge.merge_adjacent([dict(a), dict(b)], variants=True)
    assert [(o["master_id"], o["merged_t"]) for o in out] == [(2, [40.8])]
    assert len(merge.merge_adjacent([dict(a), dict(b)])) == 2  # off
    trio = [e(1.0, "Kingston Trio", "The Kingston Trio", 1), e(2.0, "Kingston Trio",
                                                               "The Kingston Trio At Large", 2)]
    assert len(merge.merge_adjacent(trio, variants=True)) == 2
    hits = [e(1.0, "Elvis", "Golden Hits", 1), e(2.0, "Elvis", "Golden Hits Vol. 2", 2)]
    assert len(merge.merge_adjacent(hits, variants=True)) == 2
    more = [e(1.0, "Roger Williams", "Songs Of The Fabulous Fifties", 1),
            e(2.0, "Roger Williams", "More Songs Of The Fabulous Fifties", 2)]
    assert len(merge.merge_adjacent(more, variants=True)) == 2


def test_the_entry_whose_number_is_on_the_label_names_the_row():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE releases (release_id, master_id, catno)")
    con.executemany("INSERT INTO releases VALUES (?,?,?)", [(1, 7, "LR-2222"), (2, None, "XW077")])
    def row(t, title, **ids):
        return {"t": t, "artist": "Ricky Nelson", "title": title, "method": "vlm",
                "ocr_text": "YOUNG WORLD | NELSON | RICKY | XW077", **ids}
    a, b = row(1.0, "Young World", master_id="7"), row(1.4, "It's Late / Young World", release_id="2")
    out = merge.merge_adjacent([a, b], variants=True, con=con)
    assert len(out) == 1 and out[0]["release_id"] == "2" and "master_id" not in out[0]


def test_a_glimpse_of_a_cover_filed_twice_adds_no_row():
    row = {"t": 40.8, "artist": "Arthur Fiedler / Boston Pops Orchestra", "method": "vlm",
           "title": "Jalousie: Pure Gold Latin", "master_id": "2"}
    g = {"t": 38.7, "artist": "Boston Pops Orchestra, Arthur Fiedler", "title": "Jalousie",
         "master_id": "1", "method": "ocr", "score": 95, "glimpse": True}
    assert len(merge.add_glimpses([dict(row)], [dict(g)], variants=True)) == 1
    assert len(merge.add_glimpses([dict(row)], [dict(g)])) == 2


def test_the_act_printed_on_the_cover_counts_too():
    def row(t, artist, title, i):
        return {"t": t, "artist": artist, "title": title, "master_id": i, "method": "ocr",
                "ocr_text": "GAITE PARISIENNE | BOSTON POPS ORCHESTRA"}
    a = row(47.0, "Offenbach / Boston Pops Orchestra", "Gaîté Parisienne / Les Patineurs", "1")
    b = row(47.9, "Offenbach", "Gaîté Parisienne", "2")
    assert merge.better_named(a, b) is a


def test_an_unnamed_view_that_reads_as_its_neighbour_is_folded():
    skaggs = {"t": 25.0, "artist": "Ricky Skaggs", "title": "Honey (Open That Door)",
              "master_id": "1", "method": "vlm"}
    def view(artist, title, t=25.9):
        return {"t": t, "vlm_read": {"artist": artist, "title": title}}
    again = merge.absorb_read([dict(skaggs), view("Ricky Skaggs", "Honey (Open That Door)")])
    assert [o.get("absorbed_t") for o in again] == [[25.9]]
    for other in (view("Ricky Skaggs", "Highway 40 Blues"), view("Emmylou Harris", "Honey"),
                  view("", "Honey (Open That Door)"),
                  view("Ricky Skaggs", "Honey (Open That Door)", t=40.0)):
        assert len(merge.absorb_read([dict(skaggs), other])) == 2


def test_a_45_seen_again_under_the_hand_is_one_row():
    label = "DECCA | CLARINET POLKA | HOLZAUCTION SCHOTTISCHE | Karl Echtner"
    disc = {"t": 66.4, "artist": "Adolph", "title": "Dance Night", "master_id": 1, "ocr_text": label}
    hand = {"t": 67.1, "artist": None, "title": None, "ocr_text": "CLARINET POLKA | HOLZAUCTION | Karl"}
    other = {"t": 68.2, "artist": None, "title": None, "ocr_text": "MOONLIGHT GAMBLER | DECCA"}

    def fold(rows, alone=True):
        return merge.absorb_print([dict(r) for r in rows], 3.0, 3, 0.4, alone)

    got = fold([disc, hand, other])
    assert [g["t"] for g in got] == [66.4, 68.2] and got[0]["absorbed_t"] == [67.1]
    assert fold([hand, {**disc, "t": 67.9}])[0]["title"] == "Dance Night"  # the named view stays
    assert len(fold([disc, {**hand, "master_id": 2, "title": "Polkas"}])) == 2  # two names
    assert len(fold([disc, {**hand, "t": 70.0}])) == 2  # too far apart
    assert len(fold([disc, hand], alone=False)) == 2  # in a crate: print alone is not enough
    read = {"vlm_read": {"artist": "Adolph", "title": "Dance Night"}}
    assert len(fold([{**disc, **read}, {**hand, **read}], alone=False)) == 1
