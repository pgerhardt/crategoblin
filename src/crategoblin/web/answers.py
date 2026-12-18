"""Is every stored answer the one shown? Read from the same rows the pages draw.

pmg, 2026-12-15: "I think I confirmed logos like 4 times now. Why is it not confirming". The
answer was stored; some screens were drawn without it. `check` goes through every answer of a
person (Right, Wrong, Hold, a pressing choice) and says which one a screen would not show, and
whether a visit's card agrees with its list. The smoke test runs it on a copy of the live data.
"""
from __future__ import annotations

import re

from rapidfuzz import fuzz, utils

from crategoblin.web import upside, verdicts


def check(flow, owner: str) -> tuple[int, list[str], list[str]]:
    """(answers looked at, those not shown as given, those with no row to show them on: a
    re-run names that moment differently or no longer sees it)."""
    n, bad, orphans = 0, [], []
    for job, v, c in flow.visits.finished_jobs(owner):
        rows = flow.ranked(job)
        recs = {verdicts.rkey(x["r"]): x["r"] for x in _rows(flow, owner, job, v, c)}
        here = {verdicts.rkey(r): (r.get("kind"), str(r.get("id"))) for r in rows}
        gone = {k for k, m in flow.store.marks(owner, job.id, "row").items()
                if m["value"] in verdicts.ROW_GONE}
        marks = {k: m["value"] for k, m in flow.store.marks(owner, job.id, "pressing").items()}
        where = f"{job.name} {job.id}"
        n += len(marks)
        bad += [f"{where} {x} (pressing)" for x in upside.unshown(
            list(recs.values()), marks, verdicts.rkey)]
        orphans += [f"{where} {k} pressing {m}" for k, m in marks.items() if k not in here]
        for k, d in flow.store.reviewed(owner, job.id).items():
            if not d.get("verdict"):
                continue
            n += 1
            said = f"{where} {k} verdict {d['verdict']}"
            if here.get(k) != (d.get("kind"), str(d.get("id"))):
                orphans.append(said)
            elif k not in gone and not (_shown(recs.get(k), d["verdict"])
                                        and named(recs[k], d)):
                bad.append(f"{said}: {(recs.get(k) or {}).get('title')}")
    for v in flow.visits.all(owner):  # the card and the list are one
        card = flow.visit_card(v)["best"]
        first = next((x["r"] for x in flow.visit_records(owner, v)["sure"]
                      if not x["r"].get("check") and not x["r"].get("wrong_only")
                      and x["r"].get("kind") != "read"), None)
        if (card and (card["id"], card.get("value"))) != (first and (first["id"], first.get("value"))):
            bad.append(f"visit {v.id}: the card and the list differ")
    return n, bad, orphans


def _rows(flow, owner: str, job, v, c) -> list[dict]:
    recs = flow.ranked(job)
    rated = flow.store.ratings(owner, job.id, {
        verdicts.rkey(r): (r["kind"], str(r["id"])) for r in recs})
    recs = flow.fixed(owner, job, verdicts.apply(recs, rated))
    upside.annotate(recs, flow.pcfg, flow.tiers, flow.min_tier)
    return [{"r": r} for r in recs]


def named(r: dict, d: dict) -> bool:
    """A row the owner renamed shows their name, not the app's old one."""
    said = re.sub(r"\(.*?\)", " ", str(d.get("correction") or "")).strip()
    if d.get("verdict") != -1 or not said:
        return True
    now = f"{r.get('artist') or ''} {r.get('title') or ''}".strip()
    was = f"{d.get('artist') or ''} {d.get('title') or ''}".strip()
    near = utils.default_process
    if was and now == was and fuzz.token_sort_ratio(said, was, processor=near) < 90:
        return False
    return fuzz.token_set_ratio(said, now, processor=near) >= 60


def _shown(r: dict | None, verdict: int) -> bool:
    if r is None:
        return False
    if verdict == 1:  # right, though its price may still be in doubt
        return not r.get("check") or any(d in w for d in verdicts.PRICE_DOUBT
                                         for w in r.get("why") or [])
    if verdict == -1:  # renamed, or the pressing of the same album they picked is shown
        return bool(r.get("renamed") or (r.get("corrected") and r.get("confirmed")))
    return bool(r.get("held"))
