"""The box-wide decoder limit and the memory guard (docs/incident-2026-12-13-oom.md)."""
import os
import subprocess
import sys
import textwrap
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from crategoblin import guard
from crategoblin.video import decode, limit


def overlap(log: Path) -> int:
    """Most decoders running at once, from 'start'/'end' lines."""
    ev = []
    for line in log.read_text().split():
        kind, t = line.split(":")
        ev.append((float(t), 0 if kind == "end" else 1))
    run = peak = 0
    for _, k in sorted(ev):
        run += 1 if k else -1
        peak = max(peak, run)
    return peak


def fake_ffmpeg(tmp_path: Path) -> Path:
    """An 'ffmpeg' that logs when it runs and writes two 2x2 RGB frames."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    f = bin_ / "ffmpeg"
    f.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import sys, time
        log = open({str(tmp_path / "log")!r}, "a")
        log.write(f"start:{{time.time()}}\\n"); log.flush()
        time.sleep(0.15)
        log.write(f"end:{{time.time()}}\\n"); log.flush()
        sys.stdout.buffer.write(bytes(24)); sys.stdout.flush()
        """))
    f.chmod(0o755)
    return bin_


def test_decode_never_runs_more_than_max_ffmpeg_at_once(tmp_path, monkeypatch):
    bin_ = fake_ffmpeg(tmp_path)
    monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(decode, "probe", lambda p: decode.VideoInfo(2, 2, 1.0, 30.0, False))
    monkeypatch.setattr(limit, "_cfg", {"max_ffmpeg": 3, "ffmpeg_threads": 2,
                                        "lock_dir": str(tmp_path / "locks"),
                                        "min_available_gib": 0})
    # 40 requests at once, as the web app's thread pool sent them on 2026-12-13
    with ThreadPoolExecutor(40) as ex:
        got = list(ex.map(lambda i: decode.frame_at(Path("x.mov"), 0.1 * i), range(40)))
    assert len(got) == 40 and got[0].shape == (2, 2, 3)
    assert overlap(tmp_path / "log") <= 3
    assert overlap(tmp_path / "log") >= 2   # the slots are used, not one at a time


def test_the_limit_holds_across_processes(tmp_path):
    code = textwrap.dedent(f"""
        import sys, time
        sys.path.insert(0, {str(Path(decode.__file__).parents[2])!r})
        from crategoblin.video import limit
        with limit.slot(2, {str(tmp_path / "locks")!r}, min_gib=0):
            with open({str(tmp_path / "log")!r}, "a") as f:
                f.write(f"start:{{time.time()}}\\n")
            time.sleep(0.2)
            with open({str(tmp_path / "log")!r}, "a") as f:
                f.write(f"end:{{time.time()}}\\n")
        """)
    ps = [subprocess.Popen([sys.executable, "-c", code]) for _ in range(6)]
    assert all(p.wait(30) == 0 for p in ps)
    assert overlap(tmp_path / "log") == 2


def test_a_decoder_waits_while_memory_is_low(tmp_path):
    readings = iter([2.0, 3.0, 20.0])
    with limit.slot(4, tmp_path, min_gib=8, poll=0.01, mem=lambda: next(readings)) as i:
        assert i == 0
    try:
        next(readings)
        raise AssertionError("waited past the floor")
    except StopIteration:
        pass


def test_a_dead_holder_never_leaks_its_slot(tmp_path):
    code = (f"import sys; sys.path.insert(0, {str(Path(decode.__file__).parents[2])!r})\n"
            "from crategoblin.video import limit\nimport os\n"
            f"with limit.slot(1, {str(tmp_path)!r}, min_gib=0):\n    os._exit(1)\n")
    subprocess.run([sys.executable, "-c", code], check=False)
    done = threading.Event()

    def take():
        with limit.slot(1, tmp_path, min_gib=0):
            done.set()

    threading.Thread(target=take, daemon=True).start()
    assert done.wait(5)


def test_guard_stops_a_job_when_the_box_runs_low(tmp_path):
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                         start_new_session=True)
    fired = guard.watch(p, min_gib=8, mem=lambda: 1.0, every=0.05, grace=2)
    assert p.wait(10) != 0 and fired.is_set()


def test_guard_runs_jobs_one_at_a_time(tmp_path, monkeypatch):
    monkeypatch.setenv("CG_NO_SCOPE", "1")
    log = tmp_path / "log"
    cfg = {"guard": {"batch_lock": str(tmp_path / "batch.lock"), "min_available_gib": 0}}
    job = [sys.executable, "-c",
           (f"import time; f=open({str(log)!r},'a'); f.write(f'start:{{time.time()}}\\n'); "
            f"f.flush(); time.sleep(0.2); f.write(f'end:{{time.time()}}\\n')")]
    ts = [threading.Thread(target=guard.run, args=(job, cfg)) for _ in range(3)]
    t0 = time.time()
    for t in ts:
        t.start()
    for t in ts:
        t.join(30)
    assert overlap(log) == 1 and time.time() - t0 >= 0.6


def test_scope_sets_a_memory_ceiling(monkeypatch):
    monkeypatch.delenv("CG_NO_SCOPE", raising=False)
    monkeypatch.setattr(guard.shutil, "which", lambda c: "/usr/bin/systemd-run")
    cmd = guard.scoped(["cg", "rank"], 24, check=lambda: True)
    assert cmd[:3] == ["systemd-run", "--user", "--scope"] and "MemoryMax=24G" in cmd
    assert cmd[-2:] == ["cg", "rank"]


def test_the_slots_are_the_same_folder_for_every_checkout(monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/1000")
    assert limit.lock_home() == "/run/user/1000/crategoblin-ffmpeg"
    assert limit.lock_home("/srv/locks") == "/srv/locks"
    monkeypatch.delenv("XDG_RUNTIME_DIR")
    assert limit.lock_home().startswith("/tmp/crategoblin-")


def test_guarded_jobs_on_different_resources_overlap(tmp_path, monkeypatch):
    monkeypatch.setenv("CG_NO_SCOPE", "1")
    log = tmp_path / "log"
    cfg = {"guard": {"batch_lock": str(tmp_path / "batch.lock"), "min_available_gib": 0}}
    job = [sys.executable, "-c",
           (f"import time; f=open({str(log)!r},'a'); f.write(f'start:{{time.time()}}\\n'); "
            f"f.flush(); time.sleep(0.3); f.write(f'end:{{time.time()}}\\n')")]
    ts = [threading.Thread(target=guard.run, args=(job, cfg), kwargs={"resource": r})
          for r in ("gpu0", "cpu")]
    for t in ts:
        t.start()
    for t in ts:
        t.join(30)
    assert overlap(log) == 2
