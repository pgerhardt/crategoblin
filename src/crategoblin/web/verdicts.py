"""The owner's thumbs settle what the app was unsure of.

A thumbs-up says the name is right: an unsure record leaves "check these" (a Check
pressing goes back to its own group), unless the price itself is in doubt (one ambitious
listing); the price guard is never lifted by a thumb. A thumbs-down says the name is
wrong: a sure record goes to "check these". ranked.json is left as it is; this is applied
when a page reads it, so clearing a thumb undoes it.
"""
from __future__ import annotations

PRICE_DOUBT = ("price from one listing",)


def rkey(r: dict) -> str:
    """A record in a job: its moment in the video (stays put across re-runs)."""
    return f"{float(r['t']):.1f}"


# the owner's "row" marks that take a view off the crate's list: the same record as the one
# before or after it, a picture with no record or one too blurred to name, no record at all
ROW_GONE = ("repeat", "after", "discard", "none")
HOLD = 2  # Review's "Hold": looked at, not decided; changes nothing shown


def apply(recs: list[dict], rated: dict[str, int], rkey=rkey) -> list[dict]:
    """Copies of the records with this person's verdicts (rkey -> 1 / -1) applied."""
    out = []
    for r in recs:
        v = rated.get(rkey(r))
        if v == 1 and r.get("check") and not any(
                any(d in w for d in PRICE_DOUBT) for w in r.get("why") or []):
            r = {**r, "check": False, "big": False, "confirmed": True}
        elif v == -1 and not r.get("check"):
            r = {**r, "check": True, "flip": False, "why": [*(r.get("why") or []),
                                                          "marked wrong"]}
        out.append(r)
    return out
