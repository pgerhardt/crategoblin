"""Find the front record cover in a frame and cut it out at full resolution.

The segmenter keeps whole frames; the cover is usually the large, roughly square, tilted
shape in the middle. `find_quad` looks for it with classical edges and contours: the
four corners of the biggest convex, cover-shaped outline in the frame's middle band.
`cut` returns the cover's bounding box with a margin (plain crop), `straighten` warps the
four corners to an upright square. Any doubt about the outline gives None, so callers
fall back to the whole frame or the plain crop, never to a garbage image.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import cv2
import numpy as np


def _order(pts: np.ndarray) -> np.ndarray:
    """Corners as top-left, top-right, bottom-right, bottom-left."""
    s, d = pts.sum(1), np.diff(pts, axis=1).ravel()
    return np.array([pts[s.argmin()], pts[d.argmin()], pts[s.argmax()], pts[d.argmax()]],
                    dtype=np.float32)


def _angles_ok(q: np.ndarray, lo: float, hi: float) -> bool:
    for i in range(4):
        a, b, c = q[i - 1], q[i], q[(i + 1) % 4]
        v1, v2 = a - b, c - b
        cos = float(v1 @ v2 / (np.linalg.norm(v1) * np.linalg.norm(v2) + 1e-9))
        ang = np.degrees(np.arccos(np.clip(cos, -1, 1)))
        if not lo <= ang <= hi:
            return False
    return True


def find_quad(img: np.ndarray, cfg: dict) -> np.ndarray | None:
    """Four corners (full-resolution pixels, ordered) of the front cover, or None."""
    h, w = img.shape[:2]
    scale = float(cfg.get("detect_long_side", 800)) / max(h, w)
    small = cv2.resize(img, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA)
    sh, sw = small.shape[:2]
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    gray = cv2.bilateralFilter(gray, 7, 50, 50)
    edges = cv2.Canny(gray, 40, 120)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    area_min = float(cfg.get("min_area", 0.12)) * sh * sw
    area_max = float(cfg.get("max_area", 0.75)) * sh * sw
    top, bottom = cfg.get("band", (0.2, 0.95))
    best, best_area = None, 0.0
    for c in contours:
        hull = cv2.convexHull(c)
        area = cv2.contourArea(hull)
        if not area_min <= area <= area_max or area <= best_area:
            continue
        approx = cv2.approxPolyDP(hull, 0.03 * cv2.arcLength(hull, True), True)
        if len(approx) != 4:
            continue
        q = _order(approx.reshape(4, 2).astype(np.float32))
        cy = q[:, 1].mean() / sh
        if not top <= cy <= bottom:
            continue
        if not _angles_ok(q, *cfg.get("angles", (55.0, 125.0))):
            continue
        wd = (np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3])) / 2
        ht = (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / 2
        lo, hi = cfg.get("aspect", (0.55, 1.8))
        if not lo <= wd / max(ht, 1) <= hi:
            continue
        best, best_area = q, area
    return None if best is None else best / scale


def cut(img: np.ndarray, quad: np.ndarray, margin: float = 0.03) -> np.ndarray:
    """The cover's bounding box (plus a margin), at the frame's own resolution."""
    h, w = img.shape[:2]
    x0, y0 = quad.min(0)
    x1, y1 = quad.max(0)
    mx, my = (x1 - x0) * margin, (y1 - y0) * margin
    x0, y0 = max(0, int(x0 - mx)), max(0, int(y0 - my))
    x1, y1 = min(w, int(x1 + mx)), min(h, int(y1 + my))
    return img[y0:y1, x0:x1]


def straighten(img: np.ndarray, quad: np.ndarray, max_side: int = 2048) -> np.ndarray:
    """The cover warped to an upright square (record covers are square)."""
    q = _order(quad.astype(np.float32))
    side = int(min(max_side, max(np.linalg.norm(q[1] - q[0]), np.linalg.norm(q[2] - q[3]),
                                 np.linalg.norm(q[3] - q[0]), np.linalg.norm(q[2] - q[1]))))
    dst = np.array([[0, 0], [side - 1, 0], [side - 1, side - 1], [0, side - 1]], np.float32)
    return cv2.warpPerspective(img, cv2.getPerspectiveTransform(q, dst), (side, side),
                               flags=cv2.INTER_AREA)


CORNERS_PROMPT = (
    "Find the one record album cover that faces the camera, in front of the others. "
    'Give its four corners as JSON: {"corners": [[x,y],[x,y],[x,y],[x,y]]} in order '
    "top-left, top-right, bottom-right, bottom-left, with x and y from 0 to 1000 relative "
    'to the image. If no cover is fully visible, answer {"corners": []}.')


def corners_from_answer(answer: str, shape: tuple, cfg: dict | None = None
                        ) -> np.ndarray | None:
    """The model's corners in pixels, or None when the answer is no plausible cover.

    Accepts four [x, y] points, or a box [x0, y0, x1, y1] given in their place."""
    cfg = cfg or {}
    h, w = shape[:2]
    m = re.search(r"\{.*\}", answer or "", re.DOTALL)
    try:
        pts = json.loads(m.group(0))["corners"] if m else None
    except (ValueError, KeyError, TypeError):
        return None
    if not pts:
        return None
    try:
        if all(len(p) == 2 for p in pts) and len(pts) == 4:
            q = np.array(pts, np.float32)
        elif len(pts[0]) == 4:
            x0, y0, x1, y1 = pts[0]
            q = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], np.float32)
        else:
            return None
    except (TypeError, ValueError):
        return None
    q = np.clip(q, 0, 1000) * [w / 1000, h / 1000]
    x0, y0 = q.min(0)
    x1, y1 = q.max(0)
    bw, bh = x1 - x0, y1 - y0
    if cv2.contourArea(q.astype(np.float32)) < 0.5 * bw * bh:  # a line or a bow tie
        return None
    if bw * bh < float(cfg.get("min_area", 0.12)) * w * h:
        return None
    lo, hi = cfg.get("aspect", (0.5, 2.4))
    if not lo <= bw / max(bh, 1) <= hi:
        return None
    return q.astype(np.float32)


def refine_and_straighten(crop: np.ndarray, cfg: dict) -> np.ndarray | None:
    """Within a cut-out cover, find its exact outline and warp it square; None if the
    outline is not clear (then the plain cut is used)."""
    q = find_quad(crop, {"min_area": cfg.get("refine_min_area", 0.45), "max_area": 0.99,
                         "band": (0.0, 1.0), "angles": cfg.get("angles", (60.0, 120.0)),
                         "aspect": cfg.get("aspect", (0.6, 1.7)),
                         "detect_long_side": cfg.get("detect_long_side", 800)})
    return None if q is None else straighten(crop, q, int(cfg.get("max_side", 2048)))


def is_rectangle(q: np.ndarray, tol: float = 0.02) -> bool:
    """Whether four corners are just an upright box (nothing to straighten)."""
    q = _order(q.astype(np.float32))
    span = float(np.ptp(q, axis=0).max()) or 1.0
    return (abs(q[0, 1] - q[1, 1]) < tol * span and abs(q[3, 1] - q[2, 1]) < tol * span
            and abs(q[0, 0] - q[3, 0]) < tol * span and abs(q[1, 0] - q[2, 0]) < tol * span)


def straighten_frame(img: np.ndarray, q: np.ndarray, cfg: dict) -> np.ndarray | None:
    """The cover straightened from the model's corners when they describe a tilted
    quadrilateral with sane angles; None otherwise (use the plain cut)."""
    if is_rectangle(q) or not _angles_ok(_order(q), *cfg.get("angles", (60.0, 120.0))):
        return None
    return straighten(img, q, int(cfg.get("max_side", 2048)))


def thumbnail(img: np.ndarray, q: np.ndarray | None, px: int, cfg: dict) -> np.ndarray | None:
    """A px-square picture of the cover, straightened from its corners; None when the
    corners are missing or not a sane cover outline (the caller keeps its plain crop)."""
    if q is None or not _angles_ok(_order(q), *cfg.get("angles", (60.0, 120.0))):
        return None
    sq = straighten(img, q, int(cfg.get("max_side", 2048)))
    return cv2.resize(sq, (px, px), interpolation=cv2.INTER_AREA)


PICK = "pick.json"


def pick_pictures(run: Path, ask, cfg: dict, crops: list[str]) -> dict[str, str]:
    """{crop: other crop} for records better pictured by another view of theirs, written to
    covers/pick.json. A record's own crop can show it with the one before fallen back over
    its lower half; another view that names the same record (a merged sighting, or a glimpse
    as it was flipped) may show it whole. The view with the largest cover outline wins, when
    it is [cover] pick_gain times the crop's own."""
    from concurrent.futures import ThreadPoolExecutor

    gain = float(cfg.get("pick_gain", 0))
    f = next((run / n for n in ("predictions_claude.json", "predictions_vlm.json",
                                "predictions_ocr.json") if (run / n).exists()), None)
    segs = run / "predictions.json"
    if not gain or f is None or not segs.exists():
        return {}
    at = {round(float(s["t"]), 2): s["crop"] for s in json.loads(segs.read_text())
          if s.get("crop")}
    views: dict[str, list[str]] = {}
    for e in json.loads(f.read_text()):
        if e.get("crop") in crops:
            more = [at.get(round(float(t), 2)) for t in [e["t"], *e.get("merged_t", [])]]
            more += e.get("glimpse_crops", [])
            views[e["crop"]] = [c for c in dict.fromkeys(more)
                                if c and c != e["crop"] and (run / c).exists()]

    def size(crop: str, other: bool = False) -> float:
        img = cv2.imread(str(run / crop))
        q = None if img is None else corners_from_answer(ask(run / crop, CORNERS_PROMPT),
                                                         img.shape, cfg)
        if q is None:
            return 0.0
        h, w = img.shape[:2]
        a, b = sorted(sorted(q.tolist(), key=lambda p: p[1])[:2])  # the two upper corners
        if other and abs(b[1] - a[1]) > float(cfg.get("pick_tilt", 1)) * abs(b[0] - a[0]):
            return 0.0  # held at a slant, on its way out of the crate
        return float(cv2.contourArea(q)) / (h * w)

    def one(crop: str) -> str | None:
        best = max(views[crop], key=lambda c: size(c, True))
        return best if size(best, True) > gain * size(crop) else None

    todo = [c for c in crops if views.get(c)]
    with ThreadPoolExecutor(max(1, int(cfg.get("workers", 1)))) as ex:
        picks = {c: p for c, p in zip(todo, ex.map(one, todo)) if p}
    (run / "covers").mkdir(exist_ok=True)
    (run / "covers" / PICK).write_text(json.dumps(picks, indent=1))
    return picks


def picture_of(run: Path, crop: str) -> str:
    """The crop that pictures this one's record (pick_pictures)."""
    f = run / "covers" / PICK
    return json.loads(f.read_text()).get(crop, crop) if f.exists() else crop


def make_thumbs(run: Path, ask, px: int, cfg: dict, crops: list[str] | None = None) -> dict:
    """Straightened thumbnails, covers/<crop>, for every record ranked in a run.

    `crops` defaults to the ranked list's (it may be given before pricing, from the names).
    `ask(crop_path, prompt)` is the local model, asked `cfg["workers"]` crops at a time
    (the server batches them). Returns {crop: "straight" | "plain"}, in list order;
    a crop marked plain gets no file here, so the web app falls back to its plain crop."""
    from concurrent.futures import ThreadPoolExecutor

    out = run / "covers"
    out.mkdir(exist_ok=True)

    def one(crop: str) -> str | None:
        src = run / picks.get(crop, crop)
        img = cv2.imread(str(src)) if src.exists() else None
        if img is None:
            return None
        q = corners_from_answer(ask(src, CORNERS_PROMPT), img.shape, cfg)
        th = thumbnail(img, q, px, cfg)
        if th is not None:
            cv2.imwrite(str(out / crop), th, [cv2.IMWRITE_JPEG_QUALITY, 82])
        return "plain" if th is None else "straight"

    if crops is None:
        ranked = json.loads((run / "ranked.json").read_text())
        crops = list(dict.fromkeys(r["crop"] for r in ranked if r.get("crop")))
    picks = pick_pictures(run, ask, cfg, crops)
    with ThreadPoolExecutor(max(1, int(cfg.get("workers", 1)))) as ex:
        got = list(ex.map(one, crops))
    done = {c: g for c, g in zip(crops, got) if g is not None}
    (out / "index.json").write_text(json.dumps(done, indent=1))
    return done
