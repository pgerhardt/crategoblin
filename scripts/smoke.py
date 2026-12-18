"""End-to-end smoke test, run before every deploy (docs/deploy.md): a throwaway copy of the
web app on 127.0.0.1 (its own data dir, the real live naming workers and video worker,
the local vision model, no Claude, no Access, no push) gets

1. about 10 phone stills through /api/live, one of them a Check pressing record (the path
   that broke on 2026-12-14), and
2. one short video clip through the worker's whole pipeline,

and exits non-zero if any live batch or any stage failed. Prints one line per check and a
final PASS/FAIL. Uses only the box's own data: crops of two of pmg's crates ([smoke] in
config.toml) and an 8-second stream copy of one test video (made once, no re-encode).

usage: .venv/bin/python scripts/smoke.py [--port 8799] [--keep] [--root DIR]
(--root: the checkout whose data/ to use, for a branch tested from another worktree)
"""

from __future__ import annotations

import argparse
import io
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from crategoblin import config

OWNER = "smoke@example.invalid"


def clip(cfg: dict, root: Path) -> Path:
    """The short video: the first seconds of a test video, stream-copied once (no decode)."""
    s = cfg["smoke"]
    out = root / s["clip"]
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-t", str(s["clip_seconds"]),
                        "-i", str(root / s["clip_from"]), "-c", "copy", str(out)], check=True)
    return out


def stills(cfg: dict, root: Path) -> list[tuple[float, bytes]]:
    """[(t, jpeg)] at the phone's size: the first crops of one crate, then the pressing one."""
    from PIL import Image

    s, px = cfg["smoke"], int(cfg["smoke"].get("px", 1024))
    run = root / cfg["web"]["data_dir"] / "jobs"
    files = sorted((run / s["live_job"] / "run").glob("crop_*.jpg"))[: int(s["live_stills"])]
    files.append(run / s["pressing_job"] / "run" / s["pressing_crop"])
    out = []
    for i, f in enumerate(files):
        im = Image.open(f).convert("RGB")
        im.thumbnail((px, px))
        b = io.BytesIO()
        im.save(b, "JPEG", quality=87)
        out.append((float(i), b.getvalue()))
    return out


class Api:
    def __init__(self, port: int):
        self.base = f"http://127.0.0.1:{port}"

    def __call__(self, method: str, path: str, body: bytes | None = None,
                 ctype: str = "application/json") -> dict:
        r = urllib.request.Request(self.base + path, data=body, method=method,
                                   headers={"Content-Type": ctype})
        return json.loads(urllib.request.urlopen(r, timeout=60).read())


def answers_shown(cfg: dict, root: Path, tmp: Path) -> str:
    """The live jobs.db copied (read-only) beside links to its crates, and every answer in it
    looked up on the rows the pages draw (web/answers.py). "" when all agree."""
    import sqlite3

    from crategoblin.web import answers
    from crategoblin.web.app import create_app

    live = root / "data" / "web"
    if not (live / "jobs.db").exists():
        print("answers: no live answers here, not checked", flush=True)
        return ""
    tmp.mkdir()
    src, dst = sqlite3.connect(f"file:{live / 'jobs.db'}?mode=ro", uri=True), \
        sqlite3.connect(tmp / "jobs.db")
    src.backup(dst)
    src.close()
    dst.close()
    for x in live.iterdir():
        if not x.name.startswith("jobs.db"):
            (tmp / x.name).symlink_to(x)
    app = create_app({**cfg, "web": {**cfg["web"], "data_dir": str(tmp)}}, root,
                     lambda *a: None, start_worker=False)
    n, bad = 0, []
    for (who,) in app.state.store.db.execute("select distinct owner from visits").fetchall():
        k, wrong, _ = answers.check(app.state.flow, who)
        n, bad = n + k, bad + wrong
    print(f"answers: {n} stored, {len(bad)} not shown as given "
          f"{'ok' if not bad else 'FAIL'}", flush=True)
    for x in bad[:10]:
        print("  " + x)
    # pmg's answers in the answer keys are in the app too (web/keycheck.py)
    from crategoblin.web import keycheck
    k, off, gone = keycheck.check(app.state.flow, root / "eval" / "truth")
    print(f"keys: {k} answers of pmg's, {len(off)} not in the app "
          f"{'ok' if not off else 'FAIL'} ({len(gone)} spans with no row)", flush=True)
    for x in off[:10]:
        print("  " + x)
    return "answers" if bad else "keys" if off else ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8799)
    ap.add_argument("--keep", action="store_true", help="keep the throwaway data dir")
    ap.add_argument("--root", type=Path, default=ROOT)
    args = ap.parse_args()
    root = args.root.resolve()
    cfg = config.load(ROOT / "config.toml")
    s = cfg["smoke"]
    tmp = Path(tempfile.mkdtemp(prefix="cg-smoke-"))
    pics, video = stills(cfg, root), clip(cfg, root)
    web = cfg["web"]
    web.update(data_dir=str(tmp), require_access=False, lan_listen=["127.0.0.1"],
               lan_port=args.port, lan_allow=["127.0.0.0/8"], adopt_ownerless=False,
               use_claude=False)
    cfg["places"]["provider"] = "none"
    cfg["push"] = {**cfg.get("push", {}), "enabled": False}

    import uvicorn

    from crategoblin.web.app import create_app
    from crategoblin.web.worker import cli_runner

    app = create_app(cfg, root, cli_runner(web))
    store = app.state.store
    store.seen(OWNER)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=args.port,
                                           log_level="warning"))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    api, t0, problems = Api(args.port), time.time(), []
    deadline = t0 + float(s.get("max_seconds", 240))
    try:
        while not server.started:
            if time.time() > t0 + 30:
                raise RuntimeError("test server did not start")
            time.sleep(0.2)
        # 1. phone stills through /api/live
        v = api("POST", "/api/live/visits", json.dumps({"name": "Smoke"}).encode())
        job = api("POST", "/api/live/crates",
                  json.dumps({"visit": v["id"], "kind": "lp"}).encode())["id"]
        for seq, (t, jpg) in enumerate(pics):
            api("POST", f"/api/live/crates/{job}/stills?seq={seq}&t={t}&sharp=1000", jpg,
                "image/jpeg")
        api("POST", f"/api/live/crates/{job}/end?seconds={len(pics)}&stills={len(pics)}")
        while True:
            c = api("GET", f"/api/live/crates/{job}")
            if c["status"] == "done" or time.time() > deadline:
                break
            time.sleep(0.5)
        f = c.get("failed") or {}
        ok = c["status"] == "done" and not f.get("batches") and len(c["records"]) > 0
        print(f"live: {len(pics)} stills, {len(c['records'])} records, "
              f"{f.get('batches', 0)} failed batches in {time.time() - t0:.0f}s "
              f"{'ok' if ok else 'FAIL ' + str(f.get('last') or c['status'])}", flush=True)
        if not ok:
            problems.append("live")
        # 2. one short video through the worker
        t1 = time.time()
        j = store.create(video.name, video.stat().st_size, owner=OWNER)
        shutil.copy(video, store.video(j))
        store.update(j.id, received=j.size, status="queued")
        while True:
            jj = store.get(j.id)
            if jj.status in ("done", "failed") or time.time() > deadline:
                break
            time.sleep(1)
        ranked = store.run_dir(j.id) / "ranked.json"
        n = len(json.loads(ranked.read_text())) if ranked.exists() else 0
        log = store.dir(j.id) / "log.txt"
        tb = "Traceback" in (log.read_text() if log.exists() else "")
        ok = jj.status == "done" and n > 0 and not tb
        print(f"video: {video.name} {jj.status}, {n} records in {time.time() - t1:.0f}s "
              f"{'ok' if ok else 'FAIL ' + (jj.error or ('traceback in log' if tb else jj.status))}",
              flush=True)
        if not ok:
            problems.append("video")
        # 3. every stored answer is the one shown, on a copy of the live answers
        said = answers_shown(cfg, root, tmp / "live")
        if said:
            problems.append(said)
    except Exception as e:  # noqa: BLE001 - any error is a failed smoke test
        problems.append(f"error: {e}")
    finally:
        server.should_exit = True
        th.join(timeout=30)
    took = time.time() - t0
    if problems or args.keep:
        print(f"data kept in {tmp}")
    else:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"{'FAIL' if problems else 'PASS'} in {took:.0f}s" + (f": {', '.join(problems)}"
                                                              if problems else ""))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
