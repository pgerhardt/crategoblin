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
