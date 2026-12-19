"""One background worker: runs queued jobs one at a time (the GPU takes one video at a time).

Each stage is the existing command line tool, run as a child process, so a crash in one
video cannot take the server down. A stage whose output is already on disk is skipped,
which is how a job interrupted by a restart resumes.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from crategoblin.identify import ruled
from crategoblin.web.store import Job, Store
from crategoblin.web.words import START, plain

# (stage name shown to the user, cg arguments, output file that marks it done)
Progress = Callable[[str, str], None]           # (stage, detail)
Runner = Callable[[Job, Path, Path, Progress], None]


def stages(video: Path, run: Path, cfg: dict) -> list[tuple[str, list[str], Path]]:
    ident = ["identify", str(run), "--video", str(video)]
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
        ("Pricing", ["rank", str(run), "--predictions", str(run / out), "--details",
                     "--video", str(video)],
         run / "ranked.json"),
    ] + ([("Cover pictures", ["covers", str(run), "--vlm"], run / "covers" / "index.json"),
          ("Checking covers", ["covercheck", str(run)], run / "covercheck.json"),
          ("Reading labels", ["labelprint", str(run)], run / "labelprint.json"),
          ("Checking labels", ["labelcheck", str(run)], run / "labelcheck.json"),
          ("Likely names", ["likely", str(run)], run / "likely.json")]
         if cfg.get("use_vlm") else []) + [
        *([("Covers without a title", ["untitled", str(run)], run / "untitled.json")]
          if cfg.get("untitled_line") and cfg.get("use_vlm") else []),
        *([("Two copies", ["copies", str(run)], run / "copies.json")] if cfg.get("use_vlm") else []),
        # last: the list is already up; this only adds the Keepers order
        ("Keepers", ["keepers", str(run)], run / "keepers.json"),
        ("Notable pressings", ["variants", str(run)], run / "variants.json"),
        ("Pressing guides", ["guides", str(run)], run / "guides.json"),
        ("Cover art", ["art", str(run)], run / "art.json"),
        # every record's still, so viewing never decodes video (docs/box-limits.md)
        ("Stills", ["stills", str(run), "--video", str(video)], run / "stills" / "done.json")]


# stages that need only the names, started beside one that mostly waits on Discogs
BESIDE = {"Pricing": "Cover pictures"}


def job_env(job: Job) -> dict[str, str]:
    """The stages' environment: a 45s job reads [singles] over config.toml (CG_KIND)."""
    env = dict(os.environ)
    env.pop("CG_KIND", None)
    if getattr(job, "kind", "lp") == "45":
        env["CG_KIND"] = "45"
    return env


def timing(run_dir: Path, stage: str | None = None, **marks: float) -> None:
    """Record when things happened in run/timings.json (epoch seconds): marks such as
    upload_done, started and finished, and each stage's start, end and seconds."""
    f = run_dir / "timings.json"
    try:
        t = json.loads(f.read_text()) if f.exists() else {}
    except ValueError:
        t = {}
    if stage:
        st = t.setdefault("stages", {}).setdefault(stage, {})
        st.update(marks)
        if "start" in st and "end" in st:
            st["seconds"] = round(st["end"] - st["start"], 1)
    else:
        t.update(marks)
    run_dir.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(t, indent=1))


def cli_runner(cfg: dict) -> Runner:
    def run(job: Job, video: Path, run_dir: Path, progress: Progress) -> None:
        run_dir.mkdir(parents=True, exist_ok=True)
        log = run_dir.parent / "log.txt"
        from crategoblin import guard

        todo = stages(video, run_dir, cfg)
        by_name = {n: (a, d) for n, a, d in todo}
        beside_done: set[str] = set()
        for name, args, done in todo:
            if done.exists() or name in beside_done:
                continue
            # a stage that needs only the names runs beside one that waits on Discogs
            side = BESIDE.get(name) if cfg.get("stream", True) else None
            side_p = None
            if side in by_name and not by_name[side][1].exists():
                beside_done.add(side)
                timing(run_dir, side, start=time.time())
                side_log = run_dir.parent / f"log-{side.replace(' ', '-').lower()}.txt"
                side_fh = side_log.open("w")
                side_p, side_low = guard.popen(
                    [sys.executable, "-m", "crategoblin.cli", *by_name[side][0]], cfg,
                    stdout=side_fh, stderr=subprocess.STDOUT, text=True, env=job_env(job))
            progress(name, START.get(name, ""))
            timing(run_dir, name, start=time.time())
            with log.open("a") as fh:
                fh.write(f"== {name}\n")
                # its own memory ceiling, stopped if the box runs low (guard.py)
                p, low = guard.popen([sys.executable, "-m", "crategoblin.cli", *args], cfg,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, bufsize=1, env=job_env(job))
                for line in p.stdout:
                    fh.write(line)
                    words = plain(line)
                    if words:
                        progress(name, words)
                rc = p.wait()
                if side_p is not None:
                    side_rc = side_p.wait()
                    side_fh.close()
                    fh.write(f"== {side} (beside {name})\n{side_log.read_text()}")
                    side_log.unlink(missing_ok=True)
                    timing(run_dir, side, end=time.time())
                    if side_rc != 0 and rc == 0:
                        if side_low.is_set():
                            raise RuntimeError(f"{side} stopped: the box ran low on memory")
                        raise RuntimeError(f"{side} failed (see log)")
                if rc != 0:
                    if low.is_set():
                        raise RuntimeError(f"{name} stopped: the box ran low on memory")
                    raise RuntimeError(f"{name} failed (see log)")
                if side_p is not None:
                    # again on the finished list: the few records pricing re-cropped
                    fh.flush()
                    # (the rest are answered from the model's cache in a second or two)
                    q, _ = guard.popen([sys.executable, "-m", "crategoblin.cli",
                                        *by_name[side][0]], cfg, stdout=fh,
                                       stderr=subprocess.STDOUT, text=True, env=job_env(job))
                    if q.wait() != 0:
                        raise RuntimeError(f"{side} failed (see log)")
            timing(run_dir, name, end=time.time())
    return run


def claude_usd(run_dir: Path) -> float:
    f = run_dir / "claude_cost.json"
    return json.loads(f.read_text()).get("usd_this_run", 0.0) if f.exists() else 0.0


class Worker:
    def __init__(self, store: Store, runner: Runner, idle_seconds: float = 1.0,
                 on_done: Callable[[Job], None] | None = None,
                 hold: Callable[[], bool] | None = None):
        self.store, self.runner, self.idle = store, runner, idle_seconds
        self.on_done = on_done  # called once a video's first run has finished
        self.hold = hold  # True: wait before starting another video (live stills first)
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
        if self.hold and self.hold():
            return False
        job = self.store.next_queued()
        if not job:
            return False
        if job.rerun:
            self._redo(job)
            return True
        s = self.store
        s.update(job.id, status="running", error="")
        run_dir = s.run_dir(job.id)
        try:
            video = s.video(job)
            timing(run_dir, created=job.created, started=time.time(),
                   upload_done=video.stat().st_mtime if video.exists() else job.created)
        except OSError:
            pass
        try:
            self.runner(job, s.video(job), run_dir,
                        lambda stage, detail: s.update(job.id, stage=stage, detail=detail))
            s.update(job.id, status="done", stage="Done", detail="",
                     usd=claude_usd(run_dir), finished=time.time())
            timing(run_dir, finished=time.time())
            if self.on_done:
                self.on_done(s.get(job.id))
        except Exception as e:  # noqa: BLE001 - any failure ends this job, not the worker
            s.update(job.id, status="failed", error=str(e)[:300], usd=claude_usd(run_dir),
                     finished=time.time())
        return True

    def _redo(self, job: Job) -> None:
        """A re-run of a finished job, in run.next beside the results still shown; they
        are swapped in only when it finishes ('full': every stage again from the stored
        video; 'prices': pricing only, on the names already found)."""
        s = self.store
        run, nxt, prev = (s.run_dir(job.id), s.dir(job.id) / "run.next",
                          s.dir(job.id) / "run.prev")
        s.update(job.id, status="running", error="")
        try:
            if not nxt.exists():
                if job.rerun == "prices":
                    shutil.copytree(run, nxt, ignore=shutil.ignore_patterns(
                        "ranked.json", "ranked.partial.json", "covers", "keepers.json", "art.json",
                        "covercheck.json", "labelprint.json", "labelcheck.json", "likely.json"))
                else:
                    nxt.mkdir(parents=True)
                    ruled.save(run, nxt, s.ruled(job.id))
            self.runner(job, s.video(job), nxt,
                        lambda stage, detail: s.update(job.id, stage=stage, detail=detail))
            back = ruled.keep_named(run, nxt)
            if back:
                print(f"re-run {job.id}: {len(back)} named records put back", flush=True)
            # asked again now: an answer may have been given while this ran
            gone = ruled.lost(run, nxt, s.ruled(job.id))
            if gone:
                raise RuntimeError(f"it would lose {len(gone)} of your answers (at "
                                   f"{', '.join(gone[:5])} s), so the list stays as it was")
            if prev.exists():
                shutil.rmtree(prev)
            run.replace(prev)
            nxt.replace(run)
            usd = job.usd + (claude_usd(run) if job.rerun == "full" else 0.0)
            s.update(job.id, status="done", stage="Done", detail="", rerun="", usd=usd,
                     finished=time.time())
            if self.on_done and (s.dir(job.id) / "live").is_dir():
                # a live crate's video has had its full run: send the finds it adds
                self.on_done(s.get(job.id))
        except Exception as e:  # noqa: BLE001 - the old results stay
            shutil.rmtree(nxt, ignore_errors=True)
            s.update(job.id, status="done", stage="Done", detail="", rerun="",
                     error=f"Re-run failed: {str(e)[:250]}")

    def _loop(self) -> None:
        while not self._stop.is_set():
            if not self.run_one():
                self._wake.wait(self.idle)
                self._wake.clear()
