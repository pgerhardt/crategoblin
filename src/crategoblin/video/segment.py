"""Split a crate-flip video into one segment per cover shown.

Covers are never held still, so there is no "hold" to detect. Instead each
analysis frame gets a coarse color signature of the band where the front
cover sits. Runs of frames whose signature barely moves are one cover being
looked at; the bursts between them are a record being flipped. Neighbouring
runs that look alike (the hand passing through, a wobble) are merged.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

import cv2
import numpy as np

BAND = (0.30, 0.85, 0.08, 0.92)  # top, bottom, left, right as fractions of the frame
SIG_SIZE = (16, 12)


@dataclass(frozen=True)
class Segment:
    t_start: float
    t_end: float
    t_best: float      # sharpest frame in the segment
    sharpness: float
    glimpse: bool = False  # still, but shorter than a record is normally looked at


def cover_band(img: np.ndarray) -> np.ndarray:
    h, w = img.shape[:2]
    top, bottom, left, right = BAND
    return img[int(top * h):int(bottom * h), int(left * w):int(right * w)]


def signature(img: np.ndarray) -> np.ndarray:
    small = cv2.resize(cover_band(img), SIG_SIZE, interpolation=cv2.INTER_AREA)
    return small.astype(np.float32).ravel()


def sharpness(img: np.ndarray) -> float:
    gray = cv2.cvtColor(cover_band(img), cv2.COLOR_RGB2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def analyse(frames: Iterable[tuple[float, np.ndarray]],
            every: int = 0, progress: Callable[[np.ndarray, np.ndarray, np.ndarray], None]
            | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Signature and sharpness per frame; `progress` gets the arrays so far every
    `every` frames (to report how many records are found so far)."""
    ts, sigs, sharp = [], [], []
    for t, img in frames:
        ts.append(t)
        sigs.append(signature(img))
        sharp.append(sharpness(img))
        if progress and every and len(ts) % every == 0:
            progress(np.array(ts), np.array(sigs), np.array(sharp))
    return np.array(ts), np.array(sigs), np.array(sharp)


def segments(
    ts: np.ndarray, sigs: np.ndarray, sharp: np.ndarray,
    still_threshold: float = 8.0, merge_threshold: float = 14.0, min_seconds: float = 0.3,
    best_frame_trim: float = 0.0, glimpse_seconds: float = 0.0,
) -> list[Segment]:
    """still_threshold: max mean signature change between frames of the same cover.
    merge_threshold: max mean signature difference between two runs of the same cover.
    best_frame_trim: share of the segment at each end not considered for the best frame
    (frames near a flip can already show part of the next cover).
    glimpse_seconds: also return still runs shorter than min_seconds but at least this long,
    marked `glimpse` (0: none). A record flipped past in a moment shows whole only there:
    by the time the picture settles the one before has fallen back over it."""
    if len(ts) < 2:
        return []
    step = float(ts[1] - ts[0])
    change = np.abs(sigs[1:] - sigs[:-1]).mean(axis=1)

    runs: list[list[int]] = []
    current = [0]
    for i in range(1, len(ts)):
        if change[i - 1] <= still_threshold:
            current.append(i)
        else:
            runs.append(current)
            current = [i]
    runs.append(current)

    # Single frames between runs are a record mid-flip; they must not stop the
    # runs on either side of a brief disturbance from being recognised as one cover.
    runs = [r for r in runs if len(r) >= 2]

    merged: list[list[int]] = []
    for run in runs:
        if merged:
            gap = np.abs(sigs[merged[-1]].mean(axis=0) - sigs[run].mean(axis=0)).mean()
            if gap <= merge_threshold:
                merged[-1] = merged[-1] + run
                continue
        merged.append(run)

    out = []
    for run in merged:
        glimpse = len(run) * step < min_seconds
        if glimpse and not (glimpse_seconds and len(run) * step >= glimpse_seconds):
            continue
        k = int(len(run) * best_frame_trim)
        middle = run[k:len(run) - k] or run
        best = max(middle, key=lambda i: sharp[i])
        out.append(Segment(float(ts[run[0]]), float(ts[run[-1]]) + step, float(ts[best]),
                           float(sharp[best]), glimpse))
    return out
