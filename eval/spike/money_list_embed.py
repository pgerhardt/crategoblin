"""Money-list spike, part 2 (docs/money-list-spike.md): match a video crop to its catalog
cover with a learned image embedding (DINOv2-base, ONNX, Apache-2.0, in data/models).
Index: the covers in data/art (records from pmg's crates, so the right answer is known)
plus distractor covers in data/money-spike/distractors. Queries: crops of records whose
cover is in the index, and crops of records whose cover is not (false matches).

    python eval/spike/money_list_embed.py [N_QUERIES] [OUT_JSON]
"""
import glob
import json
import os
import random
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort

# CG_ROOT: the checkout whose data/ to use (a worktree has none)
ROOT = Path(os.environ.get("CG_ROOT") or Path(__file__).resolve().parents[2])
# CG_EMBED_MODEL: dinov2-base (Part 2) or dinov2-large (Part 3), under data/models/
MODEL = ROOT / "data/models" / os.environ.get("CG_EMBED_MODEL", "dinov2-base") / "onnx/model.onnx"
MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)


def session() -> ort.InferenceSession:
    try:
        ort.preload_dlls()
    except Exception as e:  # noqa: BLE001
        print(f"CUDA libraries not loaded ({type(e).__name__})", file=sys.stderr)
    return ort.InferenceSession(str(MODEL), providers=[
        ("CUDAExecutionProvider", {"device_id": 0}), "CPUExecutionProvider"])


def prep(img: np.ndarray, center: bool = True) -> np.ndarray:
    """BGR -> 1x3x224x224: shortest side 256 then a centre 224 crop (the model's own
    preprocessing), or the whole picture squashed to 224 (center=False)."""
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    h, w = rgb.shape[:2]
    if center:
        s = 256 / min(h, w)
        rgb = cv2.resize(rgb, (max(224, round(w * s)), max(224, round(h * s))),
                         interpolation=cv2.INTER_CUBIC)
        h, w = rgb.shape[:2]
        y, x = (h - 224) // 2, (w - 224) // 2
        rgb = rgb[y:y + 224, x:x + 224]
    else:
        rgb = cv2.resize(rgb, (224, 224), interpolation=cv2.INTER_AREA)
    x = (rgb.astype(np.float32) / 255 - MEAN) / STD
    return x.transpose(2, 0, 1)[None]


def embed(sess, imgs: list[np.ndarray], center: bool = True) -> np.ndarray:
    out = []
    name = sess.get_inputs()[0].name
    outs = [o.name for o in sess.get_outputs()]
    for i in range(0, len(imgs), 32):
        batch = np.concatenate([prep(m, center) for m in imgs[i:i + 32]])
        res = dict(zip(outs, sess.run(None, {name: batch})))
        v = res.get("pooler_output")
        if v is None:
            v = res["last_hidden_state"][:, 0]
        out.append(v)
    v = np.concatenate(out).astype(np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 150
    sess = session()
    print("providers", sess.get_providers()[:1], flush=True)
    files = [f for f in glob.glob(str(ROOT / "data/art/*.jpg")) if not f.endswith("-t.jpg")]
    distract = [f for f in glob.glob(str(ROOT / "data/money-spike/distractors/*.jpg"))
                if not f.endswith("-t.jpg")]
    keys = [Path(f).stem for f in files + distract]
    t = time.time()
    index = embed(sess, [cv2.imread(f) for f in files + distract])
    dt = time.time() - t
    print(f"index {len(files)} covers + {len(distract)} distractors in {dt:.1f}s "
          f"({1000 * dt / len(keys):.1f} ms each)", flush=True)
    queries = []
    for a in glob.glob(str(ROOT / "data/web/jobs/*/run/art.json")):
        run = Path(a).parent
        amap = json.loads(Path(a).read_text())
        for r in json.loads((run / "ranked.json").read_text()):
            if r.get("crop") and (run / r["crop"]).exists():
                queries.append((run / r["crop"], amap.get(f"{r['kind']}-{r['id']}")))
    random.seed(1)
    random.shuffle(queries)
    inside = {Path(f).stem for f in files}
    chosen = [q for q in queries if q[1] in inside][:n] + [q for q in queries if not q[1]][:50]
    if os.environ.get("CG_COVER_TEST"):  # the frozen test (eval/cover_model/pairs.py)
        frozen = json.loads(Path(os.environ["CG_COVER_TEST"]).read_text())
        chosen = [(Path(q["crop"]), q["key"]) for q in frozen["queries"]]
        keep = set(frozen["index"])
        files = [f for f in files if Path(f).stem in keep]
        keys = [Path(f).stem for f in files + distract]
        index = embed(sess, [cv2.imread(f) for f in files + distract])
        print(f"frozen test: {len(chosen)} queries, index {len(files)} + {len(distract)}",
              flush=True)
    imgs = [cv2.imread(str(c)) for c, _ in chosen]

    def straight(c: Path) -> np.ndarray:
        """The app's straightened cover (run/covers/), when it made one, else the crop."""
        idx = c.parent / "covers" / "index.json"
        kinds = json.loads(idx.read_text()) if idx.exists() else {}
        f = c.parent / "covers" / c.name
        return cv2.imread(str(f)) if kinds.get(c.name) == "straight" and f.exists() \
            else cv2.imread(str(c))
    simgs = [straight(c) for c, _ in chosen]
    print(f"{sum(1 for c, _ in chosen if (c.parent / 'covers' / c.name).exists())} queries "
          "have a straightened cover", flush=True)
    res = {}
    for mode, center, qimgs in (("crop centre", True, imgs), ("crop whole", False, imgs),
                               ("straight whole", False, simgs),
                               ("straight centre", True, simgs)):
        t = time.time()
        q = embed(sess, qimgs, center)
        dtq = (time.time() - t) / len(qimgs)
        sims = q @ index.T
        order = np.argsort(-sims, axis=1)
        rows = []
        for i, (crop, rid) in enumerate(chosen):
            top = [keys[j] for j in order[i, :5]]
            rows.append({"rid": rid, "top": top, "s1": float(sims[i, order[i, 0]]),
                         "s2": float(sims[i, order[i, 1]])})
        n_in = sum(1 for r in rows if r["rid"])
        top1 = sum(1 for r in rows if r["rid"] and r["top"][0] == r["rid"])
        top5 = sum(1 for r in rows if r["rid"] and r["rid"] in r["top"])
        print(f"[{mode}] {1000 * dtq:.1f} ms per query; top-1 {top1}/{n_in}, top-5 {top5}/{n_in}")
        for thr in (0.5, 0.6, 0.7, 0.8):
            hit = sum(1 for r in rows if r["rid"] and r["top"][0] == r["rid"] and r["s1"] >= thr)
            wrong = sum(1 for r in rows if r["rid"] and r["top"][0] != r["rid"] and r["s1"] >= thr)
            false = sum(1 for r in rows if not r["rid"] and r["s1"] >= thr)
            print(f"  sim >= {thr}: right {hit}/{n_in}, wrong {wrong}, false {false}/{len(rows) - n_in}")
        res[mode] = rows
    if len(sys.argv) > 2:
        Path(sys.argv[2]).write_text(json.dumps(res))


if __name__ == "__main__":
    main()


def norm(r: dict) -> str:
    return " ".join(f"{r.get('artist') or ''} {r.get('title') or ''}".lower().split())


def hybrid(k: int = 20, thr: int = 15) -> None:
    """Embedding shortlist (top k, straightened cover, centre) re-ranked by ORB inliers."""
    sys.path.insert(0, str(Path(__file__).parent))
    import money_list_orb as orbm

    sess = session()
    files = [f for f in glob.glob(str(ROOT / "data/art/*.jpg")) if not f.endswith("-t.jpg")]
    files += [f for f in glob.glob(str(ROOT / "data/money-spike/distractors/*.jpg"))
              if not f.endswith("-t.jpg")]
    keys = [Path(f).stem for f in files]
    index = embed(sess, [cv2.imread(f) for f in files])
    queries, names = [], {}
    for a in glob.glob(str(ROOT / "data/web/jobs/*/run/art.json")):
        run = Path(a).parent
        amap = json.loads(Path(a).read_text())
        for r in json.loads((run / "ranked.json").read_text()):
            key = amap.get(f"{r['kind']}-{r['id']}")
            if key:
                names[key] = norm(r)
            if r.get("crop") and (run / r["crop"]).exists():
                queries.append((run / r["crop"], key, r))
    random.seed(1)
    random.shuffle(queries)
    inside = {Path(f).stem for f in files if "/art/" in f}
    chosen = [q for q in queries if q[1] in inside][:150] + [q for q in queries if not q[1]][:50]
    feats_cache: dict[str, tuple] = {}
    rows, t = [], time.time()
    same = []  # a "false" match that is the same record under another cover key
    for crop, rid, r in chosen:
        f = crop.parent / "covers" / crop.name
        kinds = json.loads((crop.parent / "covers" / "index.json").read_text()) \
            if (crop.parent / "covers" / "index.json").exists() else {}
        img = cv2.imread(str(f if kinds.get(crop.name) == "straight" and f.exists() else crop))
        sims = (embed(sess, [img]) @ index.T)[0]
        short = np.argsort(-sims)[:k]
        q = orbm.feats(cv2.imread(str(crop)))
        scores = []
        for j in short:
            if keys[j] not in feats_cache:
                feats_cache[keys[j]] = orbm.feats(cv2.imread(files[j]))
            c = feats_cache[keys[j]]
            s = orbm.inliers(q, c) if q[1] is not None and c[1] is not None else 0
            scores.append((s, keys[j]))
        scores.sort(reverse=True)
        rows.append((rid, scores[0][1], scores[0][0], scores[1][0] if len(scores) > 1 else 0))
        top = scores[0][1]
        same.append(not rid and (names.get(top) == norm(r)
                                 or (r.get("kind") == "master" and top == f"m{r.get('id')}")))
    dt = (time.time() - t) / len(rows)
    n_in = sum(1 for r in rows if r[0])
    print(f"hybrid top {k}: {1000 * dt:.0f} ms per query; any score: right "
          f"{sum(1 for r in rows if r[0] and r[1] == r[0])}/{n_in}")
    for th in (10, 15, 20, 30):
        hit = sum(1 for rid, top, s, _ in rows if rid and top == rid and s >= th)
        wrong = sum(1 for rid, top, s, _ in rows if rid and top != rid and s >= th)
        false = sum(1 for rid, _, s, _ in rows if not rid and s >= th)
        dup = sum(1 for (rid, _, s, _), sm in zip(rows, same, strict=True) if sm and s >= th)
        print(f"  {th}+ inliers: right {hit}/{n_in}, wrong {wrong}, false {false}/{len(rows) - n_in}"
              f" (of which {dup} the same record under another cover key)")
