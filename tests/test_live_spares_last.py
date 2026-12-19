"""Second pictures never go ahead of a first picture's price, and a closed crate's extras wait
while a crate is being filmed (2026-12-19 store replay)."""
from types import SimpleNamespace

from crategoblin.web.live import Live
from crategoblin.web.spare import ALT


def fake(unpriced, ended=True, busy=False):
    job = SimpleNamespace(id="j")
    return SimpleNamespace(jobs=lambda: [job], _state=lambda _id: {"unpriced": unpriced},
                           ended=lambda _id: ended, busy=lambda: busy)


def test_a_first_picture_waiting_for_its_price_holds_the_spares_back():
    assert Live._first_unpriced(fake([{"batch": 3, "seqs": [5, 6]}]))
    assert not Live._first_unpriced(fake([{"batch": 4, "seqs": [5 + ALT]}]))
    assert not Live._first_unpriced(fake([]))


def test_extras_wait_while_a_crate_is_filmed_or_a_still_waits():
    assert Live.filming(fake([], ended=False))
    assert Live.filming(fake([], ended=True, busy=True))
    assert not Live.filming(fake([], ended=True, busy=False))


def test_unsure_rows_are_looked_at_only_when_no_first_price_waits():
    from pathlib import Path

    from crategoblin.web.live import Live
    src = Path(Live.price_step.__code__.co_filename).read_text()
    assert "return self._look_later(runner)  # before the spares, after first prices" in src
