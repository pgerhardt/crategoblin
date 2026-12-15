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


def _load(f: Path) -> list[dict]:
    try:
        return json.loads(f.read_text())
    except (OSError, ValueError):
        return []


def _preds(run: Path) -> list[dict]:
    return _load(next((run / n for n in NAMES if (run / n).exists()), run / NAMES[-1]))


def _as_shown(r: dict, e: dict | None) -> dict:
    """The prediction behind a row, with the name, match and time the row shows (the ranking
    names some records itself, and a row stands at its earliest sighting)."""
    e = dict(e or {"crop": r.get("crop") or "", "ocr_text": r.get("text") or ""})
    t = float(r["t"])
    e.update(t=t, t_start=min(float(e.get("t_start", t)), t), t_end=max(float(e.get("t_end", t)), t))
    for k in ("master_id", "release_id"):
        e.pop(k, None)
    if r.get("kind") in ("master", "release"):
        e.update({f"{r['kind']}_id": r["id"]}, artist=r.get("artist"), title=r.get("title"))
        e.pop("unnamed", None)
        e.setdefault("method", "kept")
    elif e.get("method") != "added":
        e["unnamed"] = "show"
    return e


def _live(run: Path, keys: set[str]) -> tuple[list[dict], list[dict]]:
    """(predictions, segments) of a live crate's rows: its stills were named batch by batch
    (live/bNNNN beside the run), so the run itself has no predictions file."""
    by_crop, segs = {}, {}
    for b in sorted((run.parent / "live").glob("b*")):
        by_crop.update({e.get("crop"): e for e in _preds(b)})
        segs.update({s.get("crop"): s for s in _load(b / "predictions.json")})
    kept = [_as_shown(r, by_crop.get(r.get("crop")))
            for r in _load(run / "ranked.json") if _key(r) in keys]
    for e in kept:
        e["still"] = True  # the phone's clock and one frame: see _same_still
    return kept, [segs.get(e["crop"]) or {k: e[k] for k in ("t", "t_start", "t_end", "crop")}
                  for e in kept if e.get("crop")]


def save(run: Path, nxt: Path, keys: set[str]) -> int:
    """Write nxt/ruled.json from the run still shown; how many rows are kept."""
    if not keys:
        return 0
    if any((run / n).exists() for n in NAMES):
        rows = {_key(r): r for r in _load(run / "ranked.json")}
        # an entry without a match whose row has one was named by the ranking
        kept = [_as_shown(rows[k], e) if _id(e) is None and (k := _key(e)) in rows
                and rows[k].get("kind") in ("master", "release") else e
                for e in _preds(run) if _key(e) in keys]
        crops = {e.get("crop") for e in kept}
        seg = [s for s in _load(run / "predictions.json") if s.get("crop") in crops]
    else:
        kept, seg = _live(run, keys)
        crops = {e.get("crop") for e in kept}
    if not kept:
        return 0
    (nxt / NAME).write_text(json.dumps({"entries": kept, "segments": seg}))
    for c in filter(None, crops):  # the new cut may keep another frame of this moment
        if (run / c).exists():
            (nxt / "ruled").mkdir(exist_ok=True)
            shutil.copy2(run / c, nxt / "ruled" / c)
    return len(kept)


def lost(old: Path, new: Path, keys: set[str]) -> list[str]:
    """The rows of `keys` that the run shown has and the new one does not show as the same
    record: none may be, or the answers on them would hang on nothing or on another record."""
    def rows(run: Path) -> dict[str, set]:
        out: dict[str, set] = {}
        for r in _load(run / "ranked.json"):
            named = r.get("kind") in ("master", "release")
            out.setdefault(_key(r), set()).add((r["kind"], str(r["id"])) if named else ("read",))
        return out

    was, now = rows(old), rows(new)
    return sorted((k for k in keys & set(was) if not was[k] & now.get(k, set())), key=float)


def _same_still(run: Path, p: dict, e: dict, near: float = 1.5) -> bool:
    """A kept row of a live crate is one still on the phone's clock, a little off the
    video's: a sighting this close whose picture is the same sleeve is that record."""
    if not e.get("still") or abs(float(p["t"]) - float(e["t"])) > near:
        return False
    if _id(p) is not None and _id(p) == _id(e):
        return True
    return _alike(run / str(p.get("crop")), run / "ruled" / str(e.get("crop")))


def _alike(a: Path, b: Path, matches: int = 25) -> bool:
    """The same printed sleeve in two pictures: enough features agree on one placement."""
    import cv2
    import numpy as np

    ims = [cv2.imread(str(f), cv2.IMREAD_GRAYSCALE) if f.is_file() else None for f in (a, b)]
    if any(i is None for i in ims):
        return False
    orb = cv2.ORB_create(1500)
    (ka, da), (kb, db) = (orb.detectAndCompute(cv2.resize(i, None, fx=(s := 640 / max(i.shape)),
                                                          fy=s), None) for i in ims)
    if da is None or db is None or len(kb) < 2:
        return False
    good = [m[0] for m in cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(da, db, k=2)
            if len(m) == 2 and m[0].distance < 0.75 * m[1].distance]
    if len(good) < matches:
        return False
    _, ok = cv2.findHomography(np.float32([ka[m.queryIdx].pt for m in good]),
                               np.float32([kb[m.trainIdx].pt for m in good]), cv2.RANSAC, 6.0)
    return ok is not None and int(ok.sum()) >= matches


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
            (not e.get("still") and _same_moment(p, e)) or _same_still(run, p, e)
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
