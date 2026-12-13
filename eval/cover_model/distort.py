"""Store-like distortions of a clean cover scan (docs/cover-model-plan.md): what a record
looks like flipped forward in a crate, filmed on a phone. Pure OpenCV + numpy, seeded.

    view = distort(scan_bgr, np.random.default_rng(seed), cfg)
"""
from __future__ import annotations

import cv2
import numpy as np

DEFAULTS = {
    "tilt": 0.25,          # largest corner shift, as a share of the side (about 25 degrees)
    "occlude": (0.10, 0.50),  # the next sleeve covers this share from the top or a side
    "p_occlude": 0.6,
    "p_hand": 0.25,
    "p_glare": 0.5,
    "p_wrap": 0.3,         # shrink-wrap streaks
    "p_sticker": 0.2,
    "p_wear": 0.2,
    "blur": 7,             # largest motion-blur kernel
    "jpeg": (60, 90),
    "small": (0.25, 0.8),  # down-scale before up-scaling back
    "frame": 0.15,         # extra margin of crate around the cover
    "out": 256,
}


def _cfg(cfg: dict | None) -> dict:
    return {**DEFAULTS, **(cfg or {})}


def perspective(img, rng, amount):
    h, w = img.shape[:2]
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    d = rng.uniform(-amount, amount, (4, 2)) * [w, h]
    d[:, 1] = np.abs(d[:, 1]) * np.array([1, 1, -1, -1])  # top edge leans back
    dst = (src + d).astype(np.float32)
    m = cv2.getPerspectiveTransform(src, dst)
    return cv2.warpPerspective(img, m, (w, h), borderMode=cv2.BORDER_REPLICATE)


def frame(img, rng, margin):
    """Put the cover in a crate: neighbouring sleeve edges and a dark gap around it."""
    h, w = img.shape[:2]
    m = int(margin * max(h, w))
    if m < 2:
        return img
    base = rng.integers(20, 200, 3).astype(np.uint8)
    canvas = np.empty((h + 2 * m, w + 2 * m, 3), np.uint8)
    canvas[:] = base
    for _ in range(int(rng.integers(2, 6))):  # other sleeves' edges
        x = int(rng.integers(0, canvas.shape[1]))
        cv2.rectangle(canvas, (x, 0), (x + int(rng.integers(3, m + 4)), canvas.shape[0]),
                      rng.integers(0, 255, 3).tolist(), -1)
    canvas[m:m + h, m:m + w] = img
    dx, dy = rng.integers(-m // 2, m // 2 + 1, 2)
    y0, x0 = m // 2 + dy + m // 2, m // 2 + dx + m // 2
    y0, x0 = int(np.clip(y0, 0, 2 * m)), int(np.clip(x0, 0, 2 * m))
    return canvas[y0:y0 + h + m, x0:x0 + w + m]


def occlude(img, rng, lo, hi):
    h, w = img.shape[:2]
    s = rng.uniform(lo, hi)
    colour = rng.integers(0, 255, 3).tolist()
    side = rng.integers(0, 3)  # 0 top (the sleeve in front), 1 left, 2 right
    out = img.copy()
    if side == 0:
        out[: int(h * s)] = colour
    elif side == 1:
        out[:, : int(w * s)] = colour
    else:
        out[:, w - int(w * s):] = colour
    return out


def hand(img, rng):
    h, w = img.shape[:2]
    out = img.copy()
    c = (int(rng.uniform(0, w)), int(rng.choice([rng.uniform(0, h * .2), rng.uniform(h * .8, h)])))
    axes = (int(w * rng.uniform(.06, .14)), int(h * rng.uniform(.1, .2)))
    skin = (int(rng.integers(60, 140)), int(rng.integers(100, 170)), int(rng.integers(150, 230)))
    cv2.ellipse(out, c, axes, float(rng.uniform(0, 180)), 0, 360, skin, -1)
    return out


def glare(img, rng):
    h, w = img.shape[:2]
    mask = np.zeros((h, w), np.float32)
    c = (int(rng.uniform(0, w)), int(rng.uniform(0, h)))
    cv2.ellipse(mask, c, (int(w * rng.uniform(.1, .4)), int(h * rng.uniform(.05, .2))),
                float(rng.uniform(0, 180)), 0, 360, 1.0, -1)
    mask = cv2.GaussianBlur(mask, (0, 0), max(h, w) * .05)
    a = rng.uniform(.4, .9)
    return np.clip(img + (mask[..., None] * a * 255), 0, 255).astype(np.uint8)


def wrap(img, rng):
    h, w = img.shape[:2]
    mask = np.zeros((h, w), np.float32)
    for _ in range(int(rng.integers(1, 4))):
        x = int(rng.uniform(0, w))
        cv2.line(mask, (x, 0), (x + int(rng.uniform(-w * .3, w * .3)), h), 1.0,
                 max(1, int(w * rng.uniform(.005, .03))))
    mask = cv2.GaussianBlur(mask, (0, 0), 3)
    return np.clip(img + mask[..., None] * rng.uniform(80, 180), 0, 255).astype(np.uint8)


def sticker(img, rng):
    h, w = img.shape[:2]
    out = img.copy()
    x, y = int(rng.uniform(0, w * .8)), int(rng.uniform(0, h * .8))
    sw, sh = int(w * rng.uniform(.08, .2)), int(h * rng.uniform(.05, .1))
    cv2.rectangle(out, (x, y), (x + sw, y + sh), (int(rng.integers(180, 255)),) * 3, -1)
    cv2.putText(out, f"${int(rng.integers(1, 30))}", (x + 2, y + sh - 3),
                cv2.FONT_HERSHEY_SIMPLEX, max(.3, sh / 30), (20, 20, 20), 1)
    return out


def wear(img, rng):
    h, w = img.shape[:2]
    out = img.astype(np.float32)
    c, r = (w // 2, h // 2), int(min(h, w) * rng.uniform(.38, .46))
    ring = np.zeros((h, w), np.float32)
    cv2.circle(ring, c, r, 1.0, max(2, int(min(h, w) * .03)))
    ring = cv2.GaussianBlur(ring, (0, 0), 4)
    out = out * (1 - ring[..., None] * .25) + ring[..., None] * 60
    fade = np.linspace(rng.uniform(.75, 1), 1, w, dtype=np.float32)[None, :, None]
    return np.clip(out * fade, 0, 255).astype(np.uint8)


def colour(img, rng):
    gains = rng.uniform(.75, 1.25, 3).astype(np.float32)
    if rng.random() < .4:  # fluorescent green / warm tungsten
        gains *= np.array([.9, 1.08, .9] if rng.random() < .5 else [.8, .95, 1.15], np.float32)
    exp = rng.uniform(.6, 1.3)
    return np.clip(img.astype(np.float32) * gains * exp, 0, 255).astype(np.uint8)


def blur(img, rng, k):
    k = int(rng.integers(1, max(2, k) + 1))
    if k < 3:
        return img
    kern = np.zeros((k, k), np.float32)
    kern[k // 2] = 1
    m = cv2.getRotationMatrix2D((k / 2 - .5, k / 2 - .5), float(rng.uniform(0, 180)), 1)
    kern = cv2.warpAffine(kern, m, (k, k))
    return cv2.filter2D(img, -1, kern / max(kern.sum(), 1e-6))


def compress(img, rng, small, q):
    h, w = img.shape[:2]
    s = rng.uniform(*small)
    img = cv2.resize(img, (max(16, int(w * s)), max(16, int(h * s))), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, int(rng.integers(q[0], q[1] + 1))])
    img = cv2.imdecode(buf, cv2.IMREAD_COLOR) if ok else img
    return cv2.resize(img, (w, h), interpolation=cv2.INTER_LINEAR)


def distort(scan: np.ndarray, rng: np.random.Generator, cfg: dict | None = None) -> np.ndarray:
    """One crate-like view of a clean cover scan (BGR in, BGR square `out` px)."""
    c = _cfg(cfg)
    img = cv2.resize(scan, (c["out"], c["out"]), interpolation=cv2.INTER_AREA)
    if rng.random() < c["p_wear"]:
        img = wear(img, rng)
    if rng.random() < c["p_sticker"]:
        img = sticker(img, rng)
    img = frame(img, rng, c["frame"])
    img = perspective(img, rng, c["tilt"])
    if rng.random() < c["p_occlude"]:
        img = occlude(img, rng, *c["occlude"])
    if rng.random() < c["p_hand"]:
        img = hand(img, rng)
    if rng.random() < c["p_glare"]:
        img = glare(img, rng)
    if rng.random() < c["p_wrap"]:
        img = wrap(img, rng)
    img = colour(img, rng)
    img = blur(img, rng, c["blur"])
    img = compress(img, rng, c["small"], c["jpeg"])
    return cv2.resize(img, (c["out"], c["out"]), interpolation=cv2.INTER_AREA)
