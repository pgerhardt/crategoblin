"""Fine-tune DINOv2-base on clean cover scans and their store-like views, then score it
on the frozen money-list test (docs/cover-model-plan.md). Runs in the training venv on
GPU 0 only, and waits whenever a crate is queued or running in the web app.

    CUDA_VISIBLE_DEVICES=0 data/cover-model/venv/bin/python -I eval/cover_model/train.py \
        --root CHECKOUT --scans data/cover-model/caa --epochs 5 --name early-3k

Scans: every *.jpg in --scans (never Discogs images). Real pairs from pmg's crates are
added by pairs.train_pairs (test videos held out). Checkpoints go to
data/cover-model/runs/NAME/; the score to data/cover-model/runs/NAME/score.json.
"""
from __future__ import annotations

import os

os.environ.setdefault("HF_HUB_OFFLINE", "1")  # weights are local; never ask the Hub
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import torch
import torch.nn.functional as F

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from eval.cover_model import pairs
from eval.cover_model.distort import distort

MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)


def busy(root: Path) -> bool:
    """A crate is uploading, queued, running or re-running: the GPU is the app's."""
    db = sqlite3.connect(f"file:{root}/data/web/jobs.db?mode=ro", uri=True)
    try:
        return bool(db.execute(
            "select 1 from jobs where deleted_at is null and (status in "
            "('queued','running','uploading','live') or rerun != '') limit 1").fetchone())
    finally:
        db.close()


def wait_idle(root: Path) -> None:
    while busy(root):
        time.sleep(30)


def tensor(img: np.ndarray, center: bool = True) -> torch.Tensor:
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
    return torch.from_numpy(((rgb.astype(np.float32) / 255 - MEAN) / STD).transpose(2, 0, 1))


class Model(torch.nn.Module):
    def __init__(self, path: Path, train_blocks: int, dim: int):
        super().__init__()
        from transformers import AutoModel

        self.body = AutoModel.from_pretrained(str(path))
        for p in self.body.parameters():
            p.requires_grad = False
        for blk in self.body.encoder.layer[-train_blocks:]:
            for p in blk.parameters():
                p.requires_grad = True
        for p in self.body.layernorm.parameters():
            p.requires_grad = True
        self.head = torch.nn.Linear(self.body.config.hidden_size, dim)

    def forward(self, x):
        return F.normalize(self.head(self.body(pixel_values=x).pooler_output), dim=-1)


def embed(model, imgs, center=True, bs=64, dev="cuda"):
    out = []
    model.eval()
    with torch.no_grad(), torch.autocast("cuda", dtype=torch.float16):
        for i in range(0, len(imgs), bs):
            x = torch.stack([tensor(m, center) for m in imgs[i:i + bs]]).to(dev)
            out.append(model(x).float().cpu())
    return torch.cat(out)


def score(model, root: Path, test: dict) -> dict:
    """The frozen test: straightened cover, centre crop, against the index covers plus
    the distractors (Discogs images used only as the index, as today)."""
    art = [root / "data/art" / f"{k}.jpg" for k in test["index"]]
    dis = sorted(p for p in (root / "data/money-spike/distractors").glob("*.jpg")
                 if not p.stem.endswith("-t"))
    files = [p for p in art if p.exists()] + dis
    keys = [p.stem for p in files]
    index = embed(model, [cv2.imread(str(p)) for p in files])
    q = test["queries"]
    qv = embed(model, [cv2.imread(str(pairs.straight(Path(x["crop"])))) for x in q])
    sims = qv @ index.T
    top = sims.topk(5, dim=1)
    rows = [{"key": x["key"], "top": [keys[j] for j in top.indices[i].tolist()],
             "s1": float(top.values[i, 0])} for i, x in enumerate(q)]
    inside = [r for r in rows if r["key"]]
    out = {"top1": sum(r["top"][0] == r["key"] for r in inside),
           "top5": sum(r["key"] in r["top"] for r in inside), "n": len(inside)}
    false = sorted((r["s1"] for r in rows if not r["key"]), reverse=True)
    thr = false[1] + 1e-6 if len(false) > 1 else 0.0   # at most 1 of 50 false (2%)
    out["at_2pct"] = {"thr": thr,
                      "right": sum(r["top"][0] == r["key"] and r["s1"] >= thr for r in inside),
                      "wrong": sum(r["top"][0] != r["key"] and r["s1"] >= thr for r in inside)}
    return out


class Pairs(torch.utils.data.Dataset):
    """(clean, distorted view) of one scan; each worker distorts with its own seed."""

    def __init__(self, scans, order, seed):
        self.scans, self.order, self.seed = scans, order, seed

    def __len__(self):
        return len(self.order)

    def __getitem__(self, k):
        m = cv2.imread(str(self.scans[self.order[k]]))
        if m is None:
            m = np.zeros((256, 256, 3), np.uint8)
        r = np.random.default_rng((self.seed, int(k)))
        return tensor(m, False), tensor(distort(m, r), True)


def batches(scans, order, a, rng, ep):
    """Batches of (clean, view): prepared in the loop (workers 0, as before) or by a
    DataLoader with a.workers processes (cv2 limited to one thread each)."""
    if not a.workers:
        for i in range(0, len(order) - a.batch + 1, a.batch):
            imgs = [cv2.imread(str(scans[j])) for j in order[i:i + a.batch]]
            imgs = [m for m in imgs if m is not None]
            yield (torch.stack([tensor(m, False) for m in imgs]),
                   torch.stack([tensor(distort(m, rng), True) for m in imgs]))
        return
    dl = torch.utils.data.DataLoader(
        Pairs(scans, order, ep), batch_size=a.batch, drop_last=True, num_workers=a.workers,
        pin_memory=True, persistent_workers=False, prefetch_factor=2,
        worker_init_fn=lambda _: (cv2.setNumThreads(1), torch.set_num_threads(1)))
    yield from dl


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--scans", default="data/cover-model/caa")
    ap.add_argument("--name", required=True)
    ap.add_argument("--epochs", type=int, default=5)
    ap.add_argument("--batch", type=int, default=96)
    ap.add_argument("--lr", type=float, default=2e-5)
    ap.add_argument("--blocks", type=int, default=4)
    ap.add_argument("--dim", type=int, default=256)
    ap.add_argument("--temp", type=float, default=0.05)
    ap.add_argument("--score-only", action="store_true", help="score the untrained head")
    ap.add_argument("--workers", type=int, default=6,
                    help="DataLoader worker processes preparing batches (0: in the loop; "
                    "measured 2026-12-14: 0 167, 6 461, 12 427 images/s)")
    ap.add_argument("--max-batches", type=int, default=0, help="stop each epoch early (timing)")
    a = ap.parse_args()
    root = Path(a.root)
    out = root / "data/cover-model/runs" / a.name
    out.mkdir(parents=True, exist_ok=True)
    test = json.loads((root / "data/cover-model/test.json").read_text())
    dev = "cuda"
    model = Model(root / "data/models/dinov2-base-pt", a.blocks, a.dim).to(dev)
    scans = sorted((root / a.scans).glob("*.jpg"))
    # the test's own records (its releases and their masters) never train
    ex = root / "data/cover-model/exclude.txt"
    held = set(ex.read_text().split()) if ex.exists() else set()
    scans = [s for s in scans if s.stem not in held]
    print(f"{len(scans)} scans ({len(held)} test keys held out)", flush=True)
    rng = np.random.default_rng(0)
    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=a.lr, weight_decay=0.05)
    scaler = torch.amp.GradScaler()
    log = []
    for ep in range(0 if a.score_only else a.epochs):
        order = rng.permutation(len(scans))
        model.train()
        t0, losses = time.time(), []
        for bi, (clean, view) in enumerate(batches(scans, order, a, rng, ep)):
            if a.max_batches and bi >= a.max_batches:
                break
            wait_idle(root)
            clean, view = clean.to(dev, non_blocking=True), view.to(dev, non_blocking=True)
            imgs = clean
            with torch.autocast("cuda", dtype=torch.float16):
                za, zb = model(view), model(clean)
                logits = za @ zb.T / a.temp
                y = torch.arange(len(imgs), device=dev)
                loss = (F.cross_entropy(logits, y) + F.cross_entropy(logits.T, y)) / 2
            opt.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.step(opt)
            scaler.update()
            losses.append(float(loss))
        dt = time.time() - t0
        print(f"epoch {ep + 1}: loss {np.mean(losses):.3f}, {dt:.0f} s, "
              f"{2 * len(scans) / max(dt, 1):.0f} images/s", flush=True)
        torch.save({"head": model.head.state_dict(),
                    # parameters, not state_dict(): its tensors carry no requires_grad
                    "blocks": {k: v.detach() for k, v in model.named_parameters()
                               if v.requires_grad}},
                   out / "last.pt")
        log.append({"epoch": ep + 1, "loss": float(np.mean(losses)), "seconds": dt})
    wait_idle(root)
    s = score(model, root, test)
    s.update({"scans": len(scans), "epochs": a.epochs, "log": log,
              "gpu_gb": torch.cuda.max_memory_allocated() / 1e9})
    (out / "score.json").write_text(json.dumps(s, indent=1))
    print(json.dumps({k: v for k, v in s.items() if k != "log"}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
