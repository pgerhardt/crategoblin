"""Run our batch jobs so they can never take the box down (docs/incident-2026-12-13-oom.md).

`cg guard -- <command>` (and the web worker's pipeline stages) runs a command
- in its own systemd user scope with MemoryMax = [guard] batch_memory_max_gib, when
  systemd-run --user is at hand (no sudo): the kernel stops it at its ceiling instead of
  killing pmg's own apps;
- under a watchdog that stops it (SIGTERM, then SIGKILL) when the whole box has less than
  [guard] min_available_gib available;
- one at a time per resource: a lock file ($XDG_RUNTIME_DIR/crategoblin-batch-<resource>.lock)
  serialises guarded jobs on the same resource (gpu0, gpu1, cpu, net), so two bulk jobs
  never step on each other, while jobs on different resources may run side by side.
"""
from __future__ import annotations

import contextlib
import fcntl
import os
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

from crategoblin.video.limit import available_gib, lock_home

STOPPED_LOW_MEMORY = 75


def settings(cfg: dict | None = None) -> dict:
    if cfg is None:
        from crategoblin import config

        cfg = config.load()
    g = cfg.get("guard") or {}
    return {"max_gib": float(g.get("batch_memory_max_gib", 24)),
            "min_gib": float(g.get("min_available_gib", 8)),
            "lock": Path(lock_home(g.get("batch_lock", "crategoblin-batch.lock")))}


_scope_ok: bool | None = None


def scope_works() -> bool:
    """systemd-run --user can make a scope here (checked once): else the watchdog alone."""
    global _scope_ok
    if _scope_ok is None:
        try:
            _scope_ok = subprocess.run(
                ["systemd-run", "--user", "--scope", "--quiet", "-p", "MemoryMax=1G", "true"],
                check=False, capture_output=True, timeout=20).returncode == 0
        except (OSError, subprocess.SubprocessError):
            _scope_ok = False
    return _scope_ok


def scoped(cmd: Sequence[str], max_gib: float, check: Callable[[], bool] = scope_works
           ) -> list[str]:
    """cmd inside a user scope with a memory ceiling, where systemd-run is available."""
    if not shutil.which("systemd-run") or os.environ.get("CG_NO_SCOPE") or not check():
        return list(cmd)
    return ["systemd-run", "--user", "--scope", "--quiet", "-p", f"MemoryMax={max_gib:g}G",
            "-p", "MemorySwapMax=0", "--", *cmd]


@contextlib.contextmanager
def one_at_a_time(lock: Path, wait: bool = True) -> Iterator[None]:
    lock.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        yield
    finally:
        os.close(fd)


def watch(p: subprocess.Popen, min_gib: float, mem: Callable[[], float] = available_gib,
          every: float = 1.0, grace: float = 10.0) -> threading.Event:
    """Stop p's process group when the box runs low; the returned event says it did."""
    fired = threading.Event()

    def run() -> None:
        while p.poll() is None:
            if mem() < min_gib:
                fired.set()
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(p.pid, signal.SIGTERM)
                end = time.time() + grace
                while p.poll() is None and time.time() < end:
                    time.sleep(0.2)
                if p.poll() is None:
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(p.pid, signal.SIGKILL)
                return
            time.sleep(every)

    threading.Thread(target=run, daemon=True).start()
    return fired


def popen(cmd: Sequence[str], cfg: dict | None = None, **kw) -> tuple[subprocess.Popen,
                                                                       threading.Event]:
    """Start cmd guarded (scope + watchdog), in its own process group."""
    s = settings(cfg)
    p = subprocess.Popen(scoped(cmd, s["max_gib"]), start_new_session=True, **kw)
    return p, watch(p, s["min_gib"])


def run(cmd: Sequence[str], cfg: dict | None = None, serial: bool = True,
        resource: str = "") -> int:
    """Run cmd guarded and, by default, one guarded job at a time on its resource ("gpu0",
    "gpu1", "cpu", "net": two bulk jobs on different resources may overlap). Its exit
    code, or 75 when the watchdog stopped it for lack of memory."""
    s = settings(cfg)
    lock = s["lock"]
    if resource:
        lock = lock.with_name(f"{lock.stem}-{resource}{lock.suffix}")
    with one_at_a_time(lock) if serial else contextlib.nullcontext():
        p, fired = popen(cmd, cfg)
        code = p.wait()
    if fired.is_set():
        print(f"guard: stopped, the box had under {s['min_gib']:g} GiB available", flush=True)
        return STOPPED_LOW_MEMORY
    return code
