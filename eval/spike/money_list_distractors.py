"""Fetch N distractor covers for the money-list spike.

Random LP albums 1950-85 from the catalog (seed 7), their master's primary image via the
read-only, cached, rate-limited Discogs client, images from i.discogs.com spaced 1 s apart,
kept in data/money-spike/distractors. Usage (CG_ROOT: the checkout whose data/ to use):

    CG_ROOT=<checkout> python eval/spike/money_list_distractors.py 2000
"""
import os
import random
import sqlite3
import sys
import time
from pathlib import Path

from crategoblin import config
from crategoblin.identify.claude import load_env
from crategoblin.price import art, discogs

ROOT = Path(os.environ.get("CG_ROOT") or Path(__file__).resolve().parents[2])


def main(n: int) -> None:
    load_env(ROOT / ".env")
    cfg = config.load()
    client = discogs.Client(cfg["discogs"], ROOT / cfg["discogs"]["cache_dir"])
    out = ROOT / "data/money-spike/distractors"
    out.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(f"file:{ROOT / cfg['catalog']['db_path']}?mode=ro", uri=True)
    ids = [r[0] for r in con.execute("SELECT master_id FROM masters WHERE year BETWEEN 1950 "
                                     "AND 1985 AND fmts LIKE '%LP%'")]
    random.seed(7)
    random.shuffle(ids)
    have, last, tried = len([f for f in out.glob("*.jpg") if not f.stem.endswith("-t")]), 0.0, 0
    for mid in ids:
        if have >= n:
            break
        if (out / f"m{mid}.jpg").exists():
            continue
        tried += 1
        try:
            uri = art.pick(client.master(mid))
        except Exception as e:  # noqa: BLE001 - a spike: skip the master, keep going
            print("master", mid, type(e).__name__, flush=True)
            continue
        if not uri:
            continue
        time.sleep(max(0, last + 1.0 - time.time()))
        try:
            data = art.http_fetch(uri)
        except Exception as e:  # noqa: BLE001
            print("image", mid, type(e).__name__, flush=True)
            continue
        finally:
            last = time.time()
        if art.save(data, out / f"m{mid}.jpg", 600, 100):
            have += 1
            if have % 100 == 0:
                print(have, "covers", tried, "tried", client.requests, "api calls", flush=True)
    print("done", have, flush=True)


if __name__ == "__main__":
    main(int(sys.argv[1]))
