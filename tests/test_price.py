"""Discogs client and ranking, offline: a fake fetch replays recorded responses."""
import json
from pathlib import Path

import pytest

from crategoblin.price import discogs, rank

FIX = Path(__file__).parent / "fixtures" / "discogs_api.json"
CFG = {"cache_days": 7, "requests_per_minute": 60, "min_remaining": 3,
       "backoff_seconds": 10.0, "retries": 2}
TIERS = {"black": 0, "bronze": 1, "silver": 5, "gold": 10, "platinum": 15, "legendary": 20,
         "mythic": 50}
FLIP = {"hourly_rate": 30.0, "minutes_per_record": 30, "fee_rate": 0.13,
        "default_shelf_price": 1.0}
LIQ = {"adjust_ranking": True, "weight": 0.35, "cap": 1.0, "fast_at": 0.3,
       "fast_min_want": 50, "slow_at": -0.7}


class Fake:
    """Answers from the recorded fixture, keyed by URL path (query ignored)."""

    def __init__(self, extra: dict | None = None):
        self.responses = {**json.loads(FIX.read_text()), **(extra or {})}
        self.urls: list[str] = []
        self.headers: list[dict] = []

    def __call__(self, url, headers):
        self.urls.append(url)
        self.headers.append(headers)
        path = url.removeprefix(discogs.API).split("?")[0]
        status, body = self.responses.get(path, [404, {"message": "Resource not found."}])
        return status, {"X-Discogs-Ratelimit-Remaining": "50"}, json.dumps(body).encode()


def client(tmp_path, fake, sleeps=None):
    return discogs.Client(CFG, tmp_path / "cache", token="t0k3n", fetch=fake,
                          sleep=(sleeps.append if sleeps is not None else lambda s: None))


def test_get_caches_and_never_stores_the_token(tmp_path):
    fake = Fake()
    c = client(tmp_path, fake)
    assert c.master(100)["title"] == "S.R.O."
    assert c.master(100)["title"] == "S.R.O."
    assert len(fake.urls) == 1 and c.cache_hits == 1
    assert fake.headers[0]["Authorization"] == "Discogs token=t0k3n"
    ua = fake.headers[0]["User-Agent"]
    assert ua and "github" not in ua and "@" not in ua  # generic: no names or contacts
    for f in (tmp_path / "cache").iterdir():
        assert "t0k3n" not in f.read_text()


def test_refusals_are_cached_and_raised(tmp_path):
    fake = Fake()
    c = client(tmp_path, fake)
    for _ in range(2):
        with pytest.raises(discogs.DiscogsError) as e:
            c.price_suggestions(1001)
        assert e.value.status == 404 and "seller settings" in str(e.value)
    assert len(fake.urls) == 1


def test_retries_after_429_with_backoff(tmp_path):
    calls = []

    def fetch(url, headers):
        calls.append(url)
        if len(calls) == 1:
            return 429, {}, b"{}"
        return 200, {"X-Discogs-Ratelimit-Remaining": "59"}, b'{"username": "u"}'

    sleeps: list[float] = []
    c = discogs.Client(CFG, tmp_path / "c", token="x", fetch=fetch, sleep=sleeps.append)
    assert c.identity_username() == "u"
    assert len(calls) == 2 and 10.0 in sleeps


def test_no_token_means_no_request(tmp_path):
    fake = Fake()
    c = discogs.Client(CFG, tmp_path / "c", token="", fetch=fake)
    with pytest.raises(discogs.DiscogsError):
        c.master(100)
    assert fake.urls == []


def test_tier_and_flip():
    assert rank.tier(None, TIERS) == ""
    assert rank.tier(0.45, TIERS) == "black"
    assert rank.tier(0.99, TIERS) == "bronze"  # shown as $1
    assert rank.tier(9.6, TIERS) == "gold"  # shown as $10
    assert rank.tier(10, TIERS) == "gold"
    assert rank.tier(75, TIERS) == "mythic"
    # $15 of labour + $1 shelf: a $20 record nets 17.40 - 16 > 0, an $18 one does not
    assert rank.flip_profit(20, FLIP) == pytest.approx(1.4)
    assert rank.flip_profit(18, FLIP) < 0
    assert rank.flip_profit(None, FLIP) is None


def test_liquidity_hint_and_score():
    assert rank.liquidity(0, 0) == 0
    assert rank.liquidity(500, 4) == 1.0              # clipped
    assert rank.hint(120, rank.liquidity(120, 20), LIQ) == "sells fast"
    assert rank.hint(20, rank.liquidity(20, 10), LIQ) == ""       # too few wants to say
    assert rank.hint(3, rank.liquidity(3, 200), LIQ) == "sells slow"
    slow = rank.Priced(0, "a", "b", "master", "1", value=40.0, liquidity=-1.0)
    fast = rank.Priced(0, "a", "b", "master", "2", value=20.0, liquidity=1.0)
    assert rank.score(fast, LIQ) > rank.score(slow, LIQ)          # 27 vs 26
    off = {**LIQ, "adjust_ranking": False}
    assert rank.score(slow, off) > rank.score(fast, off)


def test_price_run_from_recorded_api(tmp_path):
    preds = [
        {"t": 62.7, "artist": "Herb Alpert", "title": "S.R.O.", "master_id": "100"},
        {"t": 63.5, "artist": "Herb Alpert", "title": "S.R.O.", "master_id": "100"},  # dup
        {"t": 58.9, "artist": "Kitty Wells", "title": "Singing On Sunday", "release_id": "5001"},
        {"t": 10.0, "artist": None, "title": None},                                  # unnamed
    ]
    cfg = {"tiers": TIERS, "flip": FLIP, "liquidity": LIQ}
    out = rank.price_run(client(tmp_path, Fake()), preds, cfg, quest_masters=set())
    assert [p.id for p in out] == ["100", "5001"]  # Quest first
    sro, kitty = out
    assert (kitty.value, kitty.tier, kitty.flip, kitty.hint) == (24.0, "legendary", True,
                                                                  "sells fast")
    assert (sro.value, sro.value_low, sro.for_sale) == (0.99, 0.25, 1182)
    assert (sro.want, sro.have) == (90, 5800)
    # "sells fast/slow" judges the pressings priced (1001: 59 wants, 80 for sale), not the
    # whole master (90 wants, 1182 for sale, mostly other pressings and formats)
    assert (sro.price_want, sro.price_for_sale, sro.hint) == (59, 80, "")
    assert sro.quest  # in the user's own want list, per the versions' user stats
    # Quest records come first even when cheaper
    assert rank.line(1, sro).split()[1] == "$1"


def test_line_is_one_short_line_unless_details():
    p = rank.Priced(83.0, "Kitty Wells", "Singing On Sunday", "release", "5001", value=24.0,
                    tier="legendary", flip=True, hint="sells fast", want=150, have=300,
                    for_sale=12, source="lowest asking price, this pressing")
    assert "\n" not in rank.line(1, p)
    assert "1:23" in rank.line(1, p) and "FLIP" in rank.line(1, p)
    d = rank.line(1, p, details=True)
    assert "want 150" in d and "for sale 12" in d and "discogs.com/release/5001" in d


CONF = {"guard": True, "min": 0.65, "ocr_min_score": 90, "tie_margin": 2, "min_fit": 70,
        "agree_bonus": 0.1,
        "penalty": {"weak_ocr": 0.3, "tie": 0.2, "self_titled": 0.5, "short_artist": 0.5,
                    "no_title": 0.5, "title_fit": 0.3, "no_artist": 0.5, "artist_fit": 0.45,
                    "claude_unsure": 0.5}}


def test_confidence_signals():
    from crategoblin.price.confidence import confidence
    sure = {"method": "vlm", "artist": "Burl Ives", "title": "Burl Ives",
            "vlm_read": {"artist": "BURL IVES", "title": "Burl Ives"}}
    assert confidence(sure, 1, CONF)[0] == 1.0          # self-titled, but both names read
    guess = {"method": "vlm", "artist": "Michael", "title": "Michael",
             "vlm_read": {"artist": "Michael", "title": ""}}
    c, why = confidence(guess, 1, CONF)
    assert c < CONF["min"] and "no title read" in why
    series = {"method": "vlm", "artist": "Music Treasures Philharmonic Symphony",
              "title": "Music Treasures Of The World",
              "vlm_read": {"artist": "", "title": "Music Treasures of the World"}}
    assert confidence(series, 2, CONF)[0] < CONF["min"]   # agreement doesn't rescue it
    comp = {"method": "vlm", "artist": "Various", "title": "Hymns Of Gold",
            "vlm_read": {"artist": "", "title": "Hymns of Gold"}}
    assert confidence(comp, 1, CONF)[0] == 1.0          # no artist to read on a compilation
    ocr_self = {"method": "ocr", "artist": "Tempo", "title": "Tempo", "score": 100.0}
    assert confidence(ocr_self, 1, CONF)[0] < CONF["min"]
    ocr = {"method": "ocr", "artist": "Roger Williams", "title": "Mr. Piano", "score": 100.0,
           "runner_up_score": None}
    assert confidence(ocr, 1, CONF)[0] == 1.0
    # a "Greatest Hits" title containing the artist is not self-titled
    hits = {"method": "ocr", "artist": "Earl Grant", "title": "Earl Grant's Greatest Hits",
            "score": 95.0}
    assert confidence(hits, 1, CONF)[0] == 1.0
    # Claude unsure of its pick, nothing read locally: the album is a guess
    seascape = {"method": "claude-sonnet", "artist": "Percy Faith & His Orchestra",
                "title": "Jealousy", "vlm_read": {"artist": "", "title": ""},
                "claude_read": {"artist": "Percy Faith and His Orchestra",
                                "title": "Jealousy", "confident": False}}
    c, why = confidence(seascape, 1, CONF)
    assert c < CONF["min"] and "title not read" in why
    # ... but a title the local model read keeps an unsure Claude pick in the list
    love = {**seascape, "artist": "The Richard Hewson Orchestra", "title": "Love Is...",
            "vlm_read": {"artist": "RICHARD", "title": "LOVE IS... LOVE IS..."},
            "claude_read": {"artist": "Richard Hewson Orchestra", "title": "Love Is...",
                            "confident": False}}
    # ... unless all the local read shares with the pick's artist is a first name: the
    # cover says "featuring Richard Roberts", not Hewson
    c, why = confidence(love, 1, CONF)
    assert c < CONF["min"] and "artist not read" in why
    # the right record, picked by a sure Claude from the same reading, stays sure
    roberts = {**love, "artist": "Richard Roberts, Patti Roberts, The World Action Singers",
               "claude_read": {"artist": "Richard Roberts", "title": "Love Is...",
                               "confident": True}}
    assert confidence(roberts, 1, CONF)[0] == 1.0
    hewson = {**love, "vlm_read": {"artist": "RICHARD HEWSON", "title": "LOVE IS..."}}
    assert confidence(hewson, 1, CONF)[0] >= CONF["min"]


def test_guard_moves_unsure_matches_below_and_trust_blocks_flip(tmp_path):
    preds = [
        {"t": 1.0, "method": "ocr", "artist": "Herb Alpert", "title": "S.R.O.",
         "score": 99.0, "master_id": "100"},
        {"t": 2.0, "method": "vlm", "artist": "Kitty Wells", "title": "Singing On Sunday",
         "vlm_read": {"artist": "", "title": "Singing On Sunday"}, "release_id": "5001"},
    ]
    trust = {"min_have": 20, "max_listings": 2}
    cfg = {"tiers": TIERS, "flip": FLIP, "liquidity": LIQ, "confidence": CONF,
           "price_trust": trust}
    out = rank.price_run(client(tmp_path, Fake()), preds, cfg, quest_masters=set())
    sro, kitty = out
    assert not sro.check and kitty.check and "no artist read" in kitty.why
    assert kitty.flip and kitty.trust == "ok"           # 300 own it
    assert sro.price_have == 3567 and sro.price_for_sale == 80
    off = {**cfg, "confidence": {**CONF, "guard": False}}
    out = rank.price_run(client(tmp_path, Fake()), preds, off, quest_masters=set())
    assert not any(p.check for p in out)
    lone = rank.Priced(0, "a", "b", "release", "9", value=30.0, price_have=4, price_for_sale=1)
    assert rank.price_trust(lone, trust) == "low"
    rank.finalize([lone], cfg)
    assert lone.tier == "legendary" and not lone.flip   # a lone ambitious price earns no FLIP


def test_fold_neighbours_keeps_one_of_two_masters_for_one_album():
    a = rank.Priced(47.0, "Arthur Fiedler, Boston Pops Orchestra", "Gaite Parisienne",
                    "master", "865334", value=5.22, conf=0.7)
    b = rank.Priced(47.9, "Boston Pops Orchestra, Arthur Fiedler",
                    "Offenbach Gaîté Parisienne", "master", "574303", value=23.95, conf=1.0)
    c = rank.Priced(48.8, "Ira Wright", "Gershwin Hits", "release", "1", value=6.99)
    out = [a, b, c]
    rank.fold_neighbours(out, 2.0)
    assert out == [b, c]


def test_possible_big_find_leads_the_check_group():
    cfg = {"tiers": TIERS, "flip": FLIP, "liquidity": {**LIQ, "adjust_ranking": False},
           "confidence": CONF, "price_trust": {"min_have": 20, "max_listings": 2}}
    sure = rank.Priced(1, "A", "Sure", "master", "1", value=3.0, conf=1.0)
    cheap = rank.Priced(2, "B", "Cheap", "master", "2", value=9.0, conf=0.3, why=["no title read"])
    big = rank.Priced(3, "C", "C", "master", "3", value=25.0, conf=0.3, why=["name only"])
    out = [sure, cheap, big]
    rank.finalize(out, cfg)
    assert out == [sure, big, cheap]
    assert big.big and not cheap.big
    assert rank.line(1, big).endswith("· name only")
    assert "no title read" not in rank.line(2, cheap)


def test_unknown_pressing_is_priced_as_a_common_copy_and_a_weak_match_gets_no_flip():
    """Julian Bream, Plays Bach (master 353424): Discogs' main pressing is a 1957 original
    asking $19.95 (one copy); the common 1970 Westminster Gold reissue asks $1."""
    vers = [  # (id, have, want, format, lowest ask, for sale)
        (10146453, 44, 20, "Vinyl", 19.95, 1), (1628538, 309, 21, "Vinyl", 1.0, 30),
        (4230032, 88, 7, "Vinyl", 4.0, 6), (3741566, 87, 17, "Vinyl", 6.0, 4),
        (9, 900, 50, "CD", 0.5, 40)]

    class FakeClient:
        def master(self, mid):
            return {"main_release": 10146453, "lowest_price": 0.5, "num_for_sale": 87}

        def get(self, path, params=None):
            return {"versions": [{"id": i, "major_formats": [f], "stats": {"community": {
                "in_collection": h, "in_wantlist": w}}} for i, h, w, f, _, _ in vers]}

        def marketplace_stats(self, rid):
            v = next(v for v in vers if v[0] == int(rid))
            return {"lowest_price": {"value": v[4]}, "num_for_sale": v[5]}

    p = rank.Priced(120.3, "Julian Bream", "Plays Bach", "master", "353424", conf=0.7,
                    why=["weak text match"])
    rank.lookup(FakeClient(), p, set())
    assert p.value == 1.0 and p.value_high == 19.95       # not the CD's $0.50
    assert p.source == "lowest asking price over the 3 most-owned pressings"
    assert rank.price_range(p) == "$1 to $20 depending on pressing"
    assert (p.price_have, p.price_want, p.price_for_sale) == (484, 45, 40)
    sure = rank.Priced(1, "A", "B", "master", "1", value=19.95, conf=1.0, want=100,
                       for_sale=10)
    weak = rank.Priced(2, "C", "D", "master", "2", value=21.0, conf=0.7, want=100,
                       for_sale=10)
    cfg = {"tiers": TIERS, "flip": FLIP, "liquidity": LIQ,
           "confidence": {**CONF, "flip_min": 0.8, "weak_rank": 0.75}}
    out = [weak, sure]
    rank.finalize(out, cfg)
    assert out == [sure, weak]                            # weak sits below a sure $20
    assert sure.flip and not weak.flip and not weak.check


def test_network_timeout_is_retried_not_fatal(tmp_path, monkeypatch):
    import urllib.request

    from crategoblin.price import discogs
    calls = []

    def slow(req, timeout=None):
        calls.append(1)
        raise TimeoutError("The read operation timed out")

    monkeypatch.setattr(urllib.request, "urlopen", slow)
    assert discogs.urllib_fetch("https://example.invalid/x", {})[0] == 599
    c = client(tmp_path, discogs.urllib_fetch)
    with pytest.raises(discogs.DiscogsError):
        c.get("/masters/1")
    assert len(calls) == 1 + c.cfg["retries"] + 1           # tried again, then given up
    assert not list(tmp_path.rglob("masters_*.json"))   # a failure is not cached


def test_a_dear_price_from_one_listing_or_an_unsure_match_waits_in_check():
    guard = {"min_value": 25, "rank": 0.25}
    cfg = {"tiers": TIERS, "flip": FLIP, "liquidity": LIQ, "confidence": {**CONF, "flip_min": 0.8},
           "price_trust": {"min_have": 20, "max_listings": 2}, "price_guard": guard}

    def rec(title, value, have, for_sale, conf=1.0):
        p = rank.Priced(t=1.0, artist="A", title=title, kind="release", id="1")
        p.value, p.price_have, p.price_for_sale, p.conf = value, have, for_sale, conf
        return p

    lone, solid, unsure, cheap = (rec("lone", 389.61, 1, 1, 0.7), rec("solid", 30.0, 500, 40),
                                  rec("unsure", 40.0, 500, 40, 0.7), rec("cheap", 3.0, 1, 1))
    out = [lone, solid, unsure, cheap]
    rank.finalize(out, cfg)
    assert lone.check and "price from one listing" in lone.why and not lone.big
    assert unsure.check and "unsure match" in unsure.why
    assert not solid.check and not cheap.check
    assert out[0] is solid


def test_a_find_whose_name_the_ocr_never_read_waits_in_check():
    from crategoblin.price import confidence as conf_mod
    big = {**CONF, "big_claim_read": True, "big_claim_value": 10, "big_claim_letters": 8,
           "big_claim_fit": 80}
    # "Ringo" named by the vision model on a Horns Of Plenty cover: nothing of it was read
    assert conf_mod.name_read("Ringo Starr", "Ringo", "FIORNS | Collectofs | Edition | dong",
                              big) is False
    assert conf_mod.name_read("Patti Page", "Today My Way", "STEREO | PattiPageTodayMyWay",
                              big) is True                    # words run together still count
    assert conf_mod.name_read("Petra", "Petra", "RA", big) is None  # too little read to say
    cfg = {"tiers": TIERS, "flip": FLIP, "liquidity": LIQ, "confidence": big}

    def rec(title, value, read, pressing=False):
        p = rank.Priced(t=1.0, artist="A", title=title, kind="release", id="1")
        p.value, p.name_read, p.check_pressing = value, read, pressing
        return p

    ringo, dear, seen, cheap = (rec("ringo", 1.0, False, True), rec("dear", 75.0, False),
                                rec("seen", 75.0, True), rec("cheap", 1.0, False))
    rank.finalize([ringo, dear, seen, cheap], cfg)
    assert ringo.check and "name not read on the cover" in ringo.why
    assert dear.check and not dear.flip
    assert not seen.check and not cheap.check               # read, or not a find at all
    off = {**cfg, "confidence": {**big, "big_claim_read": False}}
    again = rec("ringo", 1.0, False, True)
    rank.finalize([again], off)
    assert not again.check


def test_half_a_dollar_is_not_zero():
    assert rank.money(0.5) == "$1" and rank.money(0.49) == "<$1"


def test_release_details_come_from_the_dump_when_it_has_them(tmp_path):
    import gzip

    from crategoblin.identify import details
    from crategoblin.price import sets

    dump = tmp_path / "releases.xml.gz"
    with gzip.open(dump, "wt") as f:
        f.write('<releases><release id="7"><labels><label name="X" catno="X 1"/></labels>'
                '<formats><format name="Vinyl" qty="2" text="Gatefold"><descriptions>'
                '<description>LP</description></descriptions></format></formats>'
                '<master_id is_main_release="true">70</master_id><country>US</country>'
                '<tracklist><track><position>A1</position></track><track><position>B1'
                '</position><sub_tracks><track><position>B1a</position></track>'
                '</sub_tracks></track><track><position>C1</position></track>'
                '<track><position>D1</position></track></tracklist></release>'
                '<release id="8"><formats><format name="CD" qty="1"/></formats></release>'
                '</releases>')
    db = tmp_path / "details.db"
    assert details.build(db, dump, log=lambda s: None) == 1  # vinyl only
    fake = Fake({"/releases/9": [200, {"id": 9, "formats": [{"name": "Vinyl", "qty": "1"}]}]})
    c = client(tmp_path, fake)
    c.local = details.Local(db)
    r = c.details(7)
    assert not fake.urls and r["master_id"] == 70 and r["labels"][0]["catno"] == "X 1"
    assert [t["position"] for t in r["tracklist"]] == ["A1", "B1", "C1", "D1"]
    assert sets.info(r) == {"discs": 2, "box": False, "sides": ["A", "B", "C", "D"]}
    assert c.details(9)["id"] == 9 and len(fake.urls) == 1  # not in the dump: the API


def test_cache_lifetime_by_request_kind(tmp_path):
    c = discogs.Client({**CFG, "cache_days_for": {"/marketplace/stats/{id}": 2}},
                       tmp_path / "c", token="t")
    assert c.cache_days("/marketplace/stats/12") == 2
    assert c.cache_days("/masters/12/versions?page=1") == 7


def test_a_sibling_masters_main_release_comes_from_the_catalog(tmp_path):
    import sqlite3

    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE masters (master_id INTEGER, main_release_id INTEGER)")
    con.execute("INSERT INTO masters VALUES (100, 555)")
    fake = Fake()
    c = client(tmp_path, fake)
    assert rank._main_release(c, 100, con) == 555 and not fake.urls
    rank._main_release(c, 100, None)
    assert fake.urls and "/masters/100" in fake.urls[0]


def test_stats_from_the_release_answer_when_switched_on(tmp_path):
    fake = Fake({"/releases/5": [200, {"id": 5, "lowest_price": 10.75, "num_for_sale": 31}],
                 "/releases/6": [200, {"id": 6, "lowest_price": None, "num_for_sale": 0}]})
    c = discogs.Client({**CFG, "stats_from_release": True}, tmp_path / "c", token="t",
                       fetch=fake, sleep=lambda s: None)
    assert c.marketplace_stats(5) == {"lowest_price": {"value": 10.75, "currency": "USD"},
                                      "num_for_sale": 31, "blocked_from_sale": False}
    assert rank._money(c.marketplace_stats(6)["lowest_price"]) is None
    c.release(5)  # the rating's request is the same one, already answered
    assert len(fake.urls) == 2 and all("/releases/" in u for u in fake.urls)
