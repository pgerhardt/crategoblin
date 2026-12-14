"""Catalog cover art for confident matches (display only).

A sure record's list picture becomes the Discogs image of the release that stands for it
(the release itself, or the most-owned pressing of the album; for a 45 its own release
image when it has one). Unsure records keep the video still, so a wrong name never hides
behind the right-looking cover. The details view shows both side by side.

Run after pricing (`cg art RUN`, the last stage), so it never slows the results. Release
data comes from the read-only Discogs cache; each image is downloaded once, spaced
[art] spacing_seconds apart, kept under [art] dir (shared by every crate) and served by
the app behind its own sign-in: the phone never loads Discogs directly.
"""
from __future__ import annotations

import io
import json
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

from PIL import Image

FILE = "art.json"
USER_AGENT = "record-prices/0.1"  # generic: no names, accounts or contacts
Fetch = Callable[[str], bytes]


def pick(rel: dict) -> str | None:
    """The release's primary image (else its first)."""
    imgs = [i for i in rel.get("images") or [] if i.get("uri")]
    prim = [i for i in imgs if i.get("type") == "primary"]
    return (prim or imgs or [{}])[0].get("uri")


def http_fetch(url: str) -> bytes:
    """An image from Discogs' image host only."""
    if not url.startswith("https://i.discogs.com/"):
        raise OSError("not a Discogs image")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read(8 * 1024 * 1024)


def save(data: bytes, dest: Path, side: int, thumb: int) -> bool:
    """Keep a picture at most `side` px and a square thumbnail; False if not an image."""
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:  # noqa: BLE001 - not a picture: keep the still
        return False
    im = im.convert("RGB")
    dest.parent.mkdir(parents=True, exist_ok=True)
    big = im.copy()
    big.thumbnail((side, side))
    big.save(dest.with_suffix(".tmp"), "JPEG", quality=88)
    dest.with_suffix(".tmp").replace(dest)
    w, h = im.size
    s = min(w, h)
    sq = im.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s))
    sq = sq.resize((thumb, thumb), Image.LANCZOS)
    t = thumb_path(dest)
    sq.save(t.with_suffix(".tmp"), "JPEG", quality=85)
    t.with_suffix(".tmp").replace(t)
    return True


def thumb_path(dest: Path) -> Path:
    return dest.with_name(dest.stem + "-t.jpg")


def release_of(r: dict) -> str | None:
    if r.get("kind") == "release":
        return str(r["id"])
    ids = r.get("common_ids") or []
    return str(ids[0]) if ids else None


def run(run_dir: Path, client, cfg: dict, art_dir: Path, thumb: int,
        fetch: Fetch = http_fetch, sleep: Callable[[float], None] = time.sleep,
        log: Callable[[str], None] = print) -> dict:
    """Fetch the art of every sure record of a run; write run/art.json."""
    from crategoblin.price.discogs import DiscogsError

    recs = json.loads((run_dir / "ranked.json").read_text())
    out: dict[str, str] = {}
    got = 0
    for r in recs:
        if r.get("check"):
            continue
        rid = release_of(r)
        if not rid or not rid.isdigit():
            continue
        dest = art_dir / f"{rid}.jpg"
        if not dest.exists():
            try:
                url = pick(client.release(rid))
            except DiscogsError:
                continue
            if not url:
                continue
            if got:
                sleep(float(cfg.get("spacing_seconds", 1.0)))
            try:
                data = fetch(url)
            except OSError:
                continue
            got += 1
            if not save(data, dest, int(cfg.get("side", 600)), thumb):
                continue
        out[f"{r['kind']}-{r['id']}"] = rid
    tmp = run_dir / (FILE + ".tmp")
    tmp.write_text(json.dumps(out))
    tmp.replace(run_dir / FILE)
    log(f"art: {len(out)} covers ({got} downloaded)")
    return out


def merge(recs: list[dict], run_dir: Path) -> list[dict]:
    """r["art"] = the release id whose picture to show, for sure records only."""
    f = run_dir / FILE
    try:
        a = json.loads(f.read_text()) if f.exists() else {}
    except (OSError, ValueError):
        a = {}
    for r in recs:
        rid = a.get(f"{r.get('kind')}-{r.get('id')}")
        if rid and not r.get("check"):
            r["art"] = rid
        else:
            r.pop("art", None)
    return recs
