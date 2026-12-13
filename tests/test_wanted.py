from crategoblin.price import wanted
from crategoblin.web.flow import badge


def test_wanted_score_prefers_few_haves_over_big_common_hits():
    hit = {"want": 1895, "have": 15287}           # a common chart single
    self_ = {"want": 365, "have": 393}            # Ronnie Self, Columbia 45
    few = {"want": 40, "have": 5}                 # too few wants to say anything
    assert wanted.score(self_) > wanted.score(hit)
    assert wanted.score(few) is None
    recs = wanted.annotate([dict(hit), dict(self_), {**self_, "check": True}])
    assert [r["mw_listed"] for r in recs] == [False, True, True]
    assert [r["mw_hot"] for r in recs] == [False, True, False]   # never on an unsure name


def test_wanted_word_comes_after_money_words():
    r = {"mw_hot": True}
    assert badge(r) == "IN DEMAND"
    assert badge({**r, "flip": True}) == "FLIP" and badge({**r, "quest": True}) == "WANTLIST"
    assert wanted.annotate([{"want": 365, "have": 393}], {"badge": False})[0]["mw_hot"] is False

