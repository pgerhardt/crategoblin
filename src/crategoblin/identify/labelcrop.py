"""A single's centre label cut out of a frame, for a second, closer reading of its catalog
number (45s mode). The frame is sent to the model shrunk to [vlm] image_long_side, where
the small print of a label is a few pixels high; the label alone, at full resolution and
in four turns, reads far better ("Bell 45-159" from the frame, "45-150" from the label)."""
from __future__ import annotations

import threading
from pathlib import Path

import cv2
import numpy as np

DIR = "labels"


def find(img: np.ndarray, work_px: int = 900) -> tuple[int, int, int] | None:
    """The largest clear circle in the frame, label-sized: (x, y, r) in its pixels."""
    h, w = img.shape[:2]
    s = work_px / max(h, w)
    small = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    g = cv2.medianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), 5)
    m = min(g.shape)
    found = cv2.HoughCircles(g, cv2.HOUGH_GRADIENT, dp=1.2, minDist=m // 4, param1=120,
                             param2=60, minRadius=int(m * 0.15), maxRadius=int(m * 0.48))
    if found is None:
        return None
    x, y, r = found[0][0] / s
    return int(x), int(y), int(r)


def hole(img: np.ndarray, work_px: int = 900) -> tuple[int, int, int] | None:
    """The big centre hole of a 45, (x, y, r) in the frame's pixels: a clear circle in the
    middle of a label-sized one and 0.36 to 0.48 of its width (1.5 in of 3.5 in; a label in its
    disc is 0.5, and must not be taken for one). None when no such pair is seen (an LP-sized
    hole, a picture sleeve)."""
    h, w = img.shape[:2]
    s = work_px / max(h, w)
    small = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    g = cv2.medianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), 5)
    m = min(g.shape)

    def circles(lo: float, hi: float, votes: int) -> list:
        got = cv2.HoughCircles(g, cv2.HOUGH_GRADIENT, dp=1.2, minDist=max(m // 12, 1),
                               param1=120, param2=votes, minRadius=int(lo), maxRadius=int(hi))
        return [] if got is None else [tuple(map(float, c)) for c in got[0][:12]]

    def inside(x: float, y: float, r: float, lo: float, hi: float) -> tuple | None:
        near = [(float(np.hypot(a - x, b - y)) / r, a, b, q)
                for a, b, q in circles(r * lo, r * hi, 38)]
        off, *c = min(near, default=(1.0, 0.0, 0.0, 0.0))
        return tuple(c) if off < 0.16 and lo <= c[2] / r <= hi else None

    for big in circles(m * 0.15, m * 0.48, 60)[:3]:
        at = inside(*big, 0.36, 0.48)
        if at is None and (lab := inside(*big, 0.48, 0.56)):  # `big` was the whole disc
            at = inside(*lab, 0.36, 0.48)
        if at:
            return tuple(int(v / s) for v in at)
    return None


def filled(crop: Path) -> Path:
    """`crop` with the 45's centre hole painted over, written once beside the labels: the
    record underneath shows through it, and its title was read as this one's (IMG_5966
    0:04.8, "So Let There Be Love" through an Arthur Murray EP). `crop` itself when no hole
    is found."""
    out = crop.parent / DIR / f"{crop.stem}_filled.jpg"
    none = out.with_suffix(".none")
    if out.exists():
        return out
    if none.exists() or crop.parent.name == DIR:
        return crop
    img = cv2.imread(str(crop))
    at = hole(img) if img is not None else None
    out.parent.mkdir(exist_ok=True)
    if at is None:
        none.touch()
        return crop
    cv2.circle(img, at[:2], int(at[2] * 1.02), (128, 128, 128), -1)
    tmp = out.with_name(f"{out.stem}.{threading.get_ident()}.jpg")
    cv2.imwrite(str(tmp), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
    tmp.replace(out)
    return out


def crops(run_dir: Path, crop: str, margin: float = 1.08, turns: int = 4,
          fill_hole: bool = False) -> list[Path]:
    """The label of RUN_DIR/crop, cut out and turned 0, 90, 180 and 270 degrees, written
    once to RUN_DIR/labels/; [] when no label circle is found."""
    out = run_dir / DIR
    names = [out / f"{Path(crop).stem}_r{k}.jpg" for k in range(turns)]
    if all(p.exists() for p in names):
        return names
    img = cv2.imread(str(filled(run_dir / crop) if fill_hole else run_dir / crop))
    box = find(img) if img is not None else None
    if box is None:
        return []
    x, y, r = box
    r = int(r * margin)
    c = img[max(0, y - r):y + r, max(0, x - r):x + r]
    out.mkdir(exist_ok=True)
    for k, p in enumerate(names):
        cv2.imwrite(str(p), np.ascontiguousarray(np.rot90(c, k)),
                    [cv2.IMWRITE_JPEG_QUALITY, 92])
    return names
