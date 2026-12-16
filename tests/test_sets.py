"""Sets (2+ discs) and loose/sleeved 45s, offline."""
import json
from types import SimpleNamespace

from PIL import Image

from crategoblin.identify import sleeve
from crategoblin.price import sets
from crategoblin.web.flow import badge, is_find
from crategoblin.web.push import why_alert

TWO_LP = {"formats": [{"name": "Vinyl", "qty": "2", "descriptions": ["LP", "Compilation"]}],
          "tracklist": [{"position": p, "type_": "track"} for p in ("A1", "A2", "B1", "C1", "D1")]}
BOX45 = {"formats": [{"name": "Vinyl", "qty": "3", "descriptions": ['7"', "45 RPM"]},
                     {"name": "Box Set", "qty": "1"}],
         "tracklist": [{"position": p} for p in ("1A", "1B", "2A", "2B", "3A", "3B")]}


def test_info_reads_discs_box_and_sides():
    assert sets.info(TWO_LP) == {"discs": 2, "box": False, "sides": ["A", "B", "C", "D"]}
    assert sets.info(BOX45)["box"] and sets.info(BOX45)["sides"][2] == "2A"
    assert sets.info({"formats": [{"name": "Vinyl", "qty": "1"}]}) is None


def test_disc_of_a_side():
    assert sets.disc_of("C", ["A", "B", "C", "D"], 2) == 2
    assert sets.disc_of("3", [], 2) == 2 and sets.disc_of("2B", [], 3) == 2
    assert sets.disc_of("E", ["A", "B", "C", "D"], 2) is None


def test_seen_and_hint_from_the_label():
    s = sets.seen("ALBUM EBF-182 | SIDE 3 | (F3-182)", [])
    assert s["sides"] == ["3"] and sets.hint(s)
    assert sets.seen("", [{"other_text": "Record 2 of 3"}])["of"] == 3
    assert sets.seen("", [], "EKS-45709-C")["sides"] == ["C"]
    assert not sets.hint(sets.seen("Side 1 | 45 RPM | Side A", []))


def rec(t, **kw):
    return {"kind": "release", "id": 7, "t": t, "title": "x", "flip": True, "tier": "gold", **kw}


def test_a_45_set_with_a_disc_not_seen_is_no_find_and_no_flip():
    one = rec(5.0, set={"discs": 2, "box": False, "sides": ["A", "B", "C", "D"]},
              set_seen={"sides": ["C"], "discs": [], "of": 0})
    sets.annotate([("45", "Crate 2", "j2", one)])
    assert one["set_badge"] == "SET · 1 OF 2" and one["set_missing"] and not one["flip"]
    assert one["set_line"].startswith("Disc 2 of 2 · set incomplete. Missing: disc 1.")
    assert one["set_state"] == "incomplete" and "not this disc alone" in one["set_line"]
    assert badge(one) == "SET · 1 OF 2" and not is_find(one, "gold")
    assert why_alert(one, "gold", {"gold": True}, 3.0) == ""
    assert badge({**one, "quest": True}) == "WANTLIST"  # the want list stays first


def test_its_companion_in_another_crate_completes_it():
    a = rec(5.0, set={"discs": 2, "box": False, "sides": ["A", "B", "C", "D"]},
            set_seen={"sides": ["C"], "discs": [], "of": 0})
    b = rec(9.0, set={"discs": 2, "box": False, "sides": ["A", "B", "C", "D"]},
            set_seen={"sides": ["A"], "discs": [], "of": 0})
    sets.annotate([("45", "Crate 1", "j1", b), ("45", "Crate 2", "j2", a)])
    assert a["set_badge"] == "SET · ALL 2" and not a["set_missing"] and a["flip"]
    assert a["set_rows"][0]["job"] == "j1" and a["set_rows"][0]["where"] == "Crate 1"


def test_an_lp_set_is_never_called_incomplete():
    r = rec(1.0, set={"discs": 2, "box": False, "sides": []}, set_seen={})
    sets.annotate([("", "Crate 1", "j1", r)])
    assert r["set_badge"] == "2-DISC SET" and not r["set_missing"]
    assert "Check all 2 discs are inside" in r["set_line"] and is_find(r, "gold")


def test_a_label_saying_side_3_flags_a_record_discogs_lists_alone():
    r = rec(1.0, set={}, set_seen={"sides": ["3"], "discs": [], "of": 0})
    sets.annotate([("45", "Crate 1", "j1", r)])
    assert r["set_badge"] == "SET?" and "side 3" in r["set_line"]


def test_mark_a_master_only_when_most_common_pressings_are_sets():
    rels = {1: TWO_LP, 2: TWO_LP, 3: {"formats": [{"name": "Vinyl", "qty": "1"}]}}
    client = SimpleNamespace(release=lambda rid: rels[int(rid)])
    p = SimpleNamespace(kind="master", id=9, common_ids=["1", "2", "3"], text="", reads=[], title="",
                        catno="", set={})
    sets.mark(client, p)
    assert p.set["discs"] == 2
    p.common_ids, p.set = ["3", "1"], {}
    sets.mark(client, p)
    assert p.set == {}


def test_sleeve_asks_once_per_named_crop(tmp_path):
    Image.new("RGB", (8, 8)).save(tmp_path / "c1.jpg")
    calls = []

    def transport(messages, cfg):
        calls.append(1)
        return json.dumps({"sleeve": "loose"})
    entries = [{"crop": "c1.jpg", "method": "vlm"}, {"crop": "c1.jpg"}]
    cfg = {"model": "test/model-1", "image_long_side": 64, "workers": 2}
    assert sleeve.mark(tmp_path, entries, cfg, transport) == 1
    assert entries[0]["sleeve"] == "loose" and "sleeve" not in entries[1] and calls == [1]


def test_capitol_part_and_prefix_agree_or_lean_on_a_discogs_set():
    both = sets.seen("ALBUM EBF-352 | PART 3 | (F3-352)", [])
    assert sets.hint(both) and sets.sides_read(both) == ["3"]
    part = sets.seen("JACKIE GLEASON | PART 3", [])
    assert not sets.hint(part) and sets.sides_read(part, 2) == ["3"]
    assert sets.disc_of(sets.sides_read(part, 2)[0], [], 2) == 2
    prefix = sets.seen("", [], "F3-352")
    assert not sets.hint(prefix) and sets.sides_read(prefix, 2) == ["3"]


def test_part_in_a_song_title_is_not_a_side():
    s = sets.seen("DECCA | Dance Night Part 3 | PART 3", [], "F3-100", "Dance Night Part 3")
    assert s["parts"] == [] and not sets.hint(s)
    assert sets.seen("", [{"title": "Night Train Part 3"}])["parts"] == []


def test_a_run_on_or_implausible_side_does_not_flag():
    glued = sets.seen("45 RPM | SIDE7 | EagmRecord", [])
    assert not sets.hint(glued) and sets.sides_read(glued) == []
    assert sets.sides_read(glued, 4) == ["7"] and sets.sides_read(glued, 2) == []
    assert not sets.hint(sets.seen("SIDE 9", []))
    r = rec(1.0, set={}, set_seen=glued)
    sets.annotate([("45", "Crate 1", "j1", r)])
    assert "set_badge" not in r


SIDE_3 = "Capitol | TANGO | SIDE 3 | (F3-182) | ALBUM EBF-182 | 2-182 | 1. THE MOON WAS YELLOW"
SIDE_4 = "LBUMEBF-182 | 1-182 | Capitol | TANGO | (F4-182) | SIDE 4 TANGO"


def test_changer_numbering_pairs_the_first_side_with_the_last():
    assert [sets.disc_of(str(s), [], 2, True) for s in (1, 2, 3, 4)] == [1, 2, 2, 1]
    assert [sets.disc_of(str(s), [], 3, True) for s in (1, 2, 3, 4, 5, 6)] == [1, 2, 3, 3, 2, 1]
    assert sets.coupled(SIDE_3) == {"number": "182", "disc": 2, "side": 3, "of": 2}
    assert sets.coupled(SIDE_4) == {"number": "182", "disc": 1, "side": 4, "of": 2}
    # Luis Oliveira, Latin Dance Set: disc 2 with side 5 is one of three
    assert sets.coupled("ALBUM 567 | 2-567 | (F5-567)")["of"] == 3
    assert sets.coupled("1-182 | F1-182")["of"] == 0      # a front side: how many is open
    assert sets.coupled("3-182 | F4-567") is None         # two different numbers
    assert sets.coupled("2-182 | F4-182") is None         # no such pair on one disc


def test_the_two_tango_discs_find_each_other():
    a = rec(13.7, text=SIDE_3, set={}, set_seen={})
    b = {**rec(62.3, text=SIDE_4, set={}, set_seen={}), "kind": "master", "id": "9"}
    sets.annotate([("45", "Crate 2", "j2", a), ("45", "Crate 3", "j3", b)])
    assert a["set_badge"] == b["set_badge"] == "SET · ALL 2" and not a["set_missing"]
    assert a["set_rows"] == [{"where": "Crate 3", "t": 62.3, "job": "j3", "open": "master-9",
                              "sides": "disc 1, side 4"}]
    assert a["set_line"] == ("Disc 2 of 2 · set complete: both discs seen in this visit.")
    assert a["set_state"] == b["set_state"] == "complete" and "1 of 2" in b["set_line"]
    alone = rec(7.5, text="2-567 | F5-567", set={}, set_seen={})
    sets.annotate([("45", "Crate 4", "j4", alone)])
    assert alone["set_badge"] == "SET · 1 OF 3" and alone["set_state"] == "incomplete"
    assert alone["set_line"] == "Disc 2 of 3 · set incomplete. Missing: disc 1, disc 3."
    front = rec(1.0, text="1-182 | F1-182", set={}, set_seen={})
    sets.annotate([("45", "Crate 4", "j4", front)])
    assert front["set_badge"] == "SET?" and front["set_line"].startswith("Part of a set (disc 1)")


def test_discs_owned_say_set_complete_or_what_is_missing_whatever_the_visit():
    a = ("45", "", "j2", rec(13.7, text=SIDE_3, set={}, set_seen={}))
    b = ("45", "", "j3", {**rec(62.3, text=SIDE_4, set={}, set_seen={}), "id": "9"})
    other = ("45", "", "j3", rec(1.0, text="plain", set={}, set_seen={}))
    both = "Set complete: you have both discs"
    assert sets.owned([a, other, b]) == [both, "", both]
    assert sets.owned([a]) == sets.owned([a, a])[:1] == [  # two copies of one disc
        "Set incomplete: missing disc 1"]
    assert "set_state" not in a[3]                            # the records are left as they were
    three = [("45", "", "j", rec(t, text=s, set={}, set_seen={})) for t, s in (
        (1.0, "1-567 | F6-567"), (2.0, "2-567 | F5-567"), (3.0, "3-567 | F4-567"))]
    assert sets.owned(three) == ["Set complete: you have all 3 discs"] * 3
    assert sets.owned(three[:2]) == ["Set incomplete: missing disc 3"] * 2
    lp = ("lp", "", "j", rec(1.0, set={"discs": 2, "box": False, "sides": []}, set_seen={}))
    assert sets.owned([lp]) == [""]                           # its discs cannot be seen
