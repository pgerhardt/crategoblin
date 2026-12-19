"""A past visit to a shop that prices its records says how its prices sit against online
ones, and lists the records it asks least for (2026-12-19)."""
import pytest

pytest.importorskip("fastapi")
from types import SimpleNamespace

from crategoblin.web.flow import Flow


def row(title, shop, online, **k):
    return {"r": {"title": title, "store_price": shop, "value": online, **k}}


def test_the_shop_against_online_and_its_cheapest_records():
    f = SimpleNamespace(web={"shop_baseline_min": 4, "shop_baseline_near": 1.5,
                             "shop_baseline_list": 8})
    rows = [row("A", 10, 2), row("B", 8, 2), row("C", 3, 8.6), row("D", 6, 5),
            row("E", 12, 2), row("unsure", 1, 50, check=True), row("no shop price", None, 9)]
    got = Flow.shop_baseline(f, rows)
    assert got["n"] == 5 and got["times"] == 4.0          # 5, 4, 0.35, 1.2, 6: median 4
    assert (got["shop"], got["online"]) == (39, 19.6)
    assert [x["r"]["title"] for x in got["low"]] == ["C", "D"]
    assert Flow.shop_baseline(f, rows[:3]) is None          # too few to say
