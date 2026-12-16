"""The pressing check, offline: Julian Bream, Plays Bach (master 353424), as recorded."""
from typing import ClassVar

import pytest

from crategoblin.price import pressing, rank

# (id, label, catno, released, country, format, have, want, lowest ask, for sale)
BREAM = [
    (10146453, "Westminster", "XWN 18428", "1957", "US", "LP, Album", 44, 20, 19.95, 1),
    (2994813, "Westminster", "XWN 18428", "1956", "Canada", "LP, Album, Mono", 42, 18, 9.0, 2),
    (8935940, "Westminster", "XWN 18428", "1957", "US", "LP, Album, Mono", 37, 17, 12.0, 3),
    (1628538, "Westminster Gold", "WGM-8113", "1970", "US", "LP, Album, Mono", 309, 21, 1.0,
     30),
    (7567737, "Westminster Gold", "WGM-8113", "1970", "Canada", "LP, Album, Mono", 55, 9,
     2.0, 4),
    (4230032, "Westminster", "WST 17062", "1969", "US", "LP, Album, Stereo", 88, 7, 4.0, 6),
    (3741566, "His Master's Voice", "HQM 1006", "1965", "UK", "LP, Mono", 87, 17, 6.0, 4),
    (8546048, "Westminster", "WST 14062", "", "US", "LP, Album, Stereo", 3, 8, 80.0, 1),
    (24518087, "MCA Westminster", "MCA-1", "2017", "US", "LP, Reissue", 30, 40, 40.0, 9),
]
CFG = {"enabled": True, "min_upside": 15.0, "want_ratio": 0.3, "min_want": 5,
       "candidates": 3, "ignore_after": 1990, "catno_ratio": 80, "label_ratio": 85,
       "identified_max": 4, "common_pressings": 3}
TRUST = {"min_have": 20, "max_listings": 2}


class Fake:
    requests = 0

    def master(self, mid):
        return {"main_release": 10146453, "lowest_price": 0.5, "num_for_sale": 87}

    def get(self, path, params=None):
        return {"versions": [{"id": v[0], "label": v[1], "catno": v[2], "released": v[3],
                              "country": v[4], "format": v[5], "major_formats": ["Vinyl"],
                              "stats": {"community": {"in_collection": v[6],
                                                      "in_wantlist": v[7]}}}
                             for v in BREAM]}

    def marketplace_stats(self, rid):
        v = next(v for v in BREAM if v[0] == int(rid))
        return {"lowest_price": {"value": v[8]}, "num_for_sale": v[9]}

    def release(self, rid):
        return {"formats": [{"name": "Vinyl", "descriptions": ["LP"],
                             "text": "Red label" if int(rid) == 10146453 else ""}]}

    SOLD: ClassVar[dict] = {10146453: 25.0, 1628538: 3.0}

    def price_suggestions(self, rid):
        v = self.SOLD.get(int(rid))
        return {"Very Good (VG)": {"currency": "USD", "value": v}} if v else {}


def bream():
    p = rank.Priced(120.3, "Julian Bream", "Plays Bach", "master", "353424", conf=0.7,
                    crop="crop_0120_0120.3s.jpg")
    rank.lookup(Fake(), p, set())
    return p


def run(p, reader=None):
    return pressing.check(Fake(), p, CFG, TRUST, reader, lambda r: r)


def test_unread_copy_goes_to_check_pressing_with_both_prices_and_tells():
    p = run(bream())
    # ranks by the original's sold-based price ($25 at VG), not its one $19.95 listing
    assert p.check_pressing and p.value == 1.0 and p.value_upside == 25.0
    assert p.upside_if == "if 1957 original"
    assert p.tells == ["Original: Westminster XWN 18428, 1957 US, Red label",
                       "Common: Westminster Gold WGM-8113, 1970 US, mono"]
    line = rank.line(1, p)
    assert "$1 common · $25 if 1957 original" in line
    assert [(e["name"], e["sold"], e["choice"]) for e in p.editions] == [
        ("1957 original", 25.0, "Westminster XWN 18428"),
        ("1970 reissue", 3.0, "Westminster Gold WGM-8113")]


def test_catalog_number_on_the_still_settles_it_as_the_common_reissue():
    p = run(bream(), reader=lambda p: {"catalog_number": "WDM-8113",   # a misread G
                                       "label": "WESTMINSTER GOLD SERIES"})
    assert not p.check_pressing and p.value == 1.0
    assert p.pressing == "pressing identified from catalog number WGM-8113"
    assert p.tells[1] == "Yours looks like: Westminster Gold WGM-8113, 1970 US, mono"


def test_catalog_number_of_the_original_prices_the_original():
    p = run(bream(), reader=lambda p: {"catalog_number": "XWN 18428", "label": "Westminster",
                                       "mono_or_stereo": "mono"})
    assert not p.check_pressing
    assert p.value == 9.0 and p.value_high == 12.0     # the mono XWN 18428s: $9, $12
    assert "catalog number XWN 18428" in p.source


def test_only_positive_evidence_counts():
    # nothing read, a banner that fits every pressing, a label most pressings share
    for read in ({}, {"mono_or_stereo": "mono"}, {"label": "Westminster"}):
        assert run(bream(), reader=lambda p, r=read: r).check_pressing


def test_candidates_skip_modern_reissues_and_untrusted_listings():
    ps = pressing.vinyl(Fake().get("")["versions"])
    common = {"1628538", "4230032", "3741566"}
    ids = [c.id for c in pressing.candidates(ps, common, CFG)]
    assert "24518087" not in ids                       # 2017: left out
    assert ids == ["10146453", "2994813", "8935940"]   # most wanted; 1956 is the earliest
    c = next(c for c in ps if c.id == "8546048")       # 3 owners, one listing at $80
    pressing.price(Fake(), c, TRUST)
    assert c.ask == 80.0 and not c.trusted


@pytest.mark.parametrize("read,catno,ok", [
    ("WDM-8113", "WGM-8113", True), ("WGM 8113", "WGM-8113", True),
    ("XWN 18428", "WGM-8113", False), ("8113", "WGM-8113", False), ("WGM-8114", "WGM-8113", False),
    ("", "WGM-8113", False), ("ABC", "", False)])
def test_catalog_number_match(read, catno, ok):
    assert pressing.catno_match(read, catno, 80) is ok


def test_pressing_group_sits_between_sure_and_unsure_by_upside():
    from test_price import FLIP, LIQ, TIERS
    cfg = {"tiers": TIERS, "flip": FLIP, "liquidity": LIQ,
           "confidence": {"min": 0.65, "guard": True}}
    sure = rank.Priced(1, "A", "B", "master", "1", value=3.0)
    small = rank.Priced(2, "C", "D", "master", "2", value=1.0, check_pressing=True,
                        value_upside=20.0)
    big = rank.Priced(3, "E", "F", "master", "3", value=2.0, check_pressing=True,
                      value_upside=60.0)
    unsure = rank.Priced(4, "G", "H", "master", "4", value=50.0, conf=0.4)
    out = [unsure, small, big, sure]
    rank.finalize(out, cfg)
    assert out == [sure, big, small, unsure]


def test_a_catalog_number_shared_by_many_repressings_still_settles_it():
    many = [(9000 + i, "Westminster Gold", "WGM-8113", "1971", "US", "LP, Mono", 10, 1, 1.5,
             3) for i in range(6)]
    BREAM.extend(many)
    try:
        p = run(bream(), reader=lambda p: {"catalog_number": "WGM-8113"})
        assert not p.check_pressing and p.value == 1.0   # the 309-owner one still priced
    finally:
        del BREAM[-len(many):]


# Logos, Firesides And Guitars (master 753633), as recorded 2026-12-14: a private press
# original and one reissue 40 years later; the album has too few pressings for "the 3
# most-owned are the common copies" to leave the original out.
LOGOS = [
    (7438624, "Audio House", "AHSPL 113L74", "1974", "US", "LP, Album", 35, 143, 200.0, 1),
    (5514169, "Out-Sider", "OSR025", "2014", "Spain", "LP, Album, Reissue, Remastered",
     79, 37, 10.75, 32),
]
SCARCE = {**CFG, "reissue_gap": 15, "scarce_have_ratio": 0.6, "scarce_want_ratio": 2.0,
          "scarce_min_want": 25}


class FakeLogos(Fake):
    rows = tuple(LOGOS)

    def master(self, mid):
        return {"main_release": 7438624, "lowest_price": 10.75, "num_for_sale": 33}

    def get(self, path, params=None):
        return {"versions": [{"id": v[0], "label": v[1], "catno": v[2], "released": v[3],
                              "country": v[4], "format": v[5], "major_formats": ["Vinyl"],
                              "stats": {"community": {"in_collection": v[6],
                                                      "in_wantlist": v[7]}}}
                             for v in self.rows]}

    def marketplace_stats(self, rid):
        v = next(v for v in self.rows if v[0] == int(rid))
        return {"lowest_price": {"value": v[8]} if v[8] else None, "num_for_sale": v[9]}

    def release(self, rid):
        return {"formats": [{"name": "Vinyl", "descriptions": ["LP"], "text": ""}]}

    SOLD: ClassVar[dict] = {7438624: 222.35, 5514169: 10.65}  # Discogs' suggestions at VG, 2026-12-14


def logos(fake):
    p = rank.Priced(91.2, "Logos", "Firesides And Guitars", "master", "753633", conf=1.0)
    rank.lookup(fake, p, set())
    return pressing.check(fake, p, SCARCE, TRUST, None, lambda r: r)


def test_a_scarce_original_is_an_upside_even_when_the_album_has_two_pressings():
    p = logos(FakeLogos())
    assert p.check_pressing and p.value == 10.75            # the reissue's price stays the value
    assert p.value_upside == 222.35 and p.reissue_note == "2014 reissue"   # sold-based
    assert p.upside_if == "if 1974 original"
    assert p.tells[0].startswith("Original: Audio House AHSPL 113L74, 1974")
    assert [(e["name"], e["choice"], e["sold"], e["ask"], e["for_sale"]) for e in p.editions] == [
        ("1974 original", "Audio House AHSPL 113L74", 222.35, 200.0, 1),
        ("2014 reissue", "Out-Sider OSR025", 10.65, 10.75, 32)]


def test_a_scarce_original_with_nothing_for_sale_still_goes_to_check_pressing():
    class NoneForSale(FakeLogos):
        rows = ((*LOGOS[0][:8], None, 0), LOGOS[1])
    p = logos(NoneForSale())
    assert p.check_pressing and p.value == 10.75 and p.value_upside == 222.35


def test_a_plentiful_original_is_left_alone():
    class Plenty(FakeLogos):
        rows = ((*LOGOS[0][:6], 500, 30, 12.0, 40), LOGOS[1])
    p = logos(Plenty())
    assert not p.check_pressing


def test_one_dear_listing_never_flags_without_sales():
    """No sold-based figure: an asking price counts only from several copies."""
    class NoSales(FakeLogos):
        SOLD: ClassVar[dict] = {}
    assert not logos(NoSales()).check_pressing          # 1 copy at $200: not enough

    class Several(FakeLogos):
        SOLD: ClassVar[dict] = {}
        rows = ((*LOGOS[0][:8], 150.0, 3), LOGOS[1])
    p = logos(Several())
    assert p.check_pressing and p.value_upside == 150.0


def test_a_dear_edition_with_few_wants_is_not_flagged():
    class FewWants(FakeLogos):
        rows = ((*LOGOS[0][:6], 35, 4, 200.0, 1), LOGOS[1])
    assert not logos(FewWants()).check_pressing


def test_editions_in_one_tier_are_not_flagged():
    class Close(FakeLogos):
        SOLD: ClassVar[dict] = {7438624: 18.0, 5514169: 10.65}
    assert not logos(Close()).check_pressing


def test_a_foreign_promo_is_a_long_shot_unless_the_video_says_so():
    from crategoblin.price.pressing import Pressing, long_shot, long_shot_seen
    cfg = {"home_countries": ["US"], "long_shot_formats": ["Promo", "Test Pressing", "Misprint"]}
    uk_promo = Pressing("7864247", "Columbia", "DB 7834", 1966, "UK", '7", 45 RPM, Single, Promo', 6, 17)
    us = Pressing("1", "Audio House", "AHSPL 113L74", 1974, "US", "LP, Album", 10, 143)
    ca_mis = Pressing("2", "Capitol", "5579", 1966, "Canada", '7", Single, Misprint', 4, 5)
    assert long_shot(uk_promo, cfg) and long_shot(ca_mis, cfg)
    assert not long_shot(us, cfg)                      # a US original is never touched
    assert not long_shot(uk_promo, {})                 # off with no home country
    assert long_shot_seen(uk_promo, "MADE IN GT. BRITAIN", [])
    assert not long_shot_seen(uk_promo, "CAPITOL 5579 WOMAN", [{"label": "Capitol"}])


def test_an_edition_under_the_least_gap_costs_one_request():
    """$15 is the least gap that counts: a suggested price below it settles the pair, and only
    an edition with no suggested price has its listings read."""
    from crategoblin.price import pressing as P

    class Asked:
        def __init__(self, vg=None, ask=None):
            self.vg, self.ask, self.calls = vg, ask, []

        def price_suggestions(self, rid):
            self.calls.append("suggested")
            return {"Very Good (VG)": {"value": self.vg, "currency": "USD"}} if self.vg else {}

        def marketplace_stats(self, rid):
            self.calls.append("listings")
            return {"lowest_price": {"value": self.ask} if self.ask else None, "num_for_sale": 4}

    cfg, trust = {"sold_gap_min": 15.0, "sold_grade": "VG"}, {"min_have": 0, "max_listings": -1}
    for vg, ask, worth, calls in [(14.99, None, False, ["suggested"]), (15.0, None, True, ["suggested"]),
                                  (None, 14.0, False, ["suggested", "listings"]),
                                  (None, 40.0, True, ["suggested", "listings"]),
                                  (None, None, False, ["suggested", "listings"])]:
        c = Asked(vg, ask)
        q = P.Pressing(id="1", year=1965, country="US", label="A", catno="1", fmt="LP", have=9, want=90)
        assert (P.worth(c, q, trust, cfg), c.calls) == (worth, calls)
