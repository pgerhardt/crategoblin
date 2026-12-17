"""`cg export JOB FOLDER`: a crate's album covers and full-size stills as plain files.

What is kept on this machine is copied; only a cover never fetched before is asked of Discogs,
and a frame is taken from the video again only when the kept picture is smaller than the video.
An unsure row gets its still and no cover: the name may be wrong. The folder must be new, so
nothing in it is ever written over."""
from __future__ import annotations

import csv
import re
import shutil
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HEAD = ["file", "time in crate", "artist", "title", "sure or unsure", "pixels", "picture",
        "cover file", "cover", "Discogs link", "app link"]


def safe(s: str) -> str:
    """A name that can be a file's on any computer."""
    return re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", s)).strip(" .")[:110]


def kept_cover(r: dict, art_dir: Path, covers_dir: Path) -> Path | None:
    """The cover of this row's record already on the machine."""
    kind, rid = r.get("kind"), str(r.get("id"))
    ids = [rid] if kind == "release" else []
    if len(r.get("pressing_ids") or []) == 1:
        ids.append(str(r["pressing_ids"][0]))
    files = [art_dir / f"{i}.jpg" for i in ids]
    files += [covers_dir / f"{kind}-{rid}.jpg"]
    files += [art_dir / f"{i}.jpg" for i in r.get("common_ids") or []]
    return next((f for f in files if f.is_file()), None)


def pixels(f: Path) -> tuple[int, int] | None:
    """Width and height, from the head of the file only."""
    from PIL import Image

    try:
        with Image.open(f) as im:
            return im.size
    except OSError:
        return None


def still(src: Path, at: float, out: Path, full: int, frame: Callable | None) -> str:
    """The row's picture at full size: the kept one, or the same moment of the video. Says which."""
    import cv2
    import numpy as np

    from crategoblin.video.segment import sharpness

    size = pixels(src)
    if size and (max(size) >= full or frame is None):
        shutil.copyfile(src, out)
        return "kept picture" if max(size) >= full else "small picture only"
    if frame is None:
        return "no picture"
    im = cv2.imread(str(src)) if size else None

    def small(a):
        return cv2.resize(cv2.cvtColor(a, cv2.COLOR_BGR2GRAY), (288, 512)).astype(np.float32)

    best = None
    for d in (0.0, -0.1, 0.1, -0.2, 0.2):  # the kept picture's time is rounded to a tenth
        try:
            a = frame(max(0.0, at + d))[:, :, ::-1]  # RGB to BGR
        except ValueError:
            continue  # past the end
        if im is None or np.corrcoef(small(a).ravel(), small(im).ravel())[0, 1] > 0.9:
            s = sharpness(a)
            if best is None or s > best[0]:
                best = (s, a)
    if best and (im is None or max(best[1].shape) > max(im.shape)):
        cv2.imwrite(str(out), best[1], [cv2.IMWRITE_JPEG_QUALITY, 95])
        return "frame taken again from the video"
    if im is None:
        return "no picture"
    shutil.copyfile(src, out)
    return "small picture only"


def export(recs: list[dict], run: Path, job: str, out: Path, art_dir: Path, covers_dir: Path,
           fetch: Callable[[str, str], Path | None] | None = None, frame: Callable | None = None,
           full: int = 3000, site: str = "") -> dict:
    """Writes the folder and its index.csv; the counts of what went in."""
    out.mkdir(parents=True)  # fails when it is there
    rows, n = [HEAD], {"records": len(recs), "stills": 0, "covers": 0, "fetched": 0,
                       "unsure": 0, "no cover": 0, "frames": 0}
    recs = sorted(recs, key=lambda r: float(r["t"]))

    def picture(a: tuple[int, dict]) -> tuple[str, Path, str, tuple[int, int] | None]:
        k, r = a
        t, crop = float(r["t"]), str(r.get("crop") or "")
        name = safe(f"{r.get('artist') or ''} - {r.get('title') or ''}") if (
            r.get("artist") or r.get("title")) else "not named"
        stem = f"{k:03d}_{int(t // 60)}m{int(t % 60):02d}s_{name}"
        pic, m = out / f"{stem}.jpg", re.search(r"_(\d+\.\d)s", crop)
        how = still(run / crop, float(m[1]) if m else t, pic, full, frame)
        return stem, pic, how, pixels(pic)

    with ThreadPoolExecutor(6) as ex:
        pics = list(ex.map(picture, enumerate(recs, 1)))
    for r, (stem, pic, how, size) in zip(recs, pics, strict=True):
        t = float(r["t"])
        n["stills"] += bool(size)
        n["frames"] += how.startswith("frame")
        link, saved, said = "", "", ""
        if r.get("kind") in ("master", "release"):
            link = f"https://www.discogs.com/{r['kind']}/{r['id']}"
            if r.get("check"):
                said = "none: the name is unsure"
                n["unsure"] += 1
            else:
                f = kept_cover(r, art_dir, covers_dir)
                said = "kept copy"
                if f is None and fetch:
                    f, said = fetch(r["kind"], str(r["id"])), "fetched from Discogs"
                    n["fetched"] += bool(f)
                if f:
                    saved = f"{stem}_cover.jpg"
                    shutil.copyfile(f, out / saved)
                    n["covers"] += 1
                else:
                    said = "none kept, or Discogs has none"
                    n["no cover"] += 1
        rows.append([pic.name if size else "", f"{int(t // 60)}:{int(t % 60):02d}",
                     r.get("artist") or "", r.get("title") or "",
                     "unsure" if r.get("check") else "sure",
                     f"{size[0]}x{size[1]}" if size else "", how, saved, said, link,
                     f"{site}/jobs/{job}/results#rec={job}/{t:.1f}" if site else ""])
    with open(out / "index.csv", "w", newline="", encoding="utf-8-sig") as h:
        csv.writer(h).writerows(rows)
    return n
