"""Money-list spike (docs/money-list-spike.md): can a video crop be matched to its catalog
cover with no learned model? Index: every 600 px cover in data/art. Queries: crops of
records whose cover is in the index, and some whose cover is not (false matches).
ORB keypoints, ratio test, RANSAC homography; the score is the number of inliers.

    python eval/spike/money_list_orb.py [N_QUERIES] [OUT_JSON]
"""
import glob
import json
import random
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
orb = cv2.ORB_create(nfeatures=1000)
bf = cv2.BFMatcher(cv2.NORM_HAMMING)


def feats(img):
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h, w = g.shape
    s = 480 / max(h, w)
    return orb.detectAndCompute(cv2.resize(g, (int(w * s), int(h * s))), None)


def inliers(q, c) -> int:
    (kq, dq), (kc, dc) = q, c
    m = [a for a, b in (x for x in bf.knnMatch(dq, dc, k=2) if len(x) == 2)
         if a.distance < 0.75 * b.distance]
    if len(m) < 8:
        return 0
    src = np.float32([kq[a.queryIdx].pt for a in m])
    dst = np.float32([kc[a.trainIdx].pt for a in m])
    _, mask = cv2.findHomography(src, dst, cv2.RANSAC, 6.0)
    return int(mask.sum()) if mask is not None else 0


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 150
    t = time.time()
    index = {}
    for f in glob.glob(str(ROOT / "data/art/*.jpg")):
        if not f.endswith("-t.jpg"):
            kp, d = feats(cv2.imread(f))
            if d is not None:
                index[Path(f).stem] = (kp, d)
    print(f"index {len(index)} covers in {time.time() - t:.1f}s", flush=True)
    queries = []
    for art in glob.glob(str(ROOT / "data/web/jobs/*/run/art.json")):
        run = Path(art).parent
        amap = json.loads(Path(art).read_text())
        for r in json.loads((run / "ranked.json").read_text()):
            if r.get("crop"):
                queries.append((run / r["crop"], amap.get(f"{r['kind']}-{r['id']}")))
    random.seed(1)
    random.shuffle(queries)
    chosen = [q for q in queries if q[1] in index][:n] + [q for q in queries if not q[1]][:50]
    res = []
    t = time.time()
    for crop, rid in chosen:
        img = cv2.imread(str(crop))
        if img is None:
            continue
        q = feats(img)
        if q[1] is None:
            res.append((rid, None, 0, 0))
            continue
        sc = sorted(((inliers(q, c), k) for k, c in index.items()), reverse=True)
        res.append((rid, sc[0][1], sc[0][0], sc[1][0]))
    print(f"{len(res)} queries, {(time.time() - t) / max(1, len(res)):.2f}s each")
    n_in = sum(1 for r in res if r[0])
    for thr in (10, 15, 20, 30):
        hit = sum(1 for rid, top, s, _ in res if rid and top == rid and s >= thr)
        wrong = sum(1 for rid, top, s, _ in res if rid and top != rid and s >= thr)
        false = sum(1 for rid, _, s, _ in res if not rid and s >= thr)
        print(f"{thr}+ inliers: right {hit}/{n_in}, wrong {wrong}, "
              f"false {false}/{len(res) - n_in}")
    if len(sys.argv) > 2:
        Path(sys.argv[2]).write_text(json.dumps(res))


if __name__ == "__main__":
    main()
