"""Rows the owner ruled on keep their name and match through every re-run.

The web app writes RUN/ruled.json before a re-run: the stored prediction behind each record
with a verdict. `cg identify` puts them back over whatever it found at those moments, so
pricing, covers and pages show the same record the verdict was given to.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

NAME = "ruled.json"
NAMES = ("predictions_claude.json", "predictions_vlm.json", "predictions_ocr.json")


def _key(e: dict) -> str:
    return f"{float(e['t']):.1f}"


def _id(e: dict) -> tuple | None:
    return (("master", str(e["master_id"])) if e.get("master_id") else
            ("release", str(e["release_id"])) if e.get("release_id") else None)


def _span(e: dict) -> tuple[float, float]:
    t = float(e["t"])
    return min(t, float(e.get("t_start", t))), max(t, float(e.get("t_end", t)))


def _same_moment(p: dict, e: dict) -> bool:
    """The two sightings share at least half of the shorter one. Neighbours in a crate touch
    or overlap by a frame or two: that is the next record, not this one."""
    (a, b), (c, d) = _span(p), _span(e)
    short = min(b - a, d - c)
    if short <= 0:  # a single frame
        return a <= d and c <= b
    return min(b, d) - max(a, c) >= short / 2


def save(run: Path, nxt: Path, keys: set[str]) -> int:
    """Write nxt/ruled.json from the run still shown; how many rows are kept."""
    src = next((run / n for n in NAMES if (run / n).exists()), None)
    kept = [e for e in json.loads(src.read_text()) if _key(e) in keys] if src and keys else []
    if not kept:
        return 0
    segs = run / "predictions.json"
    crops = {e.get("crop") for e in kept}
    seg = [s for s in json.loads(segs.read_text()) if s.get("crop") in crops] \
        if segs.exists() else []
    (nxt / NAME).write_text(json.dumps({"entries": kept, "segments": seg}))
    for c in filter(None, crops):  # the new cut may keep another frame of this moment
        if (run / c).exists():
            (nxt / "ruled").mkdir(exist_ok=True)
            shutil.copy2(run / c, nxt / "ruled" / c)
    return len(kept)


def restore(run: Path, preds: list[dict]) -> list[dict]:
    """`preds` with every kept row as it was. A new sighting of the same moment, or an
    earlier one of the same record (it would take over the row's time), gives way."""
    f = run / NAME
    if not f.exists():
        return preds
    d = json.loads(f.read_text())
    kept = d["entries"]
    was = {_key(e) for e in kept}

    def gives_way(p: dict) -> bool:
        return _key(p) in was or any(
            _same_moment(p, e)
            or (_id(p) is not None and _id(p) == _id(e) and float(p["t"]) < float(e["t"]))
            for e in kept)

    out = sorted([p for p in preds if not gives_way(p)] + kept, key=lambda e: float(e["t"]))
    for c in {e.get("crop") for e in kept} - {None}:
        if (run / "ruled" / c).exists():
            shutil.copy2(run / "ruled" / c, run / c)
    segs = run / "predictions.json"
    if segs.exists() and d.get("segments"):
        now = json.loads(segs.read_text())
        have = {s.get("crop") for s in now}
        more = [s for s in d["segments"] if s.get("crop") not in have]
        if more:
            segs.write_text(json.dumps(sorted(now + more, key=lambda s: float(s["t"])), indent=1))
    return out
