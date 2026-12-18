"""The owner's catalog-number and name fixes, shown on the crate pages (offline)."""
import json
import sqlite3

import pytest

from crategoblin.price.discogs import DiscogsError
from crategoblin.web.fixes import Fixes, same_catno, split_fix
from crategoblin.web.verdicts import rkey

TIERS = {"bronze": 1, "silver": 5, "gold": 25}
ROWS = [  # release_id, master_id, artist, title, label, catno
    (1530016, 187024, "Crispian St. Peters", "The Pied Piper / Sweet Dawn My True Love", "Jamie", "1320"),
    (1530017, 187024, "Crispian St. Peters", "The Pied Piper / Sweet Dawn My True Love", "Jamie", "1320"),
    (9999999, 0, "Someone Else", "Another Song", "Jamie", "1320"),
    (5120430, 666178, "Ricky Nelson", "It's Late / Young World", "United Artists Records", "XW077"),
    (5120431, 666179, "Ricky Nelson", "Something Else", "United Artists Records", "XW007"),
    (1774449, 591501, "Brian Hyland", "The Joker Went Wild / I Can Hear The Rain", "Philips", "40377"),
    (3301144, 917122, "Eddie Fisher", "Here's My Souvenir Record From Coke Time", "RCA Victor", "CEP-6144X"),
]


def catalog(tmp_path):
    db = tmp_path / "catalog.db"
    c = sqlite3.connect(db)
    c.execute("create table releases (release_id integer primary key, master_id integer, "
              "artist text, title text, label text, catno text, country text, year integer)")
    c.execute("create virtual table releases_fts using fts5(artist, title, label, catno, "
              "content='releases', content_rowid='release_id', "
              "tokenize='unicode61 remove_diacritics 2')")
    c.executemany("insert into releases values (?, ?, ?, ?, ?, ?, '', 0)", ROWS)
    c.execute("insert into releases_fts(releases_fts) values ('rebuild')")
    c.commit()
    return db


class Fake:
    """Discogs, read-only: a release's lowest price, copies for sale, want and have."""
    def __init__(self, prices):
        self.prices, self.asked = prices, []

    def release(self, rid):
        self.asked.append(str(rid))
        if str(rid) not in self.prices:
            raise DiscogsError(404, f"/releases/{rid}")
        value, n = self.prices[str(rid)]
        return {"lowest_price": value, "num_for_sale": n,
                "community": {"want": 10, "have": 20}}


@pytest.fixture
def fixes(tmp_path):
    fake = Fake({"1530016": (4.0, 12), "5120430": (0.89, 18), "1774449": (0.5, 73),
                 "3301144": (0.39, 52)})
    return Fixes({"tiers": TIERS}, tmp_path, client=fake, cached=fake, catalog=catalog(tmp_path))


def rec(t, kind, id_, artist, title, catno="", value=0.26):
    return {"t": t, "kind": kind, "id": id_, "artist": artist, "title": title,
            "catno": catno, "value": value, "tier": "", "check": False}


def fix(r, verdict=1, catno=None, correction=None, kind=None, id_=None):
    return {rkey(r): {"verdict": verdict, "catno_fix": catno, "correction": correction,
                      "kind": kind or r["kind"], "id": id_ or r["id"]}}


def test_catalog_numbers_split_and_compare():
    assert split_fix("Jamie 1320") == ("Jamie", "1320")
    assert split_fix("United Artists XW077") == ("United Artists", "XW077")
    assert split_fix("45-R298") == ("", "45-R298")
    assert same_catno("F-55914", "55914") and same_catno("B-895", "895")
    assert not same_catno("45-R298", "45-R298-49")  # a trailing number could be another record
    assert not same_catno("XW077", "XW007") and not same_catno("1320", "13200")


def test_row_15_a_master_match_shows_jamie_1320_and_its_price(fixes):
    r = rec(60.6, "master", "187024", "Crispian St. Peters", "The Pied Piper", "J CSP 6")
    [out] = fixes.apply([r], fix(r, catno="Jamie 1320"), rkey)
    assert out["catno"] == "1320" and out["corrected"] == "Jamie 1320"
    assert out["fixed_url"].endswith("/release/1530016")       # the first entered of two
    assert out["value"] == 4.0 and out["for_sale"] == 12 and out["tier"] == "bronze"
    assert "first of 2 Discogs entries" in out["source"]
    assert out["corrected_was"]["catno"] == "J CSP 6" and r["catno"] == "J CSP 6"
    assert (out["kind"], out["id"]) == ("master", "187024")    # thumbs still find it


def test_row_16_the_reissue_under_another_master(fixes):
    r = rec(68.2, "master", "232149", "Ricky Nelson", "Young World", "XW007", value=0.13)
    [out] = fixes.apply([r], fix(r, catno="United Artists XW077"), rkey)
    assert out["catno"] == "XW077" and out["fixed_url"].endswith("/release/5120430")
    assert out["value"] == 0.89


def test_row_08_a_read_only_record(fixes):
    r = rec(3.8, "read", "t38", "Brian Hyland", "I Can Hear the Rain", "", value=None)
    [out] = fixes.apply([r], fix(r, catno="Philips 40377"), rkey)
    assert out["catno"] == "40377" and out["value"] == 0.5
    assert out["fixed_url"].endswith("/release/1774449")


def test_incorrect_with_a_number_names_the_release_and_without_one_shows_the_name(fixes):
    r = rec(72.2, "master", "630565", "Eddie Fisher", "Just Another Polka", "CS-8141X")
    corr = "Eddie Fisher With Hugo Winterhalter - Coke Time souvenir EP (RCA Victor CEP-6144X)"
    [out] = fixes.apply([r], fix(r, -1, correction=corr), rkey)
    assert out["catno"] == "CEP-6144X" and out["value"] == 0.39 and not out["check"]
    assert out["title"] == "Coke Time souvenir EP"
    [out] = fixes.apply([r], fix(r, -1, correction="Al Martino - Merry-Go-Round"), rkey)
    assert out["artist"] == "Al Martino" and out["value"] is None and not out.get("fixed_url")
    assert out["catno"] == ""  # the number read belonged to the wrong reading


def test_of_several_entries_the_pressing_the_app_matched_is_kept(fixes):
    r = rec(60.6, "release", "1530017", "Crispian St. Peters", "The Pied Piper", "J CSP 6")
    [out] = fixes.apply([r], fix(r, catno="Jamie 1320"), rkey)
    assert out["fixed_url"].endswith("/release/1530017") and "first of" not in out["source"]


def test_a_fix_of_a_moment_named_differently_now_is_left_out(fixes):
    r = rec(60.6, "master", "187024", "Crispian St. Peters", "The Pied Piper", "J CSP 6")
    [out] = fixes.apply([r], fix(r, catno="Jamie 1320", id_="999"), rkey)
    assert out is r


def test_pages_draw_from_the_cache_and_a_price_not_looked_up_says_so(tmp_path):
    fake = Fake({})
    f = Fixes({"tiers": TIERS}, tmp_path, client=fake, cached=fake, catalog=catalog(tmp_path))
    r = rec(68.2, "master", "232149", "Ricky Nelson", "Young World", "XW007")
    [out] = f.apply([r], fix(r, catno="XW077"), rkey)
    assert out["catno"] == "XW077" and out["value"] is None
    assert out["source"] == "price not looked up yet"


def test_the_crate_page_shows_the_fix_marked_as_yours(tmp_path):
    pytest.importorskip("fastapi")
    from crategoblin.web.worker import Worker
    from test_ratings import key
    from test_web import CFG, TestClient, create_app, stub_runner, upload
    fake = Fake({"5120430": (0.89, 18)})
    fx = Fixes({"tiers": TIERS}, tmp_path, client=fake, cached=fake, catalog=catalog(tmp_path))
    app = create_app(CFG, tmp_path, stub_runner, start_worker=False, fixes_src=fx)
    c = TestClient(app)
    job = upload(c)
    Worker(app.state.store, stub_runner).run_one()
    f = app.state.store.run_dir(job) / "ranked.json"
    rows = json.loads(f.read_text())
    rows[0].update(artist="Ricky Nelson", title="Young World", catno="XW007")
    f.write_text(json.dumps(rows))
    assert c.post(f"/jobs/{job}/rate", data={"rkey": key(rows[0]), "verdict": 1,
                                             "catno": "United Artists XW077"}).status_code == 200
    page = c.get(f"/jobs/{job}/results").text
    assert "Corrected by you" in page and "United Artists XW077" in page
    assert "app read XW007" in page and "discogs.com/sell/release/5120430" in page


# ---- Fix match: the owner picks the Discogs entry from the box's own catalog ----------

KINDS = [  # release_id, master_id, artist, title, label, catno, country, year, fmt
    (9794275, 140867, "Crystal Gayle", "When I Dream", "United Artists Records", "UA-LA858-H", "US", 1978, "LP"),
    (1228561, 140867, "Crystal Gayle", "When I Dream", "United Artists Records", "UA-LA858-H", "US", 1978, "LP"),
    (3322966, 402739, "Crystal Gayle", "When I Dream", "United Artists Records", "UA-X1288-Y", "US", 1978, '7"'),
    (2082264, 140867, "Crystal Gayle", "When I Dream", "United Artists Records", "UAG 30169", "UK", 1978, "LP"),
    (5000001, 350474, "Crystal Gayle", "Crystal", "United Artists Records", "UA-LA614-G", "US", 1976, "LP"),
]


def kinds_catalog(tmp_path):
    db = tmp_path / "catalog-kinds.db"
    c = sqlite3.connect(db)
    c.execute("create table masters (master_id integer primary key, artist text, title text, "
              "year integer, main_release_id integer, fmts text)")
    c.execute("create table releases (release_id integer primary key, master_id integer, "
              "artist text, title text, label text, catno text, country text, year integer, "
              "fmt text)")
    c.execute("create virtual table releases_fts using fts5(artist, title, label, catno, "
              "content='releases', content_rowid='release_id', "
              "tokenize='unicode61 remove_diacritics 2')")
    c.execute("create virtual table masters_fts using fts5(artist, title, content='masters', "
              "content_rowid='master_id', tokenize='unicode61 remove_diacritics 2')")
    c.executemany("insert into releases values (?, ?, ?, ?, ?, ?, ?, ?, ?)", KINDS)
    c.executemany("insert into masters values (?, ?, ?, ?, ?, ?)", [
        (140867, "Crystal Gayle", "When I Dream", 1978, 9794275, "LP"),
        (402739, "Crystal Gayle", "When I Dream", 1978, 3322966, '7"'),
        (350474, "Crystal Gayle", "Crystal", 1976, 5000001, "LP")])
    c.execute("insert into releases_fts(releases_fts) values ('rebuild')")
    c.execute("insert into masters_fts(masters_fts) values ('rebuild')")
    c.commit()
    return db


class FakeRel(Fake):
    def release(self, rid):
        d = super().release(rid)
        return {**d, "year": 1978, "genres": ["Rock"], "styles": ["Country Rock"],
                "community": {**d["community"], "rating": {"average": 4.2, "count": 30}}}


@pytest.fixture
def fm(tmp_path):
    fake = FakeRel({"9794275": (6.0, 40), "1228561": (8.0, 3), "3322966": (2.0, 9)})
    return Fixes({"tiers": TIERS}, tmp_path, client=fake, cached=fake, catalog=catalog(tmp_path),
                 kinds=kinds_catalog(tmp_path))


def test_fix_match_finds_albums_pressings_and_pasted_links(fm):
    from crategoblin.web.fixes import parse_ref
    got = fm.search("crystal gayle when i dream", "lp")
    assert got[0]["ref"] == "m140867" and got[0]["master"]        # the LP album first
    assert got[0]["release_id"] == "9794275" and got[0]["pressings"] == 3
    assert "m402739" in [c["ref"] for c in got]                   # the single, after it
    assert fm.search("crystal gayle when i dream", "45")[0]["ref"] == "m402739"
    assert [c["ref"] for c in fm.search("UAG 30169", "lp")] == ["r2082264"]  # a number: pressings
    assert fm.search("when i dre", "lp")[0]["ref"] == "m140867"   # as it is typed
    for link, want in (("https://www.discogs.com/release/1228561-Crystal-Gayle-When-I-Dream", "r1228561"),
                       ("https://www.discogs.com/sell/release/1228561", "r1228561"),
                       ("https://www.discogs.com/fr/master/140867-Crystal-Gayle", "m140867"),
                       ("https://www.discogs.com/sell/list?master_id=140867&format=Vinyl", "m140867"),
                       ("m140867", "m140867"), ("[r1228561]", "r1228561")):
        assert "".join(parse_ref(link)) == want, link
        assert fm.search(link, "lp")[0]["ref"] == want, link
    assert fm.search("", "lp") == [] and fm.search("zzzz qqqq", "lp") == []


def wrong(r, correction="", pick=None):
    return {rkey(r): {"verdict": -1, "correction": correction, "kind": r["kind"],
                      "id": r["id"], "catno_fix": None, "pick": pick}}


def wrongly_named():
    return {**rec(34.2, "master", "350474", "Crystal Gayle", "Crystal", value=1.0),
            "tier": "bronze", "gem": True, "gem_type": "loved", "keeper": 3.1, "art": "5000001",
            "want": 900, "have": 40, "pressing_ids": ["5000001"], "seen_before": "2 Dec",
            "flip": True}


def test_a_wrong_verdict_leaves_nothing_of_the_old_match_shown_as_fact(fm):
    from crategoblin.web.app import discogs_url
    r = wrongly_named()
    [named] = fm.apply([r], wrong(r, "Crystal Gale - When I Dream"), rkey)  # name only
    assert (named["artist"], named["title"]) == ("Crystal Gale", "When I Dream")
    for k in ("gem", "keeper", "art", "want", "have", "pressing_ids", "seen_before"):
        assert k not in named, k
    assert named["value"] is None and named["tier"] == "" and not named["flip"]
    assert discogs_url(named).startswith("https://www.discogs.com/search/?q=Crystal+Gale")
    fm.warm(r, wrong(r, pick="m140867")[rkey(r)])
    [picked] = fm.apply([r], wrong(r, "Crystal Gale - When I Dream", "m140867"), rkey)
    assert (picked["artist"], picked["title"]) == ("Crystal Gayle", "When I Dream")
    assert picked["value"] == 6.0 and picked["tier"] == "silver"   # its main pressing's price
    assert "master_id=140867" in discogs_url(picked) and "format_desc=LP" in discogs_url(picked)
    assert picked["keeper"] is not None and picked["rating"] == 4.2 and "gem" not in picked
    assert picked["corrected"] == "Crystal Gale - When I Dream"
    [exact] = fm.apply([r], wrong(r, "", "r1228561"), rkey)
    assert discogs_url(exact) == "https://www.discogs.com/sell/release/1228561"
    assert exact["catno"] == "UA-LA858-H"


def test_fix_match_saves_per_person_and_exports_the_picked_entry(tmp_path):
    pytest.importorskip("jwt")
    from crategoblin.web.access import Access
    from crategoblin.web.review import export
    from test_access import AUD, TEAM, certs
    from test_accounts import ALICE, BOB, runner
    from test_accounts import upload as up
    from test_web import TestClient, create_app
    fake = FakeRel({"9794275": (6.0, 40)})
    fx = Fixes({"tiers": TIERS}, tmp_path, client=fake, cached=fake, catalog=catalog(tmp_path),
               kinds=kinds_catalog(tmp_path))
    cfg = {"web": {"data_dir": "web", "chunk_mb": 10, "max_upload_mb": 5, "poll_seconds": 2,
                   "thumb_px": 40, "min_clip_seconds": 0, "max_active_jobs": 9},
           "video": {"analysis_fps": 10, "analysis_width": 320, "still_threshold": 12.0,
                     "merge_threshold": 14.0, "min_segment_seconds": 0.3, "best_frame_trim": 0.2}}
    app = create_app(cfg, tmp_path, runner, start_worker=False, fixes_src=fx,
                     access=Access(TEAM, AUD, fetch=certs))
    c = TestClient(app, base_url="http://127.0.0.1:8790")
    job = up(c, name="IMG_7.MOV", headers=ALICE)
    while app.state.worker.run_one():
        pass
    f = app.state.store.run_dir(job) / "ranked.json"
    rows = json.loads(f.read_text())
    rows[0].update(kind="master", id="350474", artist="Crystal Gayle", title="Crystal", check=False)
    f.write_text(json.dumps(rows))
    k = rkey(rows[0])
    got = c.get(f"/jobs/{job}/fixsearch", params={"q": "when i dream"}, headers=ALICE).json()
    assert got["results"][0]["ref"] == "m140867"
    assert c.get(f"/jobs/{job}/fixsearch", params={"q": "when i dream"},
                 headers=BOB).status_code == 404                       # not Bob's crate
    assert c.post(f"/jobs/{job}/rate", data={"rkey": k, "verdict": -1, "pick": "m140867",
                                             "correction": "Crystal Gayle - When I Dream"},
                  headers=ALICE).status_code == 200
    sheet = c.get(f"/jobs/{job}/sheet", params={"t": k}, headers=ALICE).text
    assert "Crystal Gayle" in sheet and "When I Dream" in sheet and "Corrected by you" in sheet
    assert "master_id=140867" in sheet and "master/350474" not in sheet
    assert c.post(f"/jobs/{job}/rate", data={"rkey": k, "verdict": -1, "pick": "m140867"},
                  headers=BOB).status_code == 404                      # nor Bob's verdict
    # a pasted link saved with Save is that entry too
    assert c.post(f"/jobs/{job}/rate", data={
        "rkey": k, "verdict": -1, "correction": "https://www.discogs.com/release/9794275-x"},
        headers=ALICE).status_code == 200
    n = export(app.state.store.root / "jobs.db" if hasattr(app.state.store, "root") else
               tmp_path / "web" / "jobs.db", app.state.store.run_dir(job), job, tmp_path / "k.csv")
    assert n == 1
    text = (tmp_path / "k.csv").read_text()
    assert "9794275" in text and "Crystal Gayle" in text and "When I Dream" in text


def test_wrong_with_no_name_yet_shows_nothing_of_the_match_as_fact(fm):
    r = {**wrongly_named(), "tells": ["Dearer: Apple Records EAS-80700, 1976 Japan"],
         "set": {"discs": 2}, "catnos": ["EAS-80700"]}
    [out] = fm.apply([r], wrong(r), rkey)
    assert out["wrong_only"] and out["value"] is None and out["tier"] == ""
    for k in ("gem", "keeper", "art", "want", "pressing_ids", "seen_before", "tells", "set",
              "catnos"):
        assert k not in out, k
    [again] = fm.apply([r], {}, rkey)                     # no verdict: as the app named it
    assert again["gem"] and again["value"] == 1.0


def test_right_with_a_picked_pressing_pins_it_and_keeps_the_gem(fm):
    from crategoblin.web.app import discogs_url
    r = {**rec(65.1, "master", "140867", "Crystal Gayle", "When I Dream", value=0.42),
         "gem": True, "gem_why": "a ruling", "check_pressing": True, "value_upside": 46.75,
         "tells": ["Dearer: Columbia DB 7834, 1966 UK"], "suggested": {"VG": 47.0}}
    fix = {rkey(r): {"verdict": 1, "kind": "master", "id": "140867", "correction": None,
                     "catno_fix": None, "pick": "r1228561"}}
    fm.warm(r, fix[rkey(r)])
    [out] = fm.apply([r], fix, rkey)
    assert not out["check_pressing"] and out["confirmed"]
    assert out["value"] == 8.0 and out["catno"] == "UA-LA858-H"      # that release's own price
    assert discogs_url(out) == "https://www.discogs.com/sell/release/1228561"
    assert out["gem"] and (out["artist"], out["title"]) == ("Crystal Gayle", "When I Dream")
    assert "tells" not in out and "suggested" not in out and "value_upside" not in out
    assert out["corrected"] == "the pressing: United Artists Records, UA-LA858-H, US, 1978"


def test_a_number_typed_for_a_record_discogs_lacks():
    import re

    from crategoblin.web.fixes import typed

    def note(t):
        return re.search(r"\(([^)]*\d[^)]*)\)\s*$", t)
    assert typed(note("Tango (Capitol EBF-182)")) == "EBF-182"
    assert typed(note("Tango (side 3)")) == "" and typed(None) == ""


def test_is_it_this_takes_the_entry_that_carries_the_number_read(fixes, monkeypatch):
    b = fixes.best("Ricky Nelson", "Something Else", "XW007", "United Artists", "45")
    assert b["catno"] == "XW007" and b["fits"] == ["catno", "label"]
    assert fixes.best("Ricky Nelson", "Something Else", "", "", "45")["fits"] == []
    assert fixes.best("Nobody", "zzqx", "", "", "45") is None and fixes.best("X", "", "1320", "") is None
    # the name alone leads to another entry: the one with the number is taken, if its name fits
    other, stranger = fixes.entry("r5120430", "45"), fixes.entry("r9999999", "45")
    both = [{**fixes._cand(e, False), "why": ""} for e in (stranger, other)]
    monkeypatch.setattr(fixes, "loose", lambda *a, **k: (both, {}))
    assert fixes.best("Ricky Nelson", "Something Else", "XW077", "", "45")["catno"] == "XW077"
    assert fixes.best("Ricky Nelson", "Something Else", "1320", "", "45")["catno"] == "XW007"


def test_wrong_then_a_record_of_the_same_name_is_another_record(fm):
    """Wilson Pickett's 1987 promo 12-inch "In The Midnight Hour", picked after Wrong on his
    1965 LP of that name: the 1965 album's art and scores go; the same album again stays."""
    r = {**wrongly_named(), "id": "777", "title": "When I Dream"}
    fm.warm(r, wrong(r, pick="r9794275")[rkey(r)])
    [other] = fm.apply([r], wrong(r, "Crystal Gayle - When I Dream", "r9794275"), rkey)
    assert other["renamed"] and "art" not in other and "gem" not in other
    assert other["value"] == 6.0 and other["fixed_release"] == "9794275"
    same = {**r, "id": "140867"}
    [kept] = fm.apply([same], wrong(same, "Crystal Gayle - When I Dream", "r9794275"), rkey)
    assert not kept.get("renamed") and kept["art"] == "5000001"
