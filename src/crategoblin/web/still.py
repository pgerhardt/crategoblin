"""A record's best still: the sharpest full-resolution frame of its stretch of video.

The segmenter picks frames at a reduced size and frame rate; this goes back to the video
around that moment at every frame (through crategoblin.video.decode, so rotation and HDR
tone mapping are handled) and keeps the sharpest: ranked on frames [web]
still_pick_width wide, then that one frame decoded at full size. Made on first view and
kept on disk next to the run.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

_locks: dict[Path, threading.Lock] = {}
_guard = threading.Lock()


def segment_of(run: Path, crop: str) -> dict | None:
    """The segment (t, t_start, t_end) whose crop this is."""
    f = run / "predictions.json"
    if not f.exists():
        return None
    return next((s for s in json.loads(f.read_text()) if s.get("crop") == crop), None)


def window(seg: dict, half: float) -> tuple[float, float]:
    """Seconds to search: the segment, at most `half` either side of its chosen frame."""
    t = float(seg["t"])
    a = max(float(seg.get("t_start", t)), t - half, 0.0)
    b = min(float(seg.get("t_end", t)), t + half)
    return a, max(b, a + 0.05)


def _sig(img):
    """A tiny grey thumbnail: enough to tell one sleeve from the next."""
    import cv2
    import numpy as np

    g = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    return cv2.resize(g, (48, 64), interpolation=cv2.INTER_AREA).astype(np.float32)


def make(video: Path, run: Path, crop: str, out: Path, half: float = 0.5,
         quality: int = 92, frames=None, pick_width: int = 0, frame_at=None,
         max_change: float = 0.0) -> Path | None:
    """Write the still for `crop` to `out` (once); None when it cannot be made.
    max_change: only frames this close to the record's own crop count (mean grey change on
    a 48x64 thumbnail): the sharpest frame of a flip can be the next sleeve showing behind a
    blurred one (Logos, IMG_5962 1:31, pmg 2026-12-14); none close enough keeps the crop."""
    if out.exists():
        return out
    with _guard:
        lock = _locks.setdefault(out, threading.Lock())
    with lock:
        if out.exists():
            return out
        from crategoblin.identify.cover import picture_of

        crop = picture_of(run, crop)  # another view may show this record whole
        seg = segment_of(run, crop)
        if seg is None or not video.exists():
            return None
        import cv2

        from crategoblin.video.segment import sharpness
        if frames is None:
            from crategoblin.video.decode import frames
        a, b = window(seg, half)
        best, best_s, best_t = None, -1.0, a
        ref = None
        if max_change > 0 and (run / crop).exists():
            ref = cv2.imread(str(run / crop))
            ref = _sig(cv2.cvtColor(ref, cv2.COLOR_BGR2RGB)) if ref is not None else None
        # pick_width: find the sharpest moment on small frames, then decode that one frame
        # at full size (a 4K window is ~700 MB of RGB through a pipe at full size)
        for t, img in frames(video, start=a, duration=b - a, **(
                {"width": pick_width, "scale_first": True} if pick_width else {})):
            if ref is not None and float(abs(_sig(img) - ref).mean()) > max_change:
                continue  # another sleeve, or this one half gone
            s = sharpness(img)
            if s > best_s:
                best, best_s, best_t = img, s, t
        if best is not None and pick_width:
            if frame_at is None:
                from crategoblin.video.decode import frame_at
            best = frame_at(video, best_t)
        if best is None and ref is not None:
            best = cv2.cvtColor(cv2.imread(str(run / crop)), cv2.COLOR_BGR2RGB)  # the crop itself
        if best is None:
            return None
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".tmp.jpg")
        cv2.imwrite(str(tmp), cv2.cvtColor(best, cv2.COLOR_RGB2BGR),
                    [cv2.IMWRITE_JPEG_QUALITY, quality])
        tmp.replace(out)
        return out
