"""Search results with the same name: what tells the Discogs entries apart.

Release data comes from the read-only Discogs client. What is the same on all is said once;
each entry then gives only what differs, what a label or cover shows first, the run-out (which
a video does not show) after it. Nothing is picked for the owner."""
from __future__ import annotations

import re

SEEN = re.compile(r"\b(label|cover|sleeve|jacket|print|logo|colou?r|left|right|text|centre|center|"
                  r"font|rim|side|credit|address|star|silver|black|white|promo)", re.IGNORECASE)
PARTS = ("Label", "Country", "Year", "Format", "Songs", "On the label")


def _clean(s) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\s\(\d+\)|\[/?[a-z]=?[^\]]*\]", "", str(s or ""))).strip()


def facts(d: dict) -> dict[str, str]:
    """One entry's details, in words."""
    out = {"Label": ", ".join(dict.fromkeys(f"{_clean(x.get('name'))} {_clean(x.get('catno'))}".strip()
                                            for x in d.get("labels") or [])),
           "Country": _clean(d.get("country")), "Year": str(d.get("year") or "")}
    out["Format"] = ", ".join(dict.fromkeys(
        w for f in d.get("formats") or [] for w in [*(f.get("descriptions") or []), _clean(f.get("text"))]
        if w))
    out["Songs"] = " / ".join(_clean(t.get("title")) for t in d.get("tracklist") or []
                              if t.get("title") and t.get("type_", "track") == "track")
    ids = [(x.get("type") or "", x.get("description") or "", _clean(x.get("value")))
           for x in d.get("identifiers") or []]
    out["On the label"] = ", ".join(dict.fromkeys(v for _t, n, v in ids if "label" in n.lower()))
    out["Run-out"] = ", ".join(dict.fromkeys(
        v for t, n, v in ids if ("matrix" in t.lower() or "runout" in n.lower())
        and "label" not in n.lower()))[:160]
    out["Pressed by"] = ", ".join(dict.fromkeys(_clean(c.get("name")) for c in d.get("companies") or []
                                               if c.get("entity_type_name") == "Pressed By"))
    return out


def _sentences(s: str) -> list[str]:
    return [x.strip() for x in re.split(r"(?<=[.!?])\s+(?=[A-Z])|[\r\n]+", s or "") if x.strip()]


def _cut(s: str, n: int) -> str:
    """Whole sentences up to `n` letters (at least the first, cut if it must be)."""
    out = ""
    for x in _sentences(s):
        if out and len(out) + 1 + len(x) > n:
            break
        out = f"{out} {x}".strip()
    return out if len(out) <= n else out[:n].rsplit(" ", 1)[0] + "\u2026"


def _same(a: str) -> str:
    return re.sub(r"[^a-z0-9]", "", a.lower())


def compare(rels: dict[str, dict]) -> dict:
    """{ref: release data} -> {"same": text, "tell": whether a label or cover may show it,
    "each": {ref: {"diff": [[what, value]], ...}}}"""
    f = {ref: facts(d) for ref, d in rels.items()}
    names = list(next(iter(f.values())))
    differ = [k for k in names if len({_same(x[k]) for x in f.values()}) > 1]
    first = next(iter(f.values()))
    same = [first[k] for k in ("Format", "Year", "Country", "Label") if k not in differ and first[k]]
    notes = {ref: _sentences(_clean_lines(d.get("notes"))) for ref, d in rels.items()}
    shared = set.intersection(*({_same(x) for x in n} for n in notes.values()))
    each, tell = {}, any(k in PARTS and sum(bool(x[k]) for x in f.values()) > 1 for k in differ)
    for ref, d in rels.items():
        own = " ".join(x for x in notes[ref] if _same(x) not in shared)
        tell = tell or bool(SEEN.search(own))
        diff = [[k, f[ref][k] or "not given"] for k in differ if k in PARTS]
        if any(_same(x) not in shared for n in notes.values() for x in n):
            diff.append(["Notes", (own[:420] + ("…" if len(own) > 420 else "")) or "nothing that differs"])
        diff += [[k, f[ref][k] or "not given"] for k in differ if k not in PARTS]
        com = d.get("community") or {}  # and, for the confirm box, a few lines to check against
        mx = ", ".join(filter(None, (f[ref]["On the label"], f[ref]["Run-out"])))
        if not mx and re.search(r"matrix|run.?out", str(d.get("notes") or ""), re.IGNORECASE):
            mx = "in its notes on Discogs"
        first = [x for x in _sentences(own) if SEEN.search(x)] or _sentences(own)
        about = [f[ref]["Label"], f[ref]["Country"], f[ref]["Year"], f[ref]["Format"]]
        each[ref] = {"about": " \u00b7 ".join(x for x in about if x), "matrix": _cut(mx, 90),
                     "note": _cut(first[0], 220) if first and len(rels) > 1 else "", "diff": diff, "have": com.get("have") or 0, "want": com.get("want") or 0,
                     "lowest": d.get("lowest_price"), "for_sale": d.get("num_for_sale") or 0,
                     "pictures": min(6, len(d.get("images") or [])), "id": str(d.get("id") or ref[1:])}
    return {"same": " · ".join(same), "tell": tell, "each": each}


def _clean_lines(s) -> str:
    return re.sub(r"\[/?[a-z]=?[^\]]*\]", "", str(s or "")).replace("*", "")


def groups(results: list[dict]) -> list[list[dict]]:
    """Results that read the same: one artist and title, two or more entries."""
    by: dict[str, list[dict]] = {}
    for c in results:
        by.setdefault(_same(c["artist"]) + "|" + _same(c["title"]), []).append(c)
    return [g for g in by.values() if len(g) > 1]
