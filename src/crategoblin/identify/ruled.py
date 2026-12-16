"""Rows the owner ruled on keep their name and match through every re-run.

The web app writes RUN/ruled.json before a re-run: the stored prediction behind each record
with a verdict. `cg identify` puts them back over whatever it found at those moments, so
pricing, covers and pages show the same record the verdict was given to.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from rapidfuzz import fuzz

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


SIDE = ("art.json", "keepers.json", "gems.json")  # kept by "kind-id"; variants.json by time
KEPT = "named before; the re-read did not find it"


def _words(r: dict) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", f"{r.get('artist') or ''} {r.get('title') or ''}".lower()))


def keep_named(old: Path, new: Path, near: float = 3.0) -> list[dict]:
    """A re-read may add and correct records, never drop one: each named row of the run shown
    that the new one lacks is put back, marked for a check (pmg's rule: never hide a record
    the camera saw). It is there when the new list has the same match or the same words, and
    corrected when a new name (a sure one, if the old was sure) stands on the same picture. A
    new row without a name on that picture gives way to it. Returns the rows put back."""
    now = _load(new / "ranked.json")
    ids = {(r.get("kind"), str(r.get("id"))) for r in now if r.get("kind") in ("master", "release")}
    said = [_words(r) for r in now if _words(r)]
    back, gone = [], []
    for r in _load(old / "ranked.json"):
        if not (r.get("title") or "").strip():
            continue
        matched = r.get("kind") in ("master", "release")
        if (matched and (r["kind"], str(r["id"])) in ids) or any(
                fuzz.ratio(_words(r), w) >= 90 for w in said):
            continue
        same = [q for q in now if abs(float(q["t"]) - float(r["t"])) <= near and _alike(
            new / str(q.get("crop")), old / str(r.get("crop")))]
        if any(_words(q) and (r.get("check") or not q.get("check")) for q in same):
            continue
        gone += [q for q in same if not _words(q)]
        back.append({**r, "check": True, "check_pressing": False,
                     "why": [*dict.fromkeys([*(r.get("why") or []), KEPT])]})
    if not back:
        return []
    now = [q for q in now if not any(q is g for g in gone)]
    taken = {_key(q) for q in now}
    was = {f: _load(old / f) or {} for f in (*SIDE, "variants.json")}
    side = {f: _load(new / f) or {} for f in was}
    for r in back:
        key = _key(r)
        while _key(r) in taken:  # another record stands at this tenth of a second
            r["t"] = round(float(r["t"]) + 0.1, 2)
        taken.add(_key(r))
        for f in SIDE:
            if (ref := f"{r.get('kind')}-{r.get('id')}") in was[f]:
                side[f].setdefault(ref, was[f][ref])
        if key in was["variants.json"]:
            side["variants.json"][_key(r)] = was["variants.json"][key]
        if r.get("crop") and (old / r["crop"]).is_file():
            if (new / r["crop"]).exists():  # this cut's own picture has that name
                name = f"kept_{r['crop']}"
            else:
                name = r["crop"]
            shutil.copy2(old / r["crop"], new / name)
            r["crop"] = name
    for f, d in side.items():
        if d:
            _write(new / f, d)
    _write(new / "ranked.json", [q for q in now if not q.get("check")] + back
           + [q for q in now if q.get("check")])
    return back


def _write(f: Path, d: object) -> None:
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(json.dumps(d, indent=1))
    tmp.replace(f)


def _same_still(run: Path, p: dict, e: dict, near: float = 1.5) -> bool:
    """A kept row of a live crate is one still on the phone's clock, a little off the
    video's: a sighting this close whose picture is the same sleeve is that record."""
    if not e.get("still") or abs(float(p["t"]) - float(e["t"])) > near:
        return False
    if _id(p) is not None and _id(p) == _id(e):
        return True
    return _alike(run / str(p.get("crop")), run / "ruled" / str(e.get("crop")))


def _alike(a: Path, b: Path, share: float = 0.93) -> bool:
    """The same record in front in two pictures (see `agreement`)."""
    return (agreement(a, b) or 0.0) >= share


def agreement(a: Path, b: Path) -> float | None:
    """How much of the record in front is the same in two pictures, 0 to 1; None when they do
    not line up at all. The bins behind it look the same all along a
    crate, so features only line the pictures up; then the middle, where the front record
    stands, must agree patch by patch. On Basement Books the same record gives 0.94 and up
    (20 of 22 pairs), its neighbours 0.89 at most (docs/answers-kept-2026-12-15.md)."""
    import cv2
    import numpy as np

    ims = [cv2.imread(str(f), cv2.IMREAD_GRAYSCALE) if f.is_file() else None for f in (a, b)]
    if any(i is None for i in ims):
        return None
    ims = [cv2.resize(i, None, fx=(s := 640 / max(i.shape)), fy=s, interpolation=cv2.INTER_AREA)
           for i in ims]
    orb = cv2.ORB_create(1500)
    (ka, da), (kb, db) = (orb.detectAndCompute(i, None) for i in ims)
    if da is None or db is None or len(ka) < 2 or len(kb) < 2:
        return None
    good = [m[0] for m in cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(da, db, k=2)
            if len(m) == 2 and m[0].distance < 0.75 * m[1].distance]
    if len(good) < 12:
        return None
    to_a, _ = cv2.findHomography(np.float32([kb[m.trainIdx].pt for m in good]),
                                 np.float32([ka[m.queryIdx].pt for m in good]), cv2.RANSAC, 6.0)
    if to_a is None:
        return None
    h, w = ims[0].shape
    other, side, slack, agree = cv2.warpPerspective(ims[1], to_a, (w, h)), 32, 14, []
    for y in range(int(0.36 * h), int(0.72 * h) - side, side // 2):
        for x in range(int(0.06 * w), int(0.8 * w) - side, side // 2):
            patch = ims[0][y:y + side, x:x + side]
            around = other[max(0, y - slack):y + side + slack, max(0, x - slack):x + side + slack]
            if patch.std() >= 14 and (around == 0).mean() <= 0.2:
                agree.append(cv2.matchTemplate(around, patch, cv2.TM_CCOEFF_NORMED).max() > 0.6)
    return sum(agree) / len(agree) if len(agree) >= 8 else None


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
