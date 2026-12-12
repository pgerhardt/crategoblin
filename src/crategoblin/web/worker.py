"""One background worker: runs queued jobs one at a time (the GPU takes one video at a time).

Each stage is the existing command line tool, run as a child process, so a crash in one
video cannot take the server down. A stage whose output is already on disk is skipped,
which is how a job interrupted by a restart resumes.
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from crategoblin.web.store import Job, Store
from crategoblin.web.words import START, plain

# (stage name shown to the user, cg arguments, output file that marks it done)
Progress = Callable[[str, str], None]           # (stage, detail)
Runner = Callable[[Job, Path, Path, Progress], None]


def stages(video: Path, run: Path, cfg: dict) -> list[tuple[str, list[str], Path]]:
    ident = ["identify", str(run)]
    out = "predictions_ocr.json"
    if cfg.get("use_vlm"):
        ident.append("--vlm")
        out = "predictions_vlm.json"
    if cfg.get("use_claude"):
        ident.append("--claude")
        out = "predictions_claude.json"
    return [
        ("Finding records", ["segment", str(video), "--out", str(run)],
         run / "predictions.json"),
        ("Naming them", ident, run / out),
        ("Pricing", ["rank", str(run), "--predictions", str(run / out), "--details"],
         run / "ranked.json"),
    ]


def cli_runner(cfg: dict) -> Runner:
    def run(job: Job, video: Path, run_dir: Path, progress: Progress) -> None:
        run_dir.mkdir(parents=True, exist_ok=True)
        log = run_dir.parent / "log.txt"
        for name, args, done in stages(video, run_dir, cfg):
            if done.exists():
                continue
            progress(name, START.get(name, ""))
            with log.open("a") as fh:
                fh.write(f"== {name}\n")
                p = subprocess.Popen([sys.executable, "-m", "crategoblin.cli", *args],
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, bufsize=1)
                for line in p.stdout:
                    fh.write(line)
                    words = plain(line)
                    if words:
                        progress(name, words)
                if p.wait() != 0:
                    raise RuntimeError(f"{name} failed (see log)")
    return run


def claude_usd(run_dir: Path) -> float:
    f = run_dir / "claude_cost.json"
    return json.loads(f.read_text()).get("usd_this_run", 0.0) if f.exists() else 0.0


class Worker:
    def __init__(self, store: Store, runner: Runner, idle_seconds: float = 1.0):
        self.store, self.runner, self.idle = store, runner, idle_seconds
        self._wake = threading.Event()
        self._stop = threading.Event()
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        self.store.requeue_interrupted()
        self.thread = threading.Thread(target=self._loop, daemon=True, name="cg-worker")
        self.thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def poke(self) -> None:
        self._wake.set()

    def run_one(self) -> bool:
        """Run the oldest queued job; False when the queue is empty."""
        job = self.store.next_queued()
        if not job:
            return False
        s = self.store
        s.update(job.id, status="running", error="")
        run_dir = s.run_dir(job.id)
        try:
            self.runner(job, s.video(job), run_dir,
                        lambda stage, detail: s.update(job.id, stage=stage, detail=detail))
            s.update(job.id, status="done", stage="Done", detail="",
                     usd=claude_usd(run_dir), finished=time.time())
        except Exception as e:  # noqa: BLE001 - any failure ends this job, not the worker
            s.update(job.id, status="failed", error=str(e)[:300], usd=claude_usd(run_dir),
                     finished=time.time())
        return True

    def _loop(self) -> None:
        while not self._stop.is_set():
            if not self.run_one():
                self._wake.wait(self.idle)
                self._wake.clear()
