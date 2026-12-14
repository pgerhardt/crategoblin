"""Discogs price suggestions: fetched only for the pressings that matter, a refusal is
retried at most once an hour and switches on by itself (offline, recorded answers)."""
import json
from pathlib import Path
from types import SimpleNamespace

from crategoblin.price import suggest
from crategoblin.price.discogs import Client

FX = Path(__file__).parent / "fixtures" / "suggest"
CFG = {"requests_per_minute": 6000, "min_remaining": 0, "backoff_seconds": 0, "retries": 0,
       "cache_days": 30}
REFUSED = json.dumps({"message": "You must fill out your seller settings first."}).encode()


def fake(answers: dict, calls: list):
    def fetch(url, headers):
        calls.append(url)
        rid = url.rsplit("/", 1)[1]
        if answers.get("refuse"):
            return 404, {}, REFUSED
        f = FX / f"price_suggestions_{rid}.json"
        return (200, {}, f.read_bytes()) if f.exists() else (200, {}, b"{}")
    return fetch


def logos():
    return SimpleNamespace(check=False, check_pressing=True, upside_id="7438624",
                           common_id="5514169", pressing_ids=["5514169"], upside_year=1974,
                           reissue_note="2014 reissue", suggested={})


def test_logos_original_and_reissue(tmp_path):
    calls = []
    c = Client(CFG, tmp_path / "discogs_api", token="t", fetch=fake({}, calls), sleep=lambda s: 0)
    p, plain = logos(), SimpleNamespace(check=False, check_pressing=False, pressing_ids=[],
                                        suggested={})
    suggest.suggest_pass(c, [p, plain], {"enabled": True})
    assert len(calls) == 2                           # the two pressings, nothing for a plain row
    assert p.suggested["7438624"]["NM"] == 420.0 and p.suggested["7438624"]["VG+"] == 321.18
    assert p.suggested["5514169"]["VG+"] == 15.38 and not plain.suggested
    r = {**vars(p)}
    assert suggest.lines(r) == ["1974 original: VG+ $321 · NM $420 · VG $222",
                                "2014 reissue: VG+ $15 · NM $20 · VG $11"]


def test_a_refusal_is_retried_hourly_then_switches_on(tmp_path):
    calls, ans = [], {"refuse": True}
    t = [1000.0]
    c = Client(CFG, tmp_path / "discogs_api", token="t", fetch=fake(ans, calls), sleep=lambda s: 0)
    s = suggest.Suggester(c, {"retry_minutes": 60}, now=lambda: t[0])
    assert s.get("7438624") is None and len(calls) == 1
    assert "seller settings" in json.loads(s.state.read_text())["message"]
    t[0] += 1800
    assert s.get("7438624") is None and len(calls) == 1   # not asked again within the hour
    ans["refuse"] = False
    t[0] += 1801
    assert s.get("7438624")["NM"] == 420.0 and len(calls) == 2  # the refusal was not cached
    assert "refused_at" not in json.loads(s.state.read_text())


def test_unsure_rows_are_not_looked_up(tmp_path):
    calls = []
    c = Client(CFG, tmp_path / "discogs_api", token="t", fetch=fake({}, calls), sleep=lambda s: 0)
    p = logos()
    p.check = True
    suggest.suggest_pass(c, [p], {"enabled": True})
    assert not calls and not p.suggested


def test_suggestions_work_in_the_live_worker(tmp_path, monkeypatch):
    """The live worker swaps discogs.Client for a caching factory (cli._keep_open); a module
    imported after that held the factory, and every live batch with a Check pressing row
    failed on isinstance (2026-12-14 smoke test)."""
    from crategoblin.price import discogs
    c = Client(CFG, tmp_path / "discogs_api", token="t", fetch=fake({}, []), sleep=lambda s: 0)
    monkeypatch.setattr(discogs, "Client", lambda *a, **k: c)
    monkeypatch.setattr(suggest, "Client", discogs.Client)  # as imported after the swap
    assert isinstance(suggest.for_client(c, {"enabled": True}), suggest.Suggester)
