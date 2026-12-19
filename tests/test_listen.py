"""Good listen (early version): ranked by rating, not price."""
from crategoblin.price import listen, rank
from test_price import Fake, client

CFG = {"enabled": True, "m": 10, "prior": 3.7, "want_weight": 0.15}


def test_many_votes_beat_a_few_perfect_ones():
    assert listen.score(4.4, 400, 0, CFG) > listen.score(5.0, 2, 0, CFG)
    assert listen.score(0, 0, 0, CFG) == 3.7                 # no votes: the prior
    assert listen.score(4.0, 50, 1000, CFG) > listen.score(4.0, 50, 0, CFG)  # wanted


def test_a_master_is_rated_by_its_most_owned_lp(tmp_path):
    fake = Fake({"/releases/77": [200, {"id": 77, "community": {
        "rating": {"average": 4.5, "count": 90}, "want": 10, "have": 300}}]})
    p = rank.Priced(0, "a", "b", "master", "9", want=120, common_ids=["77", "78"])
    listen.rate(client(tmp_path, fake), p, CFG)
    assert (p.rating, p.votes) == (4.5, 90)
    assert p.good_listen == listen.score(4.5, 90, 120, CFG)
    q = rank.Priced(0, "a", "b", "master", "10")              # no LP priced: not rated
    listen.rate(client(tmp_path, fake), q, CFG)
    assert q.good_listen is None


def test_an_album_everyone_owns_is_not_lifted_on_popularity_and_compilations_rate_lower():
    cfg = {"m": 10, "prior": 3.7, "want_weight": 0.15}
    plain = listen.score(4.2, 500, 2000, cfg)
    assert listen.score(4.2, 500, 2000, cfg, 2000) == plain            # as many want as own
    assert listen.score(4.2, 500, 2000, cfg, 40000) < plain            # owned everywhere
    assert listen.score(4.2, 500, 2000, cfg, 500) > plain              # more want than own
    assert listen.score(4.2, 500, 2000, cfg, 0) == plain               # owners not counted
    assert listen.score(4.2, 500, 2000, cfg, 2000, True) == round(plain - 0.2, 3)
