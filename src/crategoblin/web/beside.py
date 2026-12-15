"""The owner's still beside a Discogs entry's own photo, turned and scaled to match it, and
where the codes printed on the label sit in each ("ED 2001 bottom left, S-102 bottom right").

For entries that read the same in a list: of each entry's photos the one that shows the same
side is found by matching print (SIFT, an affine fit), the still is warped onto it, and the
codes are read off both (RapidOCR on the CPU). A code that sits elsewhere on one entry's label
than on another's tells them apart, and the still says which one it agrees with. It never
picks: the owner does."""
from __future__ import annotations

import re
import threading
from collections.abc import Callable
from pathlib import Path

import numpy as np

CODE = re.compile(r"\(?[A-Z0-9]{0,4}[ .-]{0,2}\d{2,}[A-Z0-9 .-]*\)?")
ALIKE = str.maketrans({"5": "s", "0": "o", "1": "i", "l": "i", "8": "b"})  # read for each other


def _key(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower()).translate(ALIKE)


def _prints(img):
    import cv2

    return cv2.SIFT_create(3000).detectAndCompute(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), None)


def fit(own, pic) -> tuple[int, np.ndarray | None]:
    """(print points that agree, the affine map from `own` onto `pic`)."""
    import cv2

    (ko, do), (kp, dp) = own, pic
    if do is None or dp is None or len(do) < 8 or len(dp) < 8:
        return 0, None
    good = [a for a, b in (m for m in cv2.BFMatcher().knnMatch(do, dp, k=2) if len(m) == 2)
            if a.distance < 0.78 * b.distance]
    if len(good) < 8:
        return 0, None
    m, hit = cv2.estimateAffine2D(np.float32([ko[a.queryIdx].pt for a in good]),
                                  np.float32([kp[a.trainIdx].pt for a in good]),
                                  ransacReprojThreshold=6)
    if m is None or np.linalg.det(m[:, :2]) <= 0:  # mirrored: not a photo of the same side
        return 0, None
    return int(hit.sum()), m


def codes(lines: list[dict]) -> dict[str, tuple[str, str]]:
    """{code: (as printed, where it sits)} of what was read off one label."""
    out = {}
    for x in lines:
        text = x["text"].strip()
        if x["conf"] < 0.8 or not CODE.fullmatch(text) or sum(c.isdigit() for c in text) < 3:
            continue
        a, b, c, d = x["box"]
        mid, row = (a + c) / 2, (b + d) / 2
        side = "left" if mid < 0.42 else "right" if mid > 0.58 else ""
        high = "top" if row < 0.4 else "bottom" if row > 0.57 else ""
        out[_key(text)] = (text.strip("() "), " ".join(x for x in (high, side) if x) or "middle")
    return out


def places(each: dict[str, dict], mine: dict[str, dict]) -> dict[str, dict]:
    """What the codes say: {entry: {"where": text, "fits": True, False or None}}. Only codes
    read on every entry, and only when one of them sits elsewhere on some entry."""
    shared = set.intersection(*(set(x) for x in each.values())) if len(each) > 1 else set()
    moved = [k for k in shared if len({x[k][1] for x in each.values()}) > 1]
    if not moved:
        return {}
    out = {}
    for ref, x in each.items():
        own = mine.get(ref) or {}
        seen = [own[k][1] == x[k][1] for k in moved if k in own]
        name = {k: x[k][0] for k in moved}
        out[ref] = {"where": ", ".join(f"{name[k]} {x[k][1]}" for k in sorted(
            moved, key=lambda k: ("right" in x[k][1], name[k]))), "fits": all(seen) if seen else None}
    if sum(bool(v["fits"]) for v in out.values()) != 1:  # it has to agree with one, and only one
        for v in out.values():
            v["fits"] = None
    return out


_one = threading.Lock()
_reader: list[Callable] = []


def read(path: Path) -> list[dict]:
    if not _reader:
        from crategoblin.identify.ocr import rapidocr_engine

        _reader.append(rapidocr_engine(False))
    return _reader[0](path)


def compare(own: Path, pics: dict[str, list[Path]], out_dir: Path, stem: str, least: int = 40,
            reader: Callable[[Path], list[dict]] | None = None) -> dict[str, dict]:
    """{entry: {"n": which photo, "mine": file in out_dir, "where", "fits"}} for the entries
    with a photo of the same side; {} for one without."""
    import cv2

    reader = reader or read
    img = cv2.imread(str(own))
    if img is None:
        return {}
    f = min(1.0, 1800 / max(img.shape[:2]))
    img = cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA) if f < 1 else img
    out: dict[str, dict] = {}
    read_pic, read_own = {}, {}
    with _one:
        prints = _prints(img)
        out_dir.mkdir(parents=True, exist_ok=True)
        for ref, files in pics.items():
            best = (0, None, 0, None)
            for n, file in enumerate(files):
                pic = cv2.imread(str(file)) if file else None
                if pic is None:
                    continue
                score, m = fit(prints, _prints(pic))
                if score > best[0]:
                    best = (score, m, n, pic)
            score, m, n, pic = best
            out[ref] = {}
            if score < least:
                continue
            h, w = pic.shape[:2]
            warped = cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REPLICATE)
            name = f"{stem}-{ref}.jpg"
            cv2.imwrite(str(out_dir / name), warped, [cv2.IMWRITE_JPEG_QUALITY, 88])
            out[ref] = {"n": n, "mine": name, "points": score}
            for im, kept in ((pic, read_pic), (warped, read_own)):
                big = out_dir / f"{stem}-read.png"
                cv2.imwrite(str(big), cv2.resize(im, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC))
                kept[ref] = codes(reader(big))
                big.unlink(missing_ok=True)
        said = places(read_pic, read_own) if len(read_pic) == len(pics) else {}
    for ref, x in said.items():
        out[ref].update(x)
    return out
