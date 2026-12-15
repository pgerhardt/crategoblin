"""Search results with the same name: what tells the Discogs entries apart.

Release data comes from the read-only Discogs client. What is the same on all is said once;
each entry then gives only what differs, in a few words, with its matrix text and prices. Nothing is picked for the owner."""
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


def _plain(s: str) -> str:
    """A note's sentence in normal case, without the usual run-up to the point."""
    s = re.sub(r"^.{0,120}?\b(?:identical|same as|similar)\b.{0,80}?\bexcept\b(?: that| for)?[:,]?\s*", "", s,
               flags=re.IGNORECASE)
    s = re.sub(r"\b[A-Z]{4,}\b", lambda m: m.group().lower(), s).strip()
    return s[:1].upper() + s[1:]


def matrix_of(d: dict, f: dict) -> str:
    """The matrix or run-out text Discogs lists, else what the notes give for it."""
    mx = ", ".join(filter(None, (f["On the label"], f["Run-out"])))
    if mx:
        return _cut(mx, 90)
    for x in _sentences(_clean_lines(d.get("notes"))):
        if at := re.search(r"matrix|run.?out", x, re.IGNORECASE):
            got = re.findall(r"\b[A-Z]{0,4}-?\d{2,}[A-Z0-9-]*(?: [A-Z0-9]{1,2}\b)?", x[at.end():])
            if got:
                return ", ".join(dict.fromkeys(got))[:90]
    return ""


def _format(words: str) -> str:
    size = {'7"': "7-inch", '10"': "10-inch", '12"': "12-inch"}
    w = [size.get(x, x) for x in words.split(", ")]
    return " ".join(x for x in w if x in size.values() or x in ("EP", "Single", "LP", "Promo"))


def compare(rels: dict[str, dict]) -> dict:
    """{ref: release data} -> {"head": one line for all of them, "each": {ref: {"line": what
    sets it apart, in a few words, "more": the whole note, "matrix", ...}}}"""
    f = {ref: facts(d) for ref, d in rels.items()}
    first = next(iter(f.values()))
    differ = [k for k in first if len({_same(x[k]) for x in f.values()}) > 1]
    notes = {ref: _sentences(_clean_lines(d.get("notes"))) for ref, d in rels.items()}
    shared = set.intersection(*({_same(x) for x in n} for n in notes.values()))
    each = {}
    for ref, d in rels.items():
        own = [x for x in notes[ref] if _same(x) not in shared] if len(rels) > 1 else []
        point = _cut(_plain(([x for x in own if SEEN.search(x)] or own or [""])[0]), 160)
        said = [f"{k}: {f[ref][k] or 'not given'}" for k in differ if k in PARTS]
        com = d.get("community") or {}
        about = [f[ref]["Label"], f[ref]["Country"], f[ref]["Year"], f[ref]["Format"]]
        each[ref] = {"about": " \u00b7 ".join(x for x in about if x), "line": ". ".join(said),
                     "note": point, "more": _cut(" ".join(own), 900) if own else "",
                     "matrix": matrix_of(d, f[ref]),
                     "have": com.get("have") or 0, "want": com.get("want") or 0,
                     "lowest": d.get("lowest_price"), "for_sale": d.get("num_for_sale") or 0,
                     "pictures": min(6, len(d.get("images") or [])), "id": str(d.get("id") or ref[1:])}
    same = [_format(first["Format"]) if "Format" not in differ else "",
            first["Year"] if "Year" not in differ else "", first["Country"] if "Country" not in differ else ""]
    what = first["Label"] if "Label" not in differ and first["Label"] else "this name"
    inside = ", ".join(x for x in same if x)
    return {"head": f"{len(rels)} Discogs entries for {what}" + (f" ({inside})" if inside else ""),
            "each": each}


def _clean_lines(s) -> str:
    return re.sub(r"\[/?[a-z]=?[^\]]*\]", "", str(s or "")).replace("*", "")


def groups(results: list[dict]) -> list[list[dict]]:
    """Results that read the same: one artist and title, two or more entries."""
    by: dict[str, list[dict]] = {}
    for c in results:
        by.setdefault(_same(c["artist"]) + "|" + _same(c["title"]), []).append(c)
    return [g for g in by.values() if len(g) > 1]
