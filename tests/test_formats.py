"""LPs only (unless a 45s mode allows 7"): naming and pricing never use a single, a CD
or a tape."""
from crategoblin.identify import catalog
from crategoblin.price import formats, rank
from test_price import Fake, client

LP = {"allowed": ["LP"], "skip": ["Test Pressing"]}
FORTY_FIVES = {"allowed": ["LP", '7"'], "skip": ["Test Pressing"]}


def test_kinds_of_vinyl():
    assert formats.kind("LP, Album, Stereo") == "LP"
    assert formats.kind('12", 33 ⅓ RPM, Album') == "LP"
    assert formats.kind('10", Album, Mono') == "LP"
    assert formats.kind('7", 45 RPM, Single') == '7"'
    assert formats.kind('7", EP') == '7"'
    assert formats.kind('7", 33 ⅓ RPM, Album') == '7"'   # a 7" is never an LP
    assert formats.kind('12", Maxi-Single') == '12"'
    assert formats.kind("") == "LP"                       # old vinyl, nothing said
    assert formats.kind("Single") == "other"
    assert formats.kind("2xLP, Album, Club Edition") == "LP"   # sets and club editions
    assert formats.kind("2×LP, Comp") == "LP"
    assert formats.kind('12", EP') == '12"'
    assert formats.kind('7", 33 ⅓ RPM, Jukebox, Stereo') == '7"'  # a "little LP"


def test_only_vinyl_of_an_allowed_kind():
    v = lambda fmt, major: {"format": fmt, "major_formats": major}
    assert formats.version_ok(v("LP, Album", ["Vinyl"]), LP)
    assert not formats.version_ok(v('7", 45 RPM, Single', ["Vinyl"]), LP)
    assert formats.version_ok(v('7", 45 RPM, Single', ["Vinyl"]), FORTY_FIVES)
    for major in (["CD"], ["Cassette"], ["8-Track Cartridge"], ["Reel-To-Reel"],
                  ["File"], ["Flexi-disc"], ["Shellac"]):
        assert not formats.version_ok(v("Album", major), FORTY_FIVES)
    assert not formats.version_ok(v("LP, Album, Test Pressing", ["Vinyl"]), LP)
    rel = {"formats": [{"name": "Vinyl", "descriptions": ['7"', "45 RPM", "Single"]}]}
    assert not formats.release_ok(rel, LP) and formats.release_ok(rel, FORTY_FIVES)
    assert not formats.release_ok({"formats": [{"name": "CD", "descriptions": ["Album"]}]})


def _master(versions, asks):
    resp = {"/masters/9": [200, {"id": 9, "main_release": versions[0]["id"],
                                 "lowest_price": 0.5, "num_for_sale": 99}],
            "/masters/9/versions": [200, {"versions": versions}]}
    for vid, ask in asks.items():
        resp[f"/marketplace/stats/{vid}"] = [200, {
            "lowest_price": {"value": ask, "currency": "USD"}, "num_for_sale": 5}]
    return resp


def _ver(vid, fmt, major, have):
    return {"id": vid, "format": fmt, "major_formats": major,
            "stats": {"community": {"in_collection": have, "in_wantlist": 1}}}


def test_a_master_is_priced_from_its_lps_only(tmp_path):
    versions = [_ver(91, "Album", ["CD"], 900), _ver(92, '7", Single', ["Vinyl"], 800),
                _ver(93, "LP, Album", ["Vinyl"], 100), _ver(94, "LP, Album", ["Vinyl"], 50)]
    p = rank.Priced(0, "a", "b", "master", "9")
    rank.lookup(client(tmp_path, Fake(_master(versions, {91: 1.0, 92: 0.5, 93: 6.0,
                                                          94: 8.0}))),
                p, set(), acfg={"formats": LP})
    assert p.value == 6.0 and p.common_ids == ["93", "94"]


def test_a_master_with_no_lp_gets_no_price_not_its_cd_price(tmp_path):
    versions = [_ver(91, "Album", ["CD"], 900), _ver(92, '7", Single', ["Vinyl"], 800)]
    p = rank.Priced(0, "a", "b", "master", "9")
    rank.lookup(client(tmp_path, Fake(_master(versions, {91: 1.0, 92: 0.5}))), p, set(),
                acfg={"formats": LP})
    assert p.value is None and p.value_low is None and "no LP" in p.source
    q = rank.Priced(0, "a", "b", "master", "9")  # the 45s mode prices the single
    rank.lookup(client(tmp_path / "2", Fake(_master(versions, {91: 1.0, 92: 0.5}))), q,
                set(), acfg={"formats": FORTY_FIVES})
    assert q.value == 0.5


def test_a_single_release_is_not_priced(tmp_path):
    rel = {"/releases/7": [200, {"id": 7, "lowest_price": 3.0, "num_for_sale": 4,
                                 "community": {"have": 9, "want": 2},
                                 "formats": [{"name": "Vinyl", "descriptions": ['7"']}]}]}
    p = rank.Priced(0, "a", "b", "release", "7")
    rank.lookup(client(tmp_path, Fake(rel)), p, set(), acfg={"formats": LP})
    assert p.value is None and "not an LP" in p.source


MASTERS = """<masters>
<master id="1"><main_release>11</main_release><artists><artist><name>Floyd Cramer</name>
</artist></artists><title>Last Date</title><year>1960</year></master>
<master id="2"><main_release>21</main_release><artists><artist><name>Floyd Cramer</name>
</artist></artists><title>Last Date</title><year>1961</year></master>
<master id="3"><main_release>31</main_release><artists><artist><name>Floyd Cramer</name>
</artist></artists><title>Last Date Live</title><year>1999</year></master>
</masters>"""
REL = """<release id="{id}"><artists><artist><name>Floyd Cramer</name></artist></artists>
<title>{title}</title><formats><format name="{name}" qty="1"><descriptions>{d}</descriptions>
</format></formats><master_id>{m}</master_id></release>"""


def test_the_catalog_names_lps_not_singles_or_cds(tmp_path):
    d = lambda *ws: "".join(f"<description>{w}</description>" for w in ws)
    rels = [REL.format(id=11, title="Last Date", name="Vinyl", d=d('7"', "Single"), m=1),
            REL.format(id=21, title="Last Date", name="Vinyl", d=d("LP", "Album"), m=2),
            REL.format(id=31, title="Last Date Live", name="CD", d=d("Album"), m=3)]
    (tmp_path / "m.xml").write_text(MASTERS)
    (tmp_path / "r.xml").write_text("<releases>" + "".join(rels) + "</releases>")
    db = tmp_path / "c.db"
    catalog.build(db, tmp_path / "m.xml", tmp_path / "r.xml", log=lambda s: None)
    lps = catalog.connect(db, ["LP"])
    assert [c.id for c in lps.search("Floyd Cramer Last Date")] == [2]
    both = catalog.connect(db, ["LP", '7"'])
    assert {c.id for c in both.search("Floyd Cramer Last Date")} == {1, 2}
    assert catalog.connect(db).search("Floyd Cramer Last Date Live")[0].id == 3  # no filter
