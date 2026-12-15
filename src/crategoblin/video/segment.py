"""Split a crate-flip video into one segment per cover shown.

Covers are never held still, so there is no "hold" to detect. Instead each
analysis frame gets a coarse color signature of the band where the front
cover sits. Runs of frames whose signature barely moves are one cover being
looked at; the bursts between them are a record being flipped. Neighbouring
runs that look alike (the hand passing through, a wobble) are merged.
"""

from __future__ import annotations

import itertools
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


def gray_band(img: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(cover_band(img), cv2.COLOR_RGB2GRAY)


def detail_shared(a: np.ndarray, b: np.ndarray) -> float:
    """Share (0 to 1) of the printed detail in two frames that lines up, counted only where the
    picture changed: the crate and the wall behind match whatever record is in front. One cover
    moved a little keeps its detail; two dark covers laid out alike share none of it.
    Takes the cover bands in gray (gray_band)."""
    ga, gb = a, b
    moved = cv2.absdiff(cv2.GaussianBlur(ga, (9, 9), 0), cv2.GaussianBlur(gb, (9, 9), 0)) > 18
    mask = cv2.dilate(moved.astype(np.uint8) * 255, np.ones((9, 9), np.uint8))
    sift = cv2.SIFT_create(800)
    (ka, da), (kb, db) = sift.detectAndCompute(ga, mask), sift.detectAndCompute(gb, mask)
    least = min(len(ka), len(kb))
    if least < 50:  # too little to tell: call it the same
        return 1.0
    pairs = [p for p in cv2.BFMatcher().knnMatch(da, db, k=2) if len(p) == 2]
    good = [m for m, n in pairs if m.distance < 0.75 * n.distance]
    if len(good) < 6:
        return 0.0
    cv2.setRNGSeed(0)
    _, inlier = cv2.findHomography(np.float32([ka[m.queryIdx].pt for m in good]),
                                   np.float32([kb[m.trainIdx].pt for m in good]), cv2.RANSAC, 5)
    return float(inlier.sum()) / least if inlier is not None else 0.0


def analyse(frames: Iterable[tuple[float, np.ndarray]],
            every: int = 0, progress: Callable[[np.ndarray, np.ndarray, np.ndarray], None]
            | None = None, bands: list[np.ndarray] | None = None
            ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Signature and sharpness per frame; `progress` gets the arrays so far every
    `every` frames (to report how many records are found so far). `bands`, if given, is filled
    with each frame's cover band as a small JPEG, for detail_shared (about 25 KB a frame)."""
    ts, sigs, sharp = [], [], []
    for t, img in frames:
        ts.append(t)
        sigs.append(signature(img))
        sharp.append(sharpness(img))
        if bands is not None:
            bands.append(cv2.imencode(".jpg", gray_band(img), [cv2.IMWRITE_JPEG_QUALITY, 95])[1])
        if progress and every and len(ts) % every == 0:
            progress(np.array(ts), np.array(sigs), np.array(sharp))
    return np.array(ts), np.array(sigs), np.array(sharp)


def segments(
    ts: np.ndarray, sigs: np.ndarray, sharp: np.ndarray,
    still_threshold: float = 8.0, merge_threshold: float = 14.0, min_seconds: float = 0.3,
    best_frame_trim: float = 0.0, glimpse_seconds: float = 0.0,
    differ: Callable[[float, float], bool] | None = None, differ_above: float = 0.0,
    slid: Callable[[float, float], bool] | None = None, calm: float = 4.0,
) -> list[Segment]:
    """still_threshold: max mean signature change between frames of the same cover.
    merge_threshold: max mean signature difference between two runs of the same cover.
    best_frame_trim: share of the segment at each end not considered for the best frame
    (frames near a flip can already show part of the next cover).
    glimpse_seconds: also return still runs shorter than min_seconds but at least this long,
    marked `glimpse` (0: none). A record flipped past in a moment shows whole only there:
    by the time the picture settles the one before has fallen back over it.
    differ: asked with the times of the sharpest frame of two neighbouring runs whose signatures
    differ by more than differ_above and less than merge_threshold, each min_seconds long:
    whether they are two covers after all (detail_shared).
    slid: the same question, more strictly, about two moments held still (changes up to `calm`)
    inside one run: a cover slid off the next so evenly that no frame broke the run. The frame
    of the first one is then picked while it was held still, not while it was slipping."""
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

    def two_covers(a: list[int], b: list[int]) -> bool:
        if differ is None or min(len(a), len(b)) * step < min_seconds - 1e-6:
            return False
        return differ(*(float(ts[max(r, key=lambda i: sharp[i])]) for r in (a, b)))

    merged: list[list[int]] = []
    last: list[int] = []
    for run in runs:
        if merged:
            gap = np.abs(sigs[merged[-1]].mean(axis=0) - sigs[run].mean(axis=0)).mean()
            if gap <= merge_threshold and not (gap > differ_above and two_covers(last, run)):
                merged[-1] = merged[-1] + run
                last = run
                continue
        merged.append(run)
        last = run

    def halves(run: list[int]) -> list[tuple[list[int], list[int]]]:
        """The covers in a run, each with the frames its still may come from."""
        looks = [[run[0]]]
        for i in run[1:]:
            if i == looks[-1][-1] + 1 and change[i - 1] <= calm:
                looks[-1].append(i)
            else:
                looks.append([i])
        looks = [x for x in looks if len(x) * step >= min_seconds - 1e-6]
        for a, b in itertools.pairwise(looks):
            gap = np.abs(sigs[a].mean(axis=0) - sigs[b].mean(axis=0)).mean()
            if gap > differ_above and slid(*(float(ts[max(r, key=lambda i: sharp[i])])
                                             for r in (a, b))):
                held = max((x for x in looks if x[-1] <= a[-1]), key=len)
                return [([i for i in run if i <= a[-1]], held),
                        *halves([i for i in run if i >= b[0]])]
        return [(run, run)]

    out = []
    for run, held in [h for m in merged for h in (halves(m) if slid else [(m, m)])]:
        glimpse = len(run) * step < min_seconds
        if glimpse and not (glimpse_seconds and len(run) * step >= glimpse_seconds):
            continue
        k = int(len(held) * best_frame_trim)
        middle = held[k:len(held) - k] or held
        best = max(middle, key=lambda i: sharp[i])
        out.append(Segment(float(ts[run[0]]), float(ts[run[-1]]) + step, float(ts[best]),
                           float(sharp[best]), glimpse))
    return out


def moving(ts: np.ndarray, sharp: np.ndarray, segs: list[Segment], min_gap: float = 0.35,
           per_gap: int = 5, apart: float = 0.25, least: float = 0.5) -> list[tuple[float, float]]:
    """(time, sharpness) of the sharpest frames between the cuts. A cover moved all the time it
    is in view has no still moment, so no cut: it shows only here (identify/moving.py says which
    are records not listed yet). Looked at: stretches of at least min_gap seconds between two
    cuts, up to per_gap frames each, `apart` seconds from each other, and at least `least` times
    as sharp as the usual picture of this video."""
    still = [s for s in segs if not s.glimpse]
    if len(still) < 2:
        return []
    step = float(ts[1] - ts[0])
    floor = least * float(np.median([s.sharpness for s in still]))
    held = np.zeros(len(ts), bool)
    for s in still:
        held |= (ts >= s.t_start - 1e-6) & (ts < s.t_end - 1e-6)
    out: list[tuple[float, float]] = []
    inside = np.flatnonzero(held)
    for a, b in itertools.pairwise(inside):
        if (b - a - 1) * step < min_gap - 1e-6:
            continue
        picked: list[int] = []
        for i in sorted(range(a + 1, b), key=lambda i: -sharp[i]):
            if sharp[i] < floor or len(picked) == per_gap:
                break
            if all(abs(ts[i] - ts[k]) >= apart - 1e-6 for k in picked):
                picked.append(i)
        out += [(float(ts[i]), float(sharp[i])) for i in sorted(picked)]
    return out
