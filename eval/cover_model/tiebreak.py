"""The cover model as a third vote on unsure ("check") rows of the keyed crates.

For each unsure row, the crop's straightened cover is compared with the covers on hand
(CAA scans by master, data/art by release) of the row's pick and of the catalog
candidates the OCR stage listed. The vote names the row when its best cover is at or
above the frozen test's 2%-false threshold. Covers: the app's data/art (sure rows), Discogs main-release covers fetched for
the unsure rows' picks and OCR candidates (data/cover-model/tiebreak-art), and CAA scans.
Scored against eval/truth: rows newly named
right and wrong, and how often the vote agrees with a sure row (a check on sure rows).
"""
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
from pathlib import Path

import cv2
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from eval.cover_model import pairs
from eval.cover_model.train import Model, embed


def _fit(a: str, b: str) -> float:
    """Token-set similarity, 0-100 (rapidfuzz is not in the cover-model venv)."""
    import difflib
    import re

    ta, tb = (set(re.findall(r"[a-z0-9]+", x.lower())) for x in (a, b))
    if not ta or not tb:
        return 0.0
    common = " ".join(sorted(ta & tb))
    sa, sb = " ".join(sorted(ta - tb)), " ".join(sorted(tb - ta))
    a1, b1 = (common + " " + sa).strip(), (common + " " + sb).strip()
    return 100 * max(difflib.SequenceMatcher(None, x, y).ratio()
                     for x, y in ((common, a1), (common, b1), (a1, b1)) if x and y)


def covers(root: Path) -> dict[str, Path]:
    """master id -> a cover file (CAA scan first, else a data/art release)."""
    out: dict[str, Path] = {}
    for f in (root / "data/cover-model/tiebreak-art").glob("*.jpg"):
        if not f.stem.endswith("-t"):
            out[f.stem] = f   # Discogs main release, fetched for this test (index only)
    caa = root / "data/cover-model/caa"
    for line in (root / "data/cover-model/keys.txt").read_text().split("\n"):
        parts = line.split()
        if len(parts) == 2 and parts[1].startswith("m"):
            for stem in (parts[0], parts[1]):
                f = caa / f"{stem}.jpg"
                if f.exists():
                    out.setdefault(parts[1][1:], f)
    for f in caa.glob("m*.jpg"):
        out.setdefault(f.stem[1:], f)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--run", default="", help="trained run name; empty = untrained base")
    ap.add_argument("--thr", type=float, required=True)
    a = ap.parse_args()
    root = Path(a.root)
    model = Model(root / "data/models/dinov2-base-pt", 4, 256).cuda()
    if a.run:
        ck = torch.load(root / "data/cover-model/runs" / a.run / "last.pt", map_location="cuda")
        model.head.load_state_dict(ck["head"])
        model.load_state_dict(ck["blocks"], strict=False)
    cov = covers(root)
    db = sqlite3.connect(f"file:{root}/data/web/jobs.db?mode=ro", uri=True)
    rows = []
    for f in sorted((root / "eval/truth").glob("*.csv")):
        with open(f) as fh:
            key = list(csv.DictReader(fh))
        for (job,) in db.execute("select id from jobs where name like ? and status='done' "
                                 "and deleted_at is null", (f.stem + "%",)):
            run = root / "data/web/jobs" / job / "run"
            preds = {e.get("crop"): e for e in json.loads((run / "predictions.json").read_text())}
            aj = run / "art.json"
            for rk, rid in (json.loads(aj.read_text()) if aj.exists() else {}).items():
                f = root / "data/art" / f"{rid}.jpg"
                if rk.startswith("master-") and f.exists():
                    cov.setdefault(rk[7:], f)
            for r in json.loads((run / "ranked.json").read_text()):
                if r.get("kind") != "master" or not r.get("crop"):
                    continue
                k = next((x for x in key if float(x["t_start"]) - 0.6 <= float(r["t"])
                          <= float(x["t_end"]) + 0.6), None)
                if not k or (k.get("exclude") or "").strip():
                    continue
                cands = {str(r["id"]): (r["artist"], r["title"])}
                for c in (preds.get(r["crop"]) or {}).get("candidates") or []:
                    if c.get("kind") == "master":
                        cands.setdefault(str(c["id"]), (c.get("artist", ""), c.get("title", "")))
                have = {m: v for m, v in cands.items() if m in cov}
                if not have:
                    continue
                rows.append({"job": job, "t": r["t"], "check": bool(r.get("check")),
                             "pick": str(r["id"]), "crop": run / r["crop"], "cands": have,
                             "key": (k["artist"], k["title"], k.get("alt_title", ""))})
    files = sorted({p for r in rows for p in [cov[m] for m in r["cands"]]})
    idx = {p: i for i, p in enumerate(files)}
    iv = embed(model, [cv2.imread(str(p)) for p in files])
    qv = embed(model, [cv2.imread(str(pairs.straight(r["crop"]))) for r in rows])

    def right(name, key):
        t = _fit(key[1].lower(), name[1].lower()) >= 80 or (
            key[2] and _fit(key[2].lower(), name[1].lower()) >= 80)
        return bool(t) and bool(not key[0] or key[0].lower() in {"various", ""}
                      or _fit(key[0].lower(), name[0].lower()) >= 70)

    out = {"unsure_rows_with_a_cover": 0, "named_right": 0, "named_wrong": 0,
           "unsure_right_before": 0, "sure_rows_with_a_cover": 0, "sure_agree": 0,
           "sure_overruled": 0, "sure_overruled_right": 0, "thr": a.thr}
    for i, r in enumerate(rows):
        ms = list(r["cands"])
        sims = [float(qv[i] @ iv[idx[cov[m]]]) for m in ms]
        b = max(range(len(ms)), key=lambda j: sims[j])
        if r["check"]:
            out["unsure_rows_with_a_cover"] += 1
            out["unsure_right_before"] += right(r["cands"].get(r["pick"], ("", "")), r["key"])
            if sims[b] >= a.thr:
                ok = right(r["cands"][ms[b]], r["key"])
                out["named_right" if ok else "named_wrong"] += 1
        else:
            out["sure_rows_with_a_cover"] += 1
            if sims[b] >= a.thr:
                if ms[b] == r["pick"]:
                    out["sure_agree"] += 1
                else:
                    out["sure_overruled"] += 1
                    out["sure_overruled_right"] += right(r["cands"][ms[b]], r["key"])
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
