"""Records the owner added: filmed, named by the owner, and missed by the detector.

JOB/added.json, beside the run folder (so a re-run or a price refresh never drops it), lists
them: [{"t": 34.5, "artist", "title", "master_id" or "release_id" (neither when Discogs has
no entry, or which entry is open), "why", "text", "by", "at"}]. "by" is the owner, or "build"
(read off the frame, not their ruling: the sheet says so). `t` is the frame where that record
is the one in view; its picture is that frame. `cg identify` puts them in after its own
names, as ordinary entries with method "added": priced by the normal rules, counted once
(a later detector that finds the same record there gives way), pressing left open.
"""
from __future__ import annotations

import json
from pathlib import Path

NAME = "added.json"
METHOD = "added"
NEAR = 3.0  # seconds: the same album named this close is the same record, seen again


def crop_name(t: float) -> str:
    return f"crop_added_{t:06.1f}s.jpg"


def who(run: Path, t: str) -> str:
    """Who added the record at `t` (a row key, "34.5"), or ""."""
    f = run.parent / NAME
    if not f.exists():
        return ""
    return next((a.get("by") or "" for a in json.loads(f.read_text())
                 if f"{float(a['t']):.1f}" == t), "")


def _ids(e: dict) -> tuple[str, str]:
    return str(e.get("master_id") or ""), str(e.get("release_id") or "")


def _cut(run: Path, t: float) -> None:
    """The record's own frame, full size, as its crop."""
    out = run / crop_name(t)
    video = next(iter(sorted(run.parent.glob("video.*"))), None)
    if out.exists() or video is None:
        return
    import cv2

    from crategoblin.video.decode import frame_at

    img = frame_at(video, t)
    if img is not None:
        cv2.imwrite(str(out), cv2.cvtColor(img, cv2.COLOR_RGB2BGR),
                    [cv2.IMWRITE_JPEG_QUALITY, 95])


def apply(run: Path, preds: list[dict]) -> list[dict]:
    """`preds` with the job's added records in place."""
    f = run.parent / NAME
    if not f.exists():
        return preds
    new = []
    for a in json.loads(f.read_text()):
        t = round(float(a["t"]), 1)
        _cut(run, t)
        e = {"t": t, "t_start": t, "t_end": t, "crop": crop_name(t),
             "ocr_text": a.get("text") or "",  # what its label reads, when noted
             "method": METHOD, "artist": a.get("artist") or "", "title": a.get("title") or ""}
        e.update({k: str(a[k]) for k in ("master_id", "release_id") if a.get(k)})
        e.update({k: a[k] for k in ("year", "why") if a.get(k)})
        new.append(e)

    def gives_way(p: dict) -> bool:
        return p.get("method") == METHOD or any(
            f"{float(p['t']):.1f}" == f"{e['t']:.1f}"
            or (any(_ids(p)) and _ids(p) == _ids(e) and abs(float(p["t"]) - e["t"]) <= NEAR)
            for e in new)

    segs = run / "predictions.json"  # the still is made from this list (web/still.py)
    if segs.exists():
        now = json.loads(segs.read_text())
        have = {s.get("crop") for s in now}
        more = [{k: e[k] for k in ("t", "t_start", "t_end", "crop")} for e in new
                if e["crop"] not in have]
        if more:
            segs.write_text(json.dumps(sorted(now + more, key=lambda s: float(s["t"])), indent=1))
    return sorted([p for p in preds if not gives_way(p)] + new, key=lambda e: float(e["t"]))
