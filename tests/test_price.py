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
    assert "crategoblin" in fake.headers[0]["User-Agent"]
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
    assert (sro.want, sro.have, sro.hint) == (90, 5800, "sells slow")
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
    assert confidence(love, 1, CONF)[0] >= CONF["min"]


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
