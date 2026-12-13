"""A single's centre label cut out of a frame, for a second, closer reading of its catalog
number (45s mode). The frame is sent to the model shrunk to [vlm] image_long_side, where
the small print of a label is a few pixels high; the label alone, at full resolution and
in four turns, reads far better ("Bell 45-159" from the frame, "45-150" from the label)."""
from __future__ import annotations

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


def crops(run_dir: Path, crop: str, margin: float = 1.08, turns: int = 4) -> list[Path]:
    """The label of RUN_DIR/crop, cut out and turned 0, 90, 180 and 270 degrees, written
    once to RUN_DIR/labels/; [] when no label circle is found."""
    out = run_dir / DIR
    names = [out / f"{Path(crop).stem}_r{k}.jpg" for k in range(turns)]
    if all(p.exists() for p in names):
        return names
    img = cv2.imread(str(run_dir / crop))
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
