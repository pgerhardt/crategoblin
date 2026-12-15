"""Name records from the text on their covers: local OCR, then a catalog search.

`cg identify RUN_DIR` reads RUN_DIR/predictions.json from `cg segment`, OCRs each crop
(cached in RUN_DIR/ocr_cache.json), searches the local Discogs catalog with the biggest text
on the cover, and names the crop only when one record is a clear winner.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from rapidfuzz import fuzz, process, utils

from crategoblin.identify import catalog

# One OCR'd line: {"text": str, "conf": float, "height": float (box height in pixels),
#                  "box": [x0, y0, x1, y1] as fractions of the image}
Line = dict
OcrFn = Callable[[Path], list[Line]]

CACHE_NAME = "ocr_cache_v2.json"  # v2 lines carry "upside_down"


def preload_cuda() -> None:
    """Load the CUDA 13 / cuDNN 9 libraries pip installed into the venv (onnxruntime-gpu's
    [cuda,cudnn] extras), which onnxruntime does not find on its own; without them it runs
    on the CPU."""
    try:
        import onnxruntime

        onnxruntime.preload_dlls()
    except Exception as e:  # noqa: BLE001 - no GPU libraries: the CPU it is
        print(f"ocr: CUDA libraries not loaded ({type(e).__name__})", file=sys.stderr)


def rapidocr_engine(use_cuda: bool = True, device_id: int = 0, max_side: int = 0) -> OcrFn:
    """An OCR function backed by RapidOCR (onnxruntime). Falls back to CPU if CUDA fails.
    max_side > 0: a frame larger than this is scaled down first (boxes stay fractions)."""
    from rapidocr import RapidOCR

    if use_cuda:
        preload_cuda()
    params = {"Global.log_level": "warning",
              "EngineConfig.onnxruntime.use_cuda": use_cuda,
              "EngineConfig.onnxruntime.cuda_ep_cfg.device_id": device_id}
    try:
        engine = RapidOCR(params=params)
    except Exception as e:  # noqa: BLE001 - any CUDA setup failure means "use the CPU"
        print(f"RapidOCR on CUDA failed ({e}); using CPU", file=sys.stderr)
        params["EngineConfig.onnxruntime.use_cuda"] = False
        engine = RapidOCR(params=params)

    def run(path: Path) -> list[Line]:
        import cv2
        import numpy as np
        from rapidocr.utils.process_img import get_rotate_crop_image

        img = cv2.imread(str(path))
        if max_side and max(img.shape[:2]) > max_side:
            f = max_side / max(img.shape[:2])
            img = cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
        h, w = img.shape[:2]
        r = engine(img)
        if r.txts is None:
            return []
        # The text classifier says which lines read upside down: the cover flipped forward
        # toward the camera, not the upright one being shown.
        crops = [get_rotate_crop_image(img, np.array(b, dtype=np.float32)) for b in r.boxes]
        turned = engine._load_cls_model()(crops).cls_res or [("0", 0.0)] * len(crops)
        lines = []
        for text, conf, box, (label, cls_conf) in zip(r.txts, r.scores, r.boxes, turned):
            xs, ys = [p[0] for p in box], [p[1] for p in box]
            lines.append({"text": text, "conf": round(float(conf), 3),
                          "upside_down": round(float(cls_conf), 3) if "180" in label else 0.0,
                          "height": round(float(max(ys) - min(ys)), 1),
                          "box": [round(float(min(xs)) / w, 4), round(float(min(ys)) / h, 4),
                                  round(float(max(xs)) / w, 4), round(float(max(ys)) / h, 4)]})
        return lines

    return run


def confident_lines(lines: list[Line], min_conf: float = 0.6, min_chars: int = 2
                    ) -> list[Line]:
    return [ln for ln in lines
            if ln["conf"] >= min_conf and len(re.sub(r"\W", "", ln["text"])) >= min_chars]


def build_query(lines: list[Line], min_conf: float = 0.6, max_lines: int = 6,
                min_chars: int = 2) -> str:
    """Join the tallest confident lines: on a cover the big text is the artist and title."""
    keep = confident_lines(lines, min_conf, min_chars)
    keep.sort(key=lambda ln: -ln["height"])
    return " ".join(ln["text"] for ln in keep[:max_lines]).strip()


def _tokens(s: str) -> list[str]:
    return utils.default_process(s).split()


def _covered(tokens: list[str], words: list[str], joined: str, min_ratio: float) -> float:
    """Share of `tokens` (weighted by length) found in `words`: as a close fuzzy match, or,
    for tokens of 3+ letters, inside `joined` (OCR often runs words together, "SOUTHPACIFIC")."""
    total = sum(len(t) for t in tokens)
    if not total:
        return 0.0
    hit = 0
    for t in tokens:
        if (len(t) >= 3 and t in joined) or any(fuzz.ratio(t, w) >= min_ratio for w in words):
            hit += len(t)
    return hit / total


def ocr_score(lines: list[Line], cand_text: str, head_lines: int = 3,
              min_ratio: float = 80) -> float:
    """0-100: how well a candidate "artist title" explains the text on a cover.

    The harmonic mean of two coverages: how much of the candidate appears anywhere in the
    OCR text, and how much of the cover's biggest text (the `head_lines` tallest lines)
    appears in the candidate. The first alone rewards short candidates such as "Oscar";
    the second alone rewards long ones that happen to contain the headline.
    """
    by_height = sorted(lines, key=lambda ln: -ln["height"])
    all_words = _tokens(" ".join(ln["text"] for ln in lines))
    head = _tokens(" ".join(ln["text"] for ln in by_height[:head_lines]))
    cand = _tokens(cand_text)
    if not cand or not head:
        return 0.0
    cand_cov = _covered(cand, all_words, "".join(all_words), min_ratio)
    head_cov = _covered(head, cand, "".join(cand), min_ratio)
    if not cand_cov or not head_cov:
        return 0.0
    return 100 * 2 * cand_cov * head_cov / (cand_cov + head_cov)


def choose(cands: list[catalog.Candidate], min_score: float, min_margin: float,
           same_text: float = 90) -> tuple[catalog.Candidate | None, float | None]:
    """The best candidate if it is a clear winner, and the runner-up's score.

    Discogs often has several masters with the same artist and title; those are not rivals,
    so the runner-up is the best candidate whose "artist title" differs from the winner's.
    """
    if not cands:
        return None, None
    best = cands[0]
    norm = utils.default_process(best.text)
    rival = next((c for c in cands[1:]
                  if fuzz.token_set_ratio(norm, utils.default_process(c.text)) < same_text), None)
    runner = rival.score if rival else None
    if best.score < min_score or (runner is not None and best.score - runner < min_margin):
        return None, runner
    return best, runner


class WordSplitter:
    """Split words OCR ran together ("WORLDOFHITS" -> "WORLD OF HITS") using word
    frequencies from the catalog, by the usual minimum-cost segmentation."""

    def __init__(self, counts: dict[str, int], min_len: int = 7, max_word: int = 20):
        total = sum(counts.values()) or 1
        self.cost = {w: math.log(total / c) for w, c in counts.items()}
        self.min_len, self.max_word = min_len, max_word

    @classmethod
    def from_catalog(cls, con: sqlite3.Connection, min_docs: int = 3, **kw) -> WordSplitter:
        con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS temp.masters_vocab "
                    "USING fts5vocab(main, masters_fts, row)")
        rows = con.execute("SELECT term, doc FROM temp.masters_vocab WHERE doc >= ?",
                           (min_docs,))
        return cls({t: d for t, d in rows if t.isascii() and t.isalpha()}, **kw)

    def split_word(self, word: str) -> str:
        w = word.lower()
        if len(w) < self.min_len or not w.isascii() or not w.isalpha() or w in self.cost:
            return word
        n, inf = len(w), float("inf")
        best: list[tuple[float, int]] = [(0.0, 0)] + [(inf, 0)] * n
        for i in range(1, n + 1):
            for j in range(max(0, i - self.max_word), i):
                piece = w[j:i]
                c = self.cost.get(piece)
                if c is None or (len(piece) == 1 and piece not in "ai"):
                    continue
                if best[j][0] + c < best[i][0]:
                    best[i] = (best[j][0] + c, j)
        if best[n][0] == inf:
            return word
        pieces, i = [], n
        while i > 0:
            j = best[i][1]
            pieces.append(w[j:i])
            i = j
        return " ".join(reversed(pieces)).upper() if word.isupper() else " ".join(reversed(pieces))

    def split(self, text: str) -> str:
        return _WORD.sub(lambda m: self.split_word(m.group(0)), text)


_WORD = re.compile(r"[^\W\d_]+")


def background_lines(lines_by_crop: dict[str, list[Line]], max_crops: int,
                     times: dict[str, float] | None = None, min_span: float = 0.0,
                     similarity: float = 85, min_chars: int = 4) -> set[tuple[str, int]]:
    """(crop, line index) of lines whose text shows up in more than `max_crops` crops of the
    same video: text that stays put while records are flipped is scenery (a sign, a divider,
    "STEREO"), not the cover.

    With `times`, the crops must also span more than `min_span` seconds, so one record
    segmented several times in a row is not mistaken for scenery."""
    keys, owners = [], []
    for crop, lines in lines_by_crop.items():
        for i, ln in enumerate(lines):
            k = re.sub(r"\W", "", ln["text"].lower())
            if len(k) >= min_chars:
                keys.append(k)
                owners.append((crop, i))
    if not keys:
        return set()
    sim = process.cdist(keys, keys, scorer=fuzz.ratio, score_cutoff=similarity, workers=-1)
    out = set()
    for a in range(len(keys)):
        crops = {owners[b][0] for b in sim[a].nonzero()[0]}
        if len(crops) <= max_crops:
            continue
        if times and min_span and max(times[c] for c in crops) - min(
                times[c] for c in crops) <= min_span:
            continue
        out.add(owners[a])
    return out


def in_band(line: Line, band: tuple[float, float, float, float], margin: float = 0.0) -> bool:
    """Whether a line's centre lies in the cover band (top, bottom, left, right fractions)."""
    if "box" not in line:
        return True
    x0, y0, x1, y1 = line["box"]
    top, bottom, left, right = band
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return (top - margin <= cy <= bottom + margin) and (left - margin <= cx <= right + margin)


def clean_lines(lines_by_crop: dict[str, list[Line]], cfg: dict,
                times: dict[str, float] | None = None) -> dict[str, list[Line]]:
    """Drop background text, text the classifier is sure reads upside down (a cover flipped
    toward the camera) and, if configured, text outside the cover band."""
    from crategoblin.video.segment import BAND

    bg = (background_lines(lines_by_crop, cfg["background_max_crops"], times,
                           cfg.get("background_min_span", 0.0))
          if cfg.get("background_max_crops") else set())
    out = {}
    for crop, lines in lines_by_crop.items():
        out[crop] = [ln for i, ln in enumerate(lines)
                     if (crop, i) not in bg
                     and ln.get("upside_down", 0.0) < cfg.get("max_upside_down_conf", 1.01)
                     and (not cfg.get("band_only") or in_band(ln, BAND, cfg["band_margin"]))]
    return out


@dataclass
class Match:
    query: str
    candidates: list[catalog.Candidate]
    best: catalog.Candidate | None
    runner_up: float | None


def query_of(lines: list[Line], cfg: dict, splitter: WordSplitter | None = None
             ) -> tuple[list[Line], str]:
    """The cover's lines (words split apart if configured) and its catalog query."""
    if splitter:
        lines = [{**ln, "text": splitter.split(ln["text"])} for ln in lines]
    return lines, build_query(lines, cfg["min_line_conf"], cfg["query_lines"],
                              cfg["min_line_chars"])


def match_lines(con: sqlite3.Connection, lines: list[Line], cfg: dict,
                splitter: WordSplitter | None = None) -> Match:
    """Search the catalog with a cover's OCR lines and pick a clear winner, if any."""
    read = lines  # as read, before words are split up ("ITCLUDESUES")
    lines, query = query_of(lines, cfg, splitter)
    if len(re.sub(r"\W", "", query)) < cfg["min_query_chars"]:
        return Match(query, [], None, None)
    good = confident_lines(lines, cfg["min_line_conf"], cfg["min_line_chars"])
    cands = catalog.search(con, query, cfg["candidates"], cfg["fts_candidates"],
                           cfg.get("retitle_ratio", 90))
    for c in cands:  # re-rank by how well each explains the whole cover
        c.score = ocr_score(good, c.text, cfg["head_lines"], cfg["token_match_ratio"])
    cands.sort(key=lambda c: (-c.score, c.bm25))
    best, runner = choose(cands, cfg["min_score"], cfg["min_margin"])
    if best is not None and sticker_track(read, best.title or "", cfg.get("sticker_ratio", 85)):
        best = runner = None  # leave it to the vision model, which sees the real title
    if best is not None and cfg.get("name_only_to_vlm", True) and name_only(best):
        best = runner = None  # names alone ("RICHARD ROBERTS / PATTI ROBERTS") fit any of
        # the artist's albums titled with their names; the vision model reads the title
    if best is not None and cfg.get("artist_seen_ratio") and not artist_seen(
            good, best, cfg["artist_seen_ratio"]):
        best = runner = None  # a title many records share, and no word of this one's artist
    return Match(query, cands, best, runner)


_ACT_WORDS = {"the", "and", "his", "her", "their", "orchestra", "singers", "chorus", "band",
              "quartet", "trio", "choir", "group", "ensemble", "unknown", "artist", "with"}


def artist_seen(lines: list[Line], c: catalog.Candidate, min_ratio: float = 75) -> bool:
    """Whether some word of the record's artist is on the cover beside the title's own words:
    "SINGS / THE OLD TIME GOSPEL" is no evidence for The Full Gospel Singers. True when the
    artist has no telling word (Various)."""
    title = set(_tokens(_plain(c.title)))
    names = [w for w in _tokens(_plain(c.artist)) if len(w) >= 3 and w not in _ACT_WORDS]
    rest = [w for w in names if w not in title]
    if not rest or _norm(c.artist or "").startswith("various"):
        return True
    words = [w for w in _tokens(_plain(" ".join(ln["text"] for ln in lines))) if len(w) >= 3]
    joined = "".join(words)
    return any(w in joined or any(fuzz.ratio(w, x) >= min_ratio for x in words) for w in rest)


def _plain(s: str | None) -> str:
    return catalog.normalize(s or "")


def name_only(c: catalog.Candidate) -> bool:
    """The title is made only of the artist's own words: "Richard & Patti" by Richard &
    Patti Roberts, "Tempo" by Tempo. An OCR read of the names matches it perfectly
    whatever the cover's real title is."""
    words = set(_norm(c.title or "").split()) - {"and", "the"}
    return bool(words) and words <= set(_norm(c.artist or "").split())


def sticker_track(lines: list[Line], title: str, min_ratio: float = 85) -> bool:
    """The picked title is only a song named on a sticker or banner ('INCLUDES "YOU DON'T
    BRING ME FLOWERS"'), not the album's title: an album named after its hit carries no
    'includes' ("Save The Last Dance For Me" by The DeFranco Family)."""
    text = " ".join(ln["text"] for ln in lines)
    includes = re.compile(r"\S*[nt]clud\S*", re.IGNORECASE)  # read as ITCLUDESUES too
    if not title or not includes.search(text):
        return False
    text = includes.sub(" ", text)
    quoted = re.findall(r'["“]([^"“”]{4,})["”]', text)
    return any(fuzz.token_set_ratio(_norm(title), _norm(q)) >= min_ratio for q in quoted)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", s.lower().replace("'", ""))


def name_entry(entry: dict, c: catalog.Candidate, method: str) -> None:
    entry.update(artist=c.artist, title=c.title, year=c.year, method=method)
    if c.kind == "master":
        entry["master_id"] = str(c.id)
    else:
        entry["release_id"] = str(c.id)


def _load_cache(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def ocr_crops(run_dir: Path, preds: list[dict], ocr: OcrFn | None = None,
              use_cuda: bool = True, log: Callable[[str], None] = print, workers: int = 1,
              max_side: int = 0, fill_hole: bool = False) -> dict[str, list[Line]]:
    """OCR lines for every crop in a run, from RUN_DIR/ocr_cache.json where already done.
    With workers > 1 (and no `ocr` given), covers are read side by side, one engine per
    thread; each cover's lines are the same as when read alone."""
    def frame(crop: str) -> Path:
        if fill_hole:  # 45s: not what shows through the centre hole (labelcrop.filled)
            from crategoblin.identify import labelcrop

            return labelcrop.filled(run_dir / crop)
        return run_dir / crop

    cache_path = run_dir / CACHE_NAME
    cache = _load_cache(cache_path)
    todo = [p["crop"] for p in preds if p.get("crop") and p["crop"] not in cache]
    t = time.time()
    if ocr is None and workers > 1 and len(todo) > 1:
        import threading
        from concurrent.futures import ThreadPoolExecutor

        local = threading.local()

        def read(crop: str) -> list[Line]:
            if not hasattr(local, "engine"):
                local.engine = rapidocr_engine(use_cuda, max_side=max_side)
            return local.engine(frame(crop))

        with ThreadPoolExecutor(workers) as ex:
            results = ex.map(read, todo)
    else:
        def lazy():
            nonlocal ocr
            for crop in todo:
                if ocr is None:
                    ocr = rapidocr_engine(use_cuda, max_side=max_side)
                yield ocr(frame(crop))
        results = lazy()
    for n, (crop, got) in enumerate(zip(todo, results), 1):
        cache[crop] = got
        if n % 25 == 0:
            cache_path.write_text(json.dumps(cache))
            log(f"ocr: {n}/{len(todo)}")
    if todo:
        cache_path.write_text(json.dumps(cache))
        dt = time.time() - t
        log(f"ocr: {len(todo)} crops in {dt:.1f}s ({dt / len(todo):.2f}s per crop)")
    return {p["crop"]: cache[p["crop"]] for p in preds if p.get("crop")}


def identify_run(run_dir: Path, con: sqlite3.Connection, cfg: dict,
                 ocr: OcrFn | None = None, log: Callable[[str], None] | None = None
                 ) -> list[dict]:
    """Name each crop in run_dir/predictions.json with OCR. Returns the new entries.

    `ocr` is only called for crops that are not in the cache, and is created lazily.
    """
    log = log or (lambda s: print(s, file=sys.stderr, flush=True))
    preds = json.loads((run_dir / "predictions.json").read_text())
    raw = ocr_crops(run_dir, preds, ocr, cfg.get("use_cuda", True), log,
                    cfg.get("ocr_workers", 1), int(cfg.get("ocr_max_side", 0)),
                    cfg.get("fill_hole", False))
    lines_by_crop = clean_lines(raw, cfg, {p["crop"]: p["t"] for p in preds if p.get("crop")})
    splitter = WordSplitter.from_catalog(con) if cfg.get("split_words") else None
    if hasattr(con, "prefetch"):  # run this step's catalog searches side by side first
        con.prefetch((query_of(lines_by_crop[p["crop"]], cfg, splitter)[1]
                      for p in preds if p.get("crop")),
                     cfg["candidates"], cfg["fts_candidates"], cfg.get("retitle_ratio", 90),
                     cfg.get("search_workers", 8))
    out = []
    for p in preds:
        entry = {k: v for k, v in p.items() if k not in ("artist", "title", "master_id")}
        crop = p.get("crop")
        if crop:
            lines = lines_by_crop[crop]
            entry["ocr_text"] = " | ".join(ln["text"] for ln in raw[crop])
            m = match_lines(con, lines, cfg, splitter)
            entry["query"] = m.query
            if m.candidates:
                entry["candidates"] = [
                    {"kind": c.kind, "id": c.id, "artist": c.artist, "title": c.title,
                     "year": c.year, "score": round(c.score, 1)} for c in m.candidates[:5]]
                entry["score"] = round(m.candidates[0].score, 1)
                entry["runner_up_score"] = None if m.runner_up is None else round(m.runner_up, 1)
            if m.best:
                name_entry(entry, m.best, "ocr")
        out.append(entry)
    return out
