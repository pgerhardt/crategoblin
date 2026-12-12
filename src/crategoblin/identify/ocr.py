"""Name records from the text on their covers: local OCR, then a catalog search.

`cg identify RUN_DIR` reads RUN_DIR/predictions.json from `cg segment`, OCRs each crop
(cached in RUN_DIR/ocr_cache.json), searches the local Discogs catalog with the biggest text
on the cover, and names the crop only when one record is a clear winner.
"""

from __future__ import annotations

import json
import re
import sqlite3
import sys
import time
from collections.abc import Callable
from pathlib import Path

from rapidfuzz import fuzz, utils

from crategoblin.identify import catalog

# One OCR'd line: {"text": str, "conf": float, "height": float (box height in pixels)}
Line = dict
OcrFn = Callable[[Path], list[Line]]

CACHE_NAME = "ocr_cache.json"


def rapidocr_engine(use_cuda: bool = True, device_id: int = 0) -> OcrFn:
    """An OCR function backed by RapidOCR (onnxruntime). Falls back to CPU if CUDA fails."""
    from rapidocr import RapidOCR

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
        r = engine(str(path))
        if r.txts is None:
            return []
        lines = []
        for text, conf, box in zip(r.txts, r.scores, r.boxes):
            ys = [p[1] for p in box]
            lines.append({"text": text, "conf": round(float(conf), 3),
                          "height": round(float(max(ys) - min(ys)), 1)})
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


def _load_cache(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def identify_run(run_dir: Path, con: sqlite3.Connection, cfg: dict,
                 ocr: OcrFn | None = None, log: Callable[[str], None] | None = None
                 ) -> list[dict]:
    """Name each crop in run_dir/predictions.json. Returns the new prediction entries.

    `ocr` is only called for crops that are not in the cache, and is created lazily.
    """
    log = log or (lambda s: print(s, file=sys.stderr, flush=True))
    preds = json.loads((run_dir / "predictions.json").read_text())
    cache_path = run_dir / CACHE_NAME
    cache = _load_cache(cache_path)
    out, ocr_seconds, ocr_count = [], 0.0, 0
    for i, p in enumerate(preds):
        entry = {k: v for k, v in p.items() if k not in ("artist", "title", "master_id")}
        crop = p.get("crop")
        if not crop:
            out.append(entry)
            continue
        if crop not in cache:
            if ocr is None:
                ocr = rapidocr_engine(cfg.get("use_cuda", True))
            t = time.time()
            cache[crop] = ocr(run_dir / crop)
            ocr_seconds += time.time() - t
            ocr_count += 1
            if ocr_count % 25 == 0:
                cache_path.write_text(json.dumps(cache))
                log(f"ocr: {i + 1}/{len(preds)}")
        lines = cache[crop]
        query = build_query(lines, cfg["min_line_conf"], cfg["query_lines"],
                            cfg["min_line_chars"])
        entry["ocr_text"] = " | ".join(ln["text"] for ln in lines)
        entry["query"] = query
        if len(re.sub(r"\W", "", query)) >= cfg["min_query_chars"]:
            good = confident_lines(lines, cfg["min_line_conf"], cfg["min_line_chars"])
            cands = catalog.search(con, query, cfg["candidates"], cfg["fts_candidates"])
            for c in cands:  # re-rank by how well each explains the whole cover
                c.score = ocr_score(good, c.text, cfg["head_lines"], cfg["token_match_ratio"])
            cands.sort(key=lambda c: (-c.score, c.bm25))
            best, runner = choose(cands, cfg["min_score"], cfg["min_margin"])
            entry["candidates"] = [
                {"kind": c.kind, "id": c.id, "text": c.text, "score": round(c.score, 1)}
                for c in cands[:3]]
            if cands:
                entry["score"] = round(cands[0].score, 1)
                entry["runner_up_score"] = None if runner is None else round(runner, 1)
            if best:
                entry.update(artist=best.artist, title=best.title, year=best.year,
                             method="ocr")
                if best.kind == "master":
                    entry["master_id"] = str(best.id)
                else:
                    entry["release_id"] = str(best.id)
        out.append(entry)
    cache_path.write_text(json.dumps(cache))
    if ocr_count:
        log(f"ocr: {ocr_count} crops in {ocr_seconds:.1f}s "
            f"({ocr_seconds / ocr_count:.2f}s per crop)")
    return out
