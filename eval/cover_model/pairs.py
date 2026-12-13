"""Training pairs from pmg's own crates, and the frozen test set (docs/cover-model-plan.md).

The test is the money-list spike's (Parts 2 and 3): 150 crops whose cover is in the index
and 50 whose cover is not, drawn with seed 1. It is frozen to a file the first time, so
it stays the same as data/art grows, and every crop from a test query's *video* (job) is
kept out of training: the split is by video, not by crop.

A pair is (crop, catalog cover key): a record the app named surely. Rows pmg marked
right count double; rows marked wrong are not positives.
"""
from __future__ import annotations

import json
import random
from pathlib import Path


def straight(crop: Path) -> Path:
    """The app's straightened cover for a crop when it made one, else the crop."""
    idx = crop.parent / "covers" / "index.json"
    kinds = json.loads(idx.read_text()) if idx.exists() else {}
    f = crop.parent / "covers" / crop.name
    return f if kinds.get(crop.name) == "straight" and f.exists() else crop


def candidates(jobs: Path) -> list[tuple[Path, str | None, dict]]:
    """(crop, cover key or None, ranked row) for every record with a crop."""
    out = []
    for a in sorted(jobs.glob("*/run/art.json")):
        run = a.parent
        amap = json.loads(a.read_text())
        for r in json.loads((run / "ranked.json").read_text()):
            if r.get("crop") and (run / r["crop"]).exists():
                out.append((run / r["crop"], amap.get(f"{r['kind']}-{r['id']}"), r))
    return out


def freeze_test(jobs: Path, art: Path, out: Path, n: int = 150, n_out: int = 50,
                seed: int = 1) -> dict:
    """Pick the test once (the spike's rule) and write it; later calls read it back."""
    if out.exists():
        return json.loads(out.read_text())
    inside = {p.stem for p in art.glob("*.jpg") if not p.stem.endswith("-t")}
    q = [(str(c), k) for c, k, _ in candidates(jobs)]
    random.seed(seed)
    random.shuffle(q)
    chosen = [x for x in q if x[1] in inside][:n] + [x for x in q if not x[1]][:n_out]
    test = {"queries": [{"crop": c, "key": k} for c, k in chosen],
            "jobs": sorted({Path(c).parts[-3] for c, _ in chosen}),
            "index": sorted(inside)}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(test, indent=1))
    return test


def train_pairs(jobs: Path, test: dict, verdicts: dict[tuple[str, str], int]) -> list[dict]:
    """Positive pairs from crates outside the test's videos. `verdicts` maps
    (job, rkey) -> 1 / -1 from the ratings table."""
    held = set(test["jobs"])
    pairs = []
    for crop, key, r in candidates(jobs):
        job = crop.parts[-3]
        if job in held or not key or r.get("check"):
            continue
        v = verdicts.get((job, f"{float(r['t']):.1f}"), 0)
        if v == -1:
            continue
        pairs.append({"crop": str(straight(crop)), "key": key, "weight": 2 if v == 1 else 1})
    return pairs
