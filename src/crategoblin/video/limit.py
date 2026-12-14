"""One limit on video decoders across every process on the box, and a memory floor.

On 2026-12-13 the Review page asked for ~200 record stills at once; the web app's thread
pool decoded 39 of them side by side (full-size 4K HDR, 0.5-2 GB each) and the box ran
out of memory: the kernel killed pmg's own apps (docs/incident-2026-12-13-oom.md).

Every ffmpeg the app or a script starts goes through `slot()`: at most [video]
max_ffmpeg decoders run at once on the box, counted with lock files under
$XDG_RUNTIME_DIR/crategoblin-ffmpeg (flock: released by the kernel when a process dies, so a crash never
leaks a slot), shared by the web app, the pipeline and every script. A decoder also waits
while the box has less than [guard] min_available_gib of memory available.
"""
from __future__ import annotations

import contextlib
import fcntl
import os
import time
from collections.abc import Iterator
from pathlib import Path

_cfg: dict | None = None


def lock_home(name: str = "") -> str:
    """Where the box-wide slots live: one folder per user, the same whichever checkout
    or worktree a process runs from ($XDG_RUNTIME_DIR, a tmpfs; /tmp without one).
    An absolute [video] lock_dir overrides it."""
    if name and Path(name).is_absolute():
        return name
    base = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/crategoblin-{os.getuid()}"
    return str(Path(base) / (name or "crategoblin-ffmpeg"))


def settings() -> dict:
    """[video] max_ffmpeg, ffmpeg_threads, lock_dir and [guard] min_available_gib."""
    global _cfg
    if _cfg is None:
        try:
            from crategoblin import config

            c = config.load()
        except Exception:  # noqa: BLE001 - no config at hand (a bare checkout): defaults
            c = {}
        v, g = c.get("video") or {}, c.get("guard") or {}
        _cfg = {"max_ffmpeg": int(v.get("max_ffmpeg", 4)),
                "ffmpeg_threads": int(v.get("ffmpeg_threads", 2)),
                "lock_dir": lock_home(v.get("lock_dir", "")),
                "min_available_gib": float(g.get("min_available_gib", 8.0)),
                "hwaccel": str(v.get("hwaccel", "")),
                "hwaccel_device": str(v.get("hwaccel_device", "0"))}
    return _cfg


def available_gib() -> float:
    """MemAvailable from /proc/meminfo (a large number where there is none)."""
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) / 1024 / 1024
    except OSError:
        pass
    return 1e9


@contextlib.contextmanager
def slot(n: int | None = None, lock_dir: str | Path | None = None,
         min_gib: float | None = None, poll: float = 0.05,
         mem=available_gib) -> Iterator[int]:
    """Hold one of `n` decoder slots (box-wide) for the duration of the block."""
    s = settings()
    n = max(1, int(n if n is not None else s["max_ffmpeg"]))
    d = Path(lock_dir or s["lock_dir"])
    d.mkdir(parents=True, exist_ok=True)
    floor = s["min_available_gib"] if min_gib is None else min_gib
    while True:
        if mem() >= floor:
            for i in range(n):
                fd = os.open(d / f"slot-{i}.lock", os.O_RDWR | os.O_CREAT, 0o644)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    os.close(fd)
                    continue
                try:
                    yield i
                finally:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                    os.close(fd)
                return
        time.sleep(poll)


def hwaccel_args() -> list[str]:
    """Decode on a GPU's video engine (NVDEC) when [video] hwaccel = "cuda": the frames
    come back to memory, so the filters and colours are as before."""
    s = settings()
    if not s.get("hwaccel"):
        return []
    return ["-hwaccel", s["hwaccel"], "-hwaccel_device", s.get("hwaccel_device", "0")]


def threads_args() -> list[str]:
    """ffmpeg options capping its own threads (decoder and filters)."""
    t = int(settings()["ffmpeg_threads"])
    if t <= 0:
        return []  # ffmpeg's own choice (about one thread per core)
    return ["-threads", str(t), "-filter_threads", str(t)]
