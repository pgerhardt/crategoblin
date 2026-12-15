"""Facts about one copy in one crate, said by the owner or seen in the film: a disc found
out of its sleeve, a disc in another record's jacket. One quiet line on the record's sheet.

Only what [[copy_facts.rulings]] in config.toml lists (job, t, label, text): nothing is
detected, there is no badge and no grading, and prices do not move. Keyed by the crate and
the time, not the release: another copy of the same record is not marked.
"""
from __future__ import annotations


def annotate(job_id: str, recs: list[dict], cfg: dict | None) -> list[dict]:
    facts = {f"{float(x['t']):.1f}": x for x in (cfg or {}).get("rulings") or []
             if str(x.get("job")) == job_id and x.get("label") and x.get("text")}
    for r in recs if facts else []:
        x = facts.get(f"{float(r.get('t') or 0):.1f}")
        if x:
            r["copy_fact"] = f"{x['label']}: {x['text']}"
    return recs
