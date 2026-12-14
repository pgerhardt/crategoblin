"""Two-pass pricing: rough prices first, full lookups only where they can matter."""
import random
import sqlite3

import pytest

from crategoblin.price import album, rank
from test_price import FLIP, LIQ, TIERS, Fake, client

N = 40


def world(seed=7):
    """N masters with random prices and demand; master i's main pressing is 1000+i."""
    rnd = random.Random(seed)
    resp, rows = {}, []
    for i in range(1, N + 1):
        v = round(rnd.choice([0.3, 0.8, 1.5, 3, 6, 12, 25, 60]) * rnd.uniform(0.7, 1.3), 2)
        fs, want = rnd.randint(0, 60), rnd.randint(0, 400)
        resp[f"/masters/{i}"] = [200, {"lowest_price": v * 0.6, "num_for_sale": fs,
                                       "main_release": 1000 + i}]
        resp[f"/masters/{i}/versions"] = [200, {"versions": [{"id": 1000 + i, "format": "LP", "stats": {
            "community": {"in_wantlist": want, "in_collection": rnd.randint(5, 900)}}}]}]
        resp[f"/marketplace/stats/{1000 + i}"] = [200, {
            "lowest_price": {"value": v, "currency": "USD"}, "num_for_sale": fs}]
        rows.append((i, f"Artist {i}", f"Title {i}", 1960, 1000 + i))
    # two of them are one album named twice a second apart (folded into one record)
    rows[1] = (2, "Artist 1", "Title 1", 1960, 1002)
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE masters (master_id, artist, title, year, main_release_id)")
    con.executemany("INSERT INTO masters VALUES (?,?,?,?,?)", rows)
    preds = [{"t": 5.0 * i, "artist": rows[i - 1][1], "title": rows[i - 1][2],
              "master_id": str(i), "method": "ocr", "score": 100} for i in range(1, N + 1)]
    preds[1]["t"] = 6.0
    return resp, con, preds


def cfg(two):
    return {"tiers": TIERS, "flip": FLIP, "liquidity": LIQ,
            "album": {"enabled": True}, "two_pass": {"enabled": two, "top": 10}}


@pytest.mark.parametrize("seed", range(1, 7))
def test_two_pass_keeps_the_top_and_flips_with_fewer_requests(tmp_path, monkeypatch, seed):
    monkeypatch.setattr(album, "siblings", lambda con, mid, cfg: [int(mid)])
    resp, con, preds = world(seed)
    full_fetch, two_fetch = Fake(resp), Fake(resp)
    full = rank.price_run(client(tmp_path / "a", full_fetch), preds, cfg(False), set(),
                          con=con)
    seen = []
    two = rank.price_run(client(tmp_path / "b", two_fetch), preds, cfg(True), set(),
                         con=con, partial=seen.append, every=100)
    key = [(p.id, p.value, p.tier, p.flip, p.hint, round(p.score, 6)) for p in full[:10]]
    assert [(p.id, p.value, p.tier, p.flip, p.hint, round(p.score, 6))
            for p in two[:10]] == key
    assert {p.id for p in full if p.flip} == {p.id for p in two if p.flip}
    rough = [p for p in two if p.rough]
    assert rough and not any(p.flip or p.big or p.hint for p in rough)
    assert all(p.value < rank.flip_line(FLIP) for p in rough)
    assert len(two_fetch.urls) < len(full_fetch.urls)
    # the first snapshot after pass 1 is the full rough list
    assert all(p.pending for p in seen[0])  # first: every name, prices on their way
    assert len(seen[1]) == N - 1 and all(p.rough for p in seen[1])  # one album folded


def test_album_records_are_always_looked_up_in_full(tmp_path, monkeypatch):
    monkeypatch.setattr(album, "siblings",
                        lambda con, mid, cfg: [int(mid), int(mid) % N + 1])
    resp, con, preds = world()
    two = rank.price_run(client(tmp_path, Fake(resp)), preds, cfg(True), set(), con=con)
    assert not any(p.rough for p in two)
