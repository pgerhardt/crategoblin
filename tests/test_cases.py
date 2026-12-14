"""The regression cases (eval/cases) pass offline, and fail when what they guard breaks."""
import copy
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from crategoblin import cases, config

ROOT = Path(__file__).resolve().parents[1]
CFG = config.load(ROOT / "config.toml")
ALL = {c["id"]: c for c in cases.load(ROOT)}


def test_there_is_a_case_of_each_kind():
    assert {c["kind"] for c in ALL.values()} == set(cases.KINDS)
    for c in ALL.values():
        for k in ("job", "t", "said_then", "truth", "who", "when", "expect"):
            assert k in c, (c["id"], k)
    assert ALL["logos-firesides-and-guitars"]["ruling"] == "suspected"


@pytest.mark.parametrize("cid", sorted(c for c in ALL if not ALL[c].get("open")))
def test_case_passes(cid):
    ok, bad = cases.run(ROOT, CFG, ALL[cid])
    assert ok, bad


def test_the_cases_catch_what_they_guard():
    off = copy.deepcopy(CFG)
    off["pressing"]["reissue_gap"] = 0            # no scarce-original rule: Logos missed
    ok, bad = cases.run(ROOT, off, ALL["logos-firesides-and-guitars"])
    assert not ok and any("check_pressing" in b for b in bad)
    off = copy.deepcopy(CFG)
    off["pressing"]["identify_always"] = False    # pressing found only with a dearer one
    off.setdefault("singles", {}).setdefault("pressing", {})["identify_always"] = False
    ok, _ = cases.run(ROOT, off, ALL["steve-lawrence-pretty-blue-eyes"])
    assert not ok


def test_the_stitched_name_case_catches_the_old_gate(monkeypatch):
    from crategoblin.identify import vlm

    monkeypatch.setattr(vlm, "stitched", lambda *a: False)
    ok, bad = cases.run(ROOT, CFG, ALL["john-gary-williams"])
    assert not ok and any("named_as_picked" in b for b in bad)


@pytest.mark.parametrize("cid", sorted(c for c in ALL if ALL[c].get("open")))
def test_open_cases_run(cid):
    """A known miss (open = true) runs from its fixture; it need not pass yet."""
    cases.run(ROOT, CFG, ALL[cid])
