"""Side-by-side work must give the same answers as one-at-a-time work."""
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from crategoblin.identify import catalog, claude

FIX = Path(__file__).parent / "fixtures"


def _db(tmp_path):
    db = tmp_path / "catalog.db"
    catalog.build(db, FIX / "discogs_masters.xml", FIX / "discogs_releases.xml",
                  log=lambda s: None)
    return db


def test_prefetched_and_parallel_searches_match_plain_ones(tmp_path):
    db = _db(tmp_path)
    plain = catalog.sqlite3.connect(db)
    queries = ["Herb Alpert Tijuana Brass", "Tijuana Brass", "Richard Hewson Love Is",
               "Nothing Like This At All", "Love"]
    want = {q: catalog.search(plain, q, 10, 200, 90) for q in queries}
    cat = catalog.connect(db)
    cat.prefetch(queries, 10, 200, 90, workers=4)
    with ThreadPoolExecutor(4) as ex:
        got = dict(zip(queries, ex.map(lambda q: cat.search(q, 10, 200, 90), queries)))
    assert got == want
    assert any(want.values())
    # callers re-score their own copies without changing what others get
    q = next(q for q in queries if want[q])
    got[q][0].score = -1
    assert cat.search(q, 10, 200, 90) == want[q]


def test_meter_caps_hold_with_calls_in_flight():
    cfg = {"prices": {"m": {"input": 1.0, "output": 1.0}}, "max_usd_total": 100}
    meter = claude.Meter(cfg, cap_usd=1.0)
    worst = 0.3
    granted, lock = [], threading.Lock()

    def try_one(_):
        if meter.reserve(worst):
            with lock:
                granted.append(1)

    with ThreadPoolExecutor(8) as ex:
        list(ex.map(try_one, range(20)))
    assert len(granted) == 3  # 3 x 0.3 fits under $1, a 4th would not
    for _ in granted:
        meter.release(worst)
    assert abs(meter.reserved) < 1e-9 and meter.reserve(worst)


def test_partial_rankings_and_early_prices_leave_the_final_list_unchanged(tmp_path):
    from crategoblin.price import rank
    from crategoblin.price.warm import Warmer
    from test_price import FLIP, LIQ, TIERS, Fake, client

    preds = [
        {"t": 62.7, "artist": "Herb Alpert", "title": "S.R.O.", "master_id": "100"},
        {"t": 58.9, "artist": "Kitty Wells", "title": "Singing On Sunday", "release_id": "5001"},
    ]
    cfg = {"tiers": TIERS, "flip": FLIP, "liquidity": LIQ}
    plain = rank.price_run(client(tmp_path / "a", Fake()), preds, cfg, set())
    # fetch early in the background, then rank from the cache with partial lists
    fake = Fake()
    w = Warmer(client(tmp_path / "b", fake)).start()
    w.add(preds)
    w.stop(drain=True)
    assert w.done == 2
    seen, later = [], Fake()
    again = rank.price_run(client(tmp_path / "b", later), preds, cfg, set(),
                           partial=seen.append, every=1)
    assert later.urls == []  # everything was already fetched
    assert [p.__dict__ for p in again] == [p.__dict__ for p in plain]
    # every name at once, each "pricing…" until looked up; then one priced, one to go
    assert len(seen) == 2 and len(seen[0]) == 2 and all(p.pending for p in seen[0])
    assert sorted(bool(getattr(p, "pending", False)) for p in seen[1]) == [False, True]
    assert not any("pending" in p.__dict__ for p in again)  # nothing of it in ranked.json
