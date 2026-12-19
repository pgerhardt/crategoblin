"""Live crates: the iPhone app sends one still per record while a crate is being filmed.

The phone spots each new cover, keeps its sharpest frame and posts it here (about 1024 px,
the size that named as well as 4K in the stills-only test). Each still is saved into the
crate's run folder like a segmenter crop; background threads name whatever has arrived, a
few stills at a time, through long-lived `cg live-worker` processes (OCR engine, catalog and
Discogs client stay open between batches). Named batches are priced by processes of their
own, so a new picture never waits for the prices of the ones before it (Discogs allows 60
requests a minute); priced ones are merged into the crate's ranked.json, with an alert per
new find at once. The full video can follow
later (on Wi-Fi): it re-runs the crate the normal way, with the Claude fallback, and its
results replace the live ones when they are ready.

Files of a live crate, under the job's folder:
  run/crop_SSSS_TTTT.Ts.jpg  one still per record, named like segmenter crops
  run/ranked.json            the live list so far (the full run replaces it)
  live/stills.jsonl          one line per still: seq, crop, t, sharpness, phone text
  live/state.json            which stills are named, batches run or still to be priced, failures
  live/ended                 the phone said the crate is over (its length inside)
  live/spares.jsonl          second pictures the phone was asked for (web/spare.py)
  live/bNNNN/                one batch as `cg identify` / `cg rank` see it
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

from crategoblin.web.spare import ALT, Spares
from crategoblin.web.store import Job, Store

STATUS = "live"  # a job's status while its stills arrive and are named
# (job, batch folder holding crops + predictions.json) -> the batch's ranked records
BatchRunner = Callable[[Job, Path], list[dict]]


def crop_name(seq: int, t: float) -> str:
    return f"crop_{seq:04d}_{t:06.1f}s.jpg"


def order_key(r: dict):
    """rank.price_run's order: sure first, then pressing checks, big, want list, score."""
    pressing = bool(r.get("check_pressing")) and not r.get("check")
    return (bool(r.get("check")), pressing, not r.get("big"), not r.get("quest"),
            -((r.get("value_upside") or 0) - (r.get("value") or 0)) if r.get("check_pressing")
            else -(r.get("score") or 0))


def _named(r: dict) -> int:
    return 0 if not (r.get("artist") or r.get("title")) else 1 if r.get("check") else 2


def merge(have: list[dict], new: list[dict], same_seconds: float) -> tuple[list[dict], list[dict]]:
    """Add a batch's records to the crate's list. A sure record naming the same album as a
    sure one already there within `same_seconds` is the same cover sent twice: one row
    stays, at the earlier time (so the list does not depend on which batch finished
    first when several are named side by side). Returns (the whole list in ranking
    order, the records really added)."""
    have, added = list(have), []
    # one still is one record: a row with a name (a sure one first) stands for its picture
    best: dict[str, int] = {}
    for r in [*have, *new]:
        if r.get("crop"):
            best[r["crop"]] = max(best.get(r["crop"], 0), _named(r))
    have, new = ([r for r in rows if not r.get("crop") or _named(r) == best[r["crop"]]]
                 for rows in (have, new))

    def same(h: dict, r: dict) -> bool:
        return (not h.get("check") and (h.get("kind"), str(h.get("id"))) ==
                (r.get("kind"), str(r.get("id")))
                and abs((h.get("t") or 0) - (r.get("t") or 0)) <= same_seconds)

    for r in new:
        if r.get("check"):
            added.append(r)
            continue
        hit = next(((lst, i) for lst in (have, added) for i, h in enumerate(lst)
                    if same(h, r)), None)
        if hit is None:
            added.append(r)
        elif (r.get("t") or 0) < (hit[0][hit[1]].get("t") or 0):
            hit[0][hit[1]] = r  # the earlier sighting keeps the row (no second alert)
    out = sorted(have + added, key=order_key)
    return out, added


class Resident:
    """One `cg live-worker` child, kept running between batches, so the OCR engine, the
    catalog and the Discogs client are opened once. Restarted if it dies."""

    def __init__(self, cfg: dict, timeout: float = 300.0, cmd: list[str] | None = None,
                 do: str = ""):
        """`do`: "name" or "price" for a process that does only that; "" for both."""
        self.cfg, self.timeout, self.do = cfg, timeout, do
        self.cmd = cmd or [sys.executable, "-m", "crategoblin.cli", "live-worker"]
        self.p: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def _start(self) -> subprocess.Popen:
        env = dict(os.environ)
        env.pop("CG_KIND", None)
        # each still's searches run in short-lived threads, and glibc keeps memory aside for
        # every one: a worker grew from 1.5 to 7 GB in nine minutes of filming
        env.setdefault("MALLOC_ARENA_MAX", "2")
        return subprocess.Popen(self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, bufsize=1, env=env)

    def rough(self, job: Job, batch: Path) -> list[dict]:
        """The batch's records at one Discogs request each ([live] rough_first)."""
        return self(job, batch, {"do": "rough"})

    def check(self, job: Job, batch: Path, crops: list[str]) -> list[dict]:
        """The closer looks a closed crate gets, for these pictures of a priced batch now."""
        return self(job, batch, {"do": "check", "only": crops})

    def __call__(self, job: Job, batch: Path, more: dict | None = None) -> list[dict]:
        with self._lock:
            if self.p is None or self.p.poll() is not None:
                self.p = self._start()
            req = {"run": str(batch), "kind": getattr(job, "kind", "lp") or "lp",
                   "vlm": bool((self.cfg.get("web") or {}).get("use_vlm", True)),
                   **({"do": self.do} if self.do else {}), **(more or {})}
            self.p.stdin.write(json.dumps(req) + "\n")
            self.p.stdin.flush()
            t0 = time.time()
            with (batch / "log.txt").open("a") as log:
                for line in self.p.stdout:
                    if line.startswith("@@live "):
                        res = json.loads(line[7:])
                        if not res.get("ok"):
                            raise RuntimeError(res.get("error", "live worker failed"))
                        break
                    log.write(line)
                    if time.time() - t0 > self.timeout:
                        self.stop()
                        raise RuntimeError("live worker took too long")
                else:
                    self.p = None
                    raise RuntimeError("live worker stopped")
        f = batch / "ranked.json"
        return json.loads(f.read_text()) if f.exists() else []

    def stop(self) -> None:
        if self.p and self.p.poll() is None:
            self.p.kill()
        self.p = None


class Live:
    def __init__(self, cfg: dict, store: Store, runner: BatchRunner,
                 on_find: Callable[[Job, list[dict]], None] | None = None,
                 on_end: Callable[[Job], None] | None = None,
                 after: Callable[[Job], None] | None = None,
                 pricers: list[BatchRunner] | None = None):
        """`runner`: names a batch, and prices it too unless `pricers` do. `on_find(job, records)`: records just added (alerts); `on_end(job)`: the crate
        is over and every still is named; `after(job)`: the slow extras (keepers, art)."""
        self.cfg = cfg.get("live") or {}
        # one runner per worker thread ([live] workers resident processes, side by side:
        # the model server batches their requests, the catalog has a connection each)
        self.runners = list(runner) if isinstance(runner, (list, tuple)) else [runner]
        self.pricers = list(pricers or [])
        self._pricing: set[tuple[str, int]] = set()  # (job, batch) a pricer holds
        self.store = store
        self._inflight: dict[str, set[int]] = {}   # job -> stills a worker is naming
        self._numbered: dict[str, int] = {}       # job -> last batch number handed out
        self.on_find, self.on_end, self.after = on_find, on_end, after
        if self.after is not None and hasattr(self.after, "rest"):
            self.after.busy = self.filming  # extras step aside for a crate being filmed
        self.confidence = cfg.get("confidence") or None
        self.batch_max = int(self.cfg.get("batch_max", 6))
        self.same_seconds = float(self.cfg.get("same_seconds", 4.0))
        self.retries = int(self.cfg.get("retries", 2))
        self.rough_first = bool(self.cfg.get("rough_first"))
        self.check_first = bool(self.cfg.get("check_first"))
        # [live] look_unsure: an unsure row's cover compared and its note read while the
        # pricers are idle, not only when the crate has closed (replay 2026-12-19)
        self.look_unsure = bool(self.cfg.get("look_unsure"))
        self._to_look: list[tuple[str, int, list[str]]] = []  # (job, batch, crops)
        self._looking: list[str] = []  # crates with a look under way
        # a record worth this much could be a find: the lowest tier that alerts
        self.hope = float((cfg.get("tiers") or {}).get(
            (cfg.get("push") or {}).get("min_tier", "gold"), 10))
        # ... and a quick price this near it (a share of it) is worked out before the rest
        self.near = self.hope * float(self.cfg.get("near_find", 1.0))
        self.spares = Spares(self, self.cfg)
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._to_price = threading.Event()
        self._extras = threading.Lock()
        self._unfolded: set[str] = set()  # crates whose first extras (names) still wait
        self._stop = threading.Event()
        self.threads: list[threading.Thread] = []

    # ---- files -------------------------------------------------------------------------

    def dir(self, job_id: str) -> Path:
        return self.store.dir(job_id) / "live"

    def _stills(self, job_id: str) -> list[dict]:
        f = self.dir(job_id) / "stills.jsonl"
        if not f.exists():
            return []
        out = []
        for line in f.read_text().splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return out

    def _state(self, job_id: str) -> dict:
        f = self.dir(job_id) / "state.json"
        try:
            return json.loads(f.read_text()) if f.exists() else {}
        except ValueError:
            return {}

    def _save_state(self, job_id: str, st: dict) -> None:
        f = self.dir(job_id) / "state.json"
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(st))
        tmp.replace(f)

    def _ranked(self, job_id: str) -> list[dict]:
        f = self.store.run_dir(job_id) / "ranked.json"
        try:
            return json.loads(f.read_text()) if f.exists() else []
        except ValueError:
            return []

    def _write_ranked(self, job_id: str, recs: list[dict]) -> None:
        f = self.store.run_dir(job_id) / "ranked.json"
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(recs, indent=1))
        tmp.replace(f)

    # ---- what the phone calls ----------------------------------------------------------

    def create(self, owner: str, kind: str = "lp") -> Job:
        job = self.store.create("live.mov", 0, owner, kind)
        self.store.update(job.id, status=STATUS, stage="Live", detail="")
        self.dir(job.id).mkdir(parents=True, exist_ok=True)
        self.store.run_dir(job.id).mkdir(parents=True, exist_ok=True)
        self._write_ranked(job.id, [])
        return self.store.get(job.id)

    def add_still(self, job: Job, seq: int, t: float, sharp: float, jpeg: bytes,
                  text: list[str] | None = None) -> bool:
        """Keep one still (once per seq: the phone retries until it hears back). False
        when this seq was already here."""
        with self._lock:
            if any(s["seq"] == seq for s in self._stills(job.id)):
                return False
            name = crop_name(seq, t)
            run = self.store.run_dir(job.id)
            run.mkdir(parents=True, exist_ok=True)
            tmp = run / (name + ".part")
            tmp.write_bytes(jpeg)
            tmp.replace(run / name)
            line = {"seq": seq, "crop": name, "t": round(t, 2), "sharpness": round(sharp, 1),
                    "at": round(time.time(), 2), "text": (text or [])[:40]}
            with (self.dir(job.id) / "stills.jsonl").open("a") as f:
                f.write(json.dumps(line) + "\n")
        self._wake.set()
        return True

    def end(self, job: Job, seconds: float | None, stills: int | None = None) -> None:
        """The phone stopped filming. `stills`: how many it will send in all; the crate
        closes once that many are here and named (or after [live] close_minutes quiet)."""
        (self.dir(job.id) / "ended").write_text(json.dumps({"seconds": seconds,
                                                            "stills": stills,
                                                            "at": time.time()}))
        fresh = self.store.get(job.id) or job
        if seconds and not fresh.seconds:  # the video's own length wins when it came first
            self.store.update(job.id, seconds=float(seconds))
        self._wake.set()

    def ended(self, job_id: str) -> bool:
        return (self.dir(job_id) / "ended").exists()

    def complete(self, job_id: str) -> bool:
        """Ended, and every still the phone said it would send is here."""
        f = self.dir(job_id) / "ended"
        if not f.exists():
            return False
        try:
            expect = json.loads(f.read_text()).get("stills")
        except ValueError:
            expect = None
        return not expect or len(self._stills(job_id)) >= int(expect)

    def counts(self, job_id: str) -> tuple[int, int]:
        """(stills received, stills still waiting to be named)."""
        with self._lock:
            stills = self._stills(job_id)
            done = set(self._state(job_id).get("done", []))
        return len(stills), sum(1 for s in stills if s["seq"] not in done)

    def named(self, job_id: str) -> list[dict]:
        """Records named in batches still being priced, newest first: the phone shows the
        name at once and the price when it comes. Not in ranked.json, no alerts."""
        with self._lock:
            held = set(self._inflight.get(job_id, set()))
            unpriced = self._state(job_id).get("unpriced", [])
            held.update(q for u in unpriced if "rough" not in u for q in u["seqs"])
            have = self._ranked(job_id)
            crops = {s["crop"] for s in self._stills(job_id) if s["seq"] in held}
        out = []
        dirs = sorted(self.dir(job_id).glob("b[0-9]*"))
        wait = {f"b{u['batch']:04d}" for u in unpriced if "rough" not in u}
        for d in [d for d in dirs[:-2 * len(self.runners)] if d.name in wait] + dirs[
                -2 * len(self.runners):]:
            f = next((d / n for n in ("predictions_vlm.json", "predictions_ocr.json")
                      if (d / n).exists()), None)
            try:
                preds = json.loads(f.read_text()) if f else []
            except (OSError, ValueError):
                continue
            for e in preds:
                kind = "master" if e.get("master_id") else "release"
                rid = e.get("master_id") or e.get("release_id")
                if e.get("crop") not in crops or not rid or not e.get("title"):
                    continue
                if any((h.get("kind"), str(h.get("id"))) == (kind, str(rid))
                       and abs((h.get("t") or 0) - (e.get("t") or 0)) <= self.same_seconds
                       for h in have + out):
                    continue
                out.append({"t": e.get("t"), "artist": e.get("artist"), "title": e["title"],
                            "kind": kind, "id": str(rid), "crop": e["crop"]})
        return sorted(out, key=lambda r: -(r["t"] or 0))

    def failures(self, job_id: str) -> dict:
        """What went wrong naming a crate: failed batch tries, stills given up, the last error."""
        with self._lock:
            st = self._state(job_id)
        errors = st.get("errors", [])
        return {"batches": len(errors), "stills": int(st.get("failed", 0)),
                "last": errors[-1] if errors else ""}

    # ---- the background thread ---------------------------------------------------------

    def jobs(self) -> list[Job]:
        with self.store._lock:
            rows = self.store.db.execute("select * from jobs where status = ? "
                                         "order by created", (STATUS,)).fetchall()
        return [Job(*r) for r in rows]

    def busy(self) -> bool:
        """Stills waiting for a name or a price anywhere: the video worker and the closed
        crates' extras hold back meanwhile (one Discogs allowance for all)."""
        return any(self.counts(j.id)[1] or self._state(j.id).get("unpriced")
                   for j in self.jobs())

    def filming(self) -> bool:
        """A crate is being filmed (not ended), or a still waits for a name or a price: a
        closed crate's next extras step waits (2026-12-19: a cover check started in a gap
        between stills ran for minutes beside the next crate's first prices)."""
        return any(not self.ended(j.id) for j in self.jobs()) or self.busy()

    def step(self, runner: BatchRunner | None = None) -> bool:
        """Name one batch of one live crate, or close a crate that is over. False when
        there was nothing to do. Several workers may call this at once: each takes stills
        no other worker holds."""
        runner = runner or self.runners[0]
        later: list[tuple[Job, list[dict]]] = []
        for job in self.jobs():
            with self._lock:
                st = self._state(job.id)
                done = set(st.get("done", []))
                held = self._inflight.setdefault(job.id, set())
                todo = [s for s in self._stills(job.id)
                        if s["seq"] not in done and s["seq"] not in held][: self.batch_max]
                spares = [s for s in self.spares.all(job.id) if s["seq"] not in done
                          and s["seq"] not in held] if not todo else []
                if spares:
                    later.append((job, spares))
                closing = (not todo and not held and not spares and not st.get("unpriced")
                           and not any(x[0] == job.id for x in self._to_look)
                           and job.id not in self._looking
                           and not self._closed(job.id))
                if todo:
                    held.update(s["seq"] for s in todo)
                    n = max(int(st.get("batches", 0)), self._numbered.get(job.id, 0)) + 1
                    self._numbered[job.id] = n
                elif closing:
                    self._inflight.pop(job.id, None)
                    held = None
            if todo:
                try:
                    self._batch(job, todo, n, runner)
                finally:
                    with self._lock:
                        self._inflight.get(job.id, set()).difference_update(
                            s["seq"] for s in todo)
                return True
            if closing and (self.complete(job.id) or self._quiet(job, st)) \
                    and not job.deleted_at and not self.spares.waiting(job.id):
                with self._lock:  # one worker closes it
                    if self._closed(job.id) or self._inflight.get(job.id):
                        continue
                    (self.dir(job.id) / "closing").touch()
                self._close(job)
                return True
        return self._second(later, runner)

    def _second(self, later: list[tuple[Job, list[dict]]], runner: BatchRunner) -> bool:
        """Read second pictures: only while no picture of any crate is being read, a few at a
        time, so the next record finds the other workers free. (2026-12-16: spares read beside
        first pictures cost those 2 to 4 seconds.)"""
        for job, spares in later:
            with self._lock:
                if any(self._inflight.values()) or self._first_unpriced():
                    return False  # 2026-12-19: spares never ahead of a first picture's price
                done = set(self._state(job.id).get("done", []))
                todo = [s for s in spares if s["seq"] not in done][: self.spares.batch]
                if not todo:
                    continue
                self._inflight.setdefault(job.id, set()).update(s["seq"] for s in todo)
                n = max(int(self._state(job.id).get("batches", 0)), self._numbered.get(job.id, 0)) + 1
                self._numbered[job.id] = n
            try:
                self._batch(job, todo, n, runner)
            finally:
                with self._lock:
                    self._inflight.get(job.id, set()).difference_update(s["seq"] for s in todo)
            return True
        return False

    def _first_unpriced(self) -> bool:
        """A batch of first pictures (not spares) waits for a price in any crate."""
        return any(any(s < ALT for s in u.get("seqs", [])) for j in self.jobs()
                   for u in self._state(j.id).get("unpriced", []))

    def price_step(self, runner: BatchRunner) -> bool:
        """Price one named batch, the crate being filmed first. False when none waits.

        With [live] rough_first every batch gets a quick price first (one request a record)
        and only then the full one, batches that may hold a find ahead of the rest: Discogs'
        60 requests a minute are fewer than the full prices of a crate filmed at full speed."""
        quick = getattr(runner, "rough", None) if self.rough_first else None
        with self._lock:
            jobs = sorted(self.jobs(), key=lambda j: (self.ended(j.id), j.created))
            waits = [(job, u) for job in jobs for u in self._state(job.id).get("unpriced", [])
                     if (job.id, u["batch"]) not in self._pricing]
            if quick:  # sorted() is stable: the order above holds within each kind
                waits.sort(key=lambda w: ("rough" in w[1], (w[1].get("rough") or 0) < self.hope,
                                          (w[1].get("rough") or 0) < self.near))
            # second pictures last of all, quick prices included: they only ever settle a row
            # already listed (replay 2026-12-19: priced beside first pictures, the slowest
            # tenth of first prices went from 124 s to 241 s)
            waits.sort(key=lambda w: all(s >= ALT for s in w[1].get("seqs", [])))
            # a crate filmed out: its unsure rows are looked at once every first picture has
            # its quick price (with no quick prices: once no first picture waits at all),
            # ahead of full prices and spares, so the phone has them in the minute after
            look = any(self.ended(j) for j, _n, _c in self._to_look) and not any(
                any(s < ALT for s in w[1].get("seqs", [])) and (not quick or "rough" not in w[1])
                for w in waits)
            if waits and not look:
                self._pricing.add((waits[0][0].id, waits[0][1]["batch"]))
        if look:  # outside the lock: it takes the lock itself
            return self._look_later(runner)  # before the spares, after first prices
        for job, u in waits[:1]:
            n, bdir = u["batch"], self.dir(job.id) / f"b{u['batch']:04d}"
            todo = [s for s in [*self._stills(job.id), *self.spares.all(job.id)]
                    if s["seq"] in set(u["seqs"])]
            t0 = time.time()
            try:
                if quick and "rough" not in u:
                    self._roughly(job, todo, n, quick, bdir)
                    return True
                hoped = {r.get("crop") for r in self._ranked(job.id)
                         if r.get("provisional") == "look"}
                try:
                    got = runner(job, bdir)
                    got = self._looked(job, bdir, runner, got, hoped)
                except Exception as e:  # noqa: BLE001 - one bad batch never stops the crate
                    print(f"ERROR live {job.id} batch b{n:04d} not priced: {e}", flush=True)
                    with self._lock:
                        tried = self._failed(job, todo, n, e)
                    if tried <= self.retries:
                        self._stop.wait(1.0)
                        return True
                    got = self._unpriced_rows(bdir)  # named all the same: listed, no price
                    if not got:
                        return True
                self._named(job, todo, n, got, t0, bdir)
                if self.look_unsure and getattr(runner, "check", None) and "of" not in todo[0]:
                    crops = [r["crop"] for r in got if r.get("check") and r.get("crop")
                             and not r.get("cover_ok")]
                    if crops:
                        with self._lock:
                            self._to_look.append((job.id, n, crops))
            finally:
                with self._lock:
                    self._pricing.discard((job.id, n))
                self._wake.set()  # it may have been the last one: the crate can close
            return True
        return False

    def _look_later(self, runner: BatchRunner) -> bool:
        """One batch's unsure rows: cover compared, note read (the closed crate does it again
        for every row), the batch's rows replaced by what the check gives."""
        with self._lock:
            live = {j.id: j for j in self.jobs()}
            self._to_look = [x for x in self._to_look if x[0] in live]  # closed: its own checks
            due = [x for x in self._to_look if self.ended(x[0])]
            if not due:
                return False
            jid, n, crops = due[0]
            self._to_look.remove(due[0])
            self._looking.append(jid)
        try:
            return self._look(live[jid], n, crops, runner)
        finally:
            with self._lock:
                self._looking.remove(jid)
            self._wake.set()  # the crate may close now

    def _look(self, job: Job, n: int, crops: list[str], runner: BatchRunner) -> bool:
        jid, bdir = job.id, self.dir(job.id) / f"b{n:04d}"
        try:
            got = runner.check(job, bdir, crops)
        except Exception as e:  # noqa: BLE001 - the closed crate's own checks come later
            print(f"live {jid} b{n:04d}: unsure not looked at: {e}", flush=True)
            return True
        if not got:
            return True
        with self._lock:
            mine = {r.get("crop") for r in got}
            have = [r for r in self._ranked(jid) if r.get("crop") not in mine]
            recs, _ = merge(have, got, self.same_seconds)
            self._write_ranked(jid, recs)
        print(f"live {jid} b{n:04d}: {len(crops)} unsure looked at, "
              f"{sum(1 for r in got if r.get('crop') in crops and not r.get('check'))} settled",
              flush=True)
        return True

    def _roughly(self, job: Job, todo: list[dict], n: int, quick, bdir: Path) -> None:
        """A batch's quick prices go on the list marked provisional: shown, never a find nor
        an alert. A quick price that would make a find is not shown, only that it is being
        looked at: most come down (2026-12-16: $74.74 was $0.99 a minute later). A try that
        fails leaves the batch to its full price."""
        try:
            got = [{**r, "provisional": "look" if (r.get("value") or 0) >= self.hope else "quick"}
                   for r in quick(job, bdir)]
        except Exception as e:  # noqa: BLE001
            print(f"live {job.id} b{n:04d}: no quick price: {e}", flush=True)
            got = []
        with self._lock:
            self._add_usage(job.id, bdir, again=True)
            have, new = self._ranked(job.id), got
            if "of" in todo[0]:
                have, new = self.spares.swap(job.id, todo, got, have)
            if new:
                self._write_ranked(job.id, merge(have, new, self.same_seconds)[0])
            st = self._state(job.id)
            for u in st.get("unpriced", []):
                if u["batch"] == n:
                    u["rough"] = max([0.0, *(self.hope if r.get("quest") else
                                            float(r.get("value") or 0) for r in got)])
                    u["rough_at"] = round(time.time(), 2)
            self._save_state(job.id, st)
        self._to_price.set()

    def _looked(self, job: Job, bdir: Path, runner, got: list[dict],
                hoped: set[str] = frozenset()) -> list[dict]:
        """[live] check_first: a record that may be a find has its cover compared and its
        shop's note read before it goes on the list, not when the crate is long closed. So has
        an unsure one whose quick price was high (`hoped`): its album has a dear pressing."""
        look = getattr(runner, "check", None) if self.check_first else None
        crops = [r["crop"] for r in got if r.get("crop")
                 and (r.get("check") or not r.get("store_price"))
                 and (r.get("quest") or r.get("flip") or r.get("check_pressing")
                      or (r.get("value") or 0) >= self.hope
                      or r.get("check") and r["crop"] in hoped)]
        if not look or not crops:
            return got
        try:
            return look(job, bdir, crops) or got
        except Exception as e:  # noqa: BLE001 - the closed crate's own checks come later
            print(f"live {job.id} {bdir.name}: not checked yet: {e}", flush=True)
            return got

    def _unpriced_rows(self, bdir: Path) -> list[dict]:
        """The names of a batch whose pricing kept failing, as rows without a price."""
        from crategoblin.identify.ruled import NAMES
        from crategoblin.price import rank

        f = next((bdir / n for n in NAMES if (bdir / n).exists()), None)
        if f is None:
            return []
        ccfg = self.confidence
        rows = rank.records(json.loads(f.read_text()), ccfg)
        for p in rows:
            p.check = bool(ccfg) and p.conf < ccfg["min"]
        return [dict(p.__dict__) for p in rows]

    def _closed(self, job_id: str) -> bool:
        return (self.dir(job_id) / "closing").exists()

    def _quiet(self, job: Job, st: dict) -> bool:
        """No still for [live] close_minutes (the app was closed mid-crate): it is over."""
        last = max([job.created] + [t.get("named_at", 0) for t in st.get("timing", [])]
                   + [s.get("at", 0) for s in self._stills(job.id)[-1:]])
        return time.time() - last > 60 * float(self.cfg.get("close_minutes", 30))

    def _batch(self, job: Job, todo: list[dict], n: int, runner: BatchRunner) -> None:
        bdir = self.dir(job.id) / f"b{n:04d}"
        if bdir.exists():
            shutil.rmtree(bdir)
        bdir.mkdir(parents=True)
        run = self.store.run_dir(job.id)
        preds = []
        for s in todo:
            src = (self.dir(job.id) if "of" in s else run) / s["crop"]
            try:
                os.link(src, bdir / s["crop"])
            except OSError:
                shutil.copy(src, bdir / s["crop"])
            preds.append({"t": s["t"], "t_start": s["t"], "t_end": s["t"],
                          "sharpness": s.get("sharpness", 0.0), "crop": s["crop"]})
        (bdir / "predictions.json").write_text(json.dumps(preds, indent=1))
        t0 = time.time()
        try:
            got = runner(job, bdir)
            spare = "of" in todo[0]
            if spare and not self.spares.named(job, todo, bdir) and (self.pricers or not got):
                with self._lock:  # nothing in it for a name: no price to ask for
                    st = self._state(job.id)
                    st["done"] = sorted(set(st.get("done", [])) | {s["seq"] for s in todo})
                    st["batches"] = max(int(st.get("batches", 0)), n)
                    self._save_state(job.id, st)
                return
            if self.pricers:
                with self._lock:
                    st = self._state(job.id)
                    st["done"] = sorted(set(st.get("done", [])) | {s["seq"] for s in todo})
                    st["batches"] = max(int(st.get("batches", 0)), n)
                    st.setdefault("unpriced", []).append(
                        {"batch": n, "seqs": [s["seq"] for s in todo],
                         "read_at": round(time.time(), 2)})
                    self._save_state(job.id, st)
                print(f"live {job.id} b{n:04d}: {len(todo)} stills read in "
                      f"{time.time() - t0:.1f}s", flush=True)
                self._to_price.set()
                return
        except Exception as e:  # noqa: BLE001 - one bad batch never stops the crate
            with self._lock:
                self._failed(job, todo, n, e)
                tried = len(self._state(job.id).get("errors", []))
            # loud in the journal (ERROR, with the count so far) and on the crate's chip
            print(f"ERROR live {job.id} batch b{n:04d} failed ({tried} so far): {e}",
                  flush=True)
            self.store.update(job.id, detail=f"{tried} batch{'es' if tried > 1 else ''} failed"
                              " - retrying")
            return
        self._named(job, todo, n, got, t0, bdir)

    def _failed(self, job: Job, todo: list[dict], n: int, e: Exception) -> int:
        """Under the lock: count the try; past [live] retries the stills are given up."""
        st = self._state(job.id)
        tries = st.setdefault("tries", {})
        key = ",".join(str(s["seq"]) for s in todo)
        tries[key] = tries.get(key, 0) + 1
        st["batches"] = max(int(st.get("batches", 0)), n)
        st.setdefault("errors", []).append(f"b{n:04d}: {str(e)[:200]}")
        if tries[key] > self.retries:  # give up on these stills; they stay on disk
            st["done"] = sorted(set(st.get("done", [])) | {s["seq"] for s in todo})
            st["failed"] = st.get("failed", 0) + sum(s["seq"] < ALT for s in todo)
            st["unpriced"] = [u for u in st.get("unpriced", []) if u["batch"] != n]
        self._save_state(job.id, st)
        return tries[key]

    def _named(self, job: Job, todo: list[dict], n: int, got: list[dict], t0: float,
               bdir: Path) -> None:
        with self._lock:
            self._add_usage(job.id, bdir)
            mine = {s["crop"] for s in todo}  # their quick prices make room
            have = [r for r in self._ranked(job.id)
                    if not (r.get("provisional") and r.get("crop") in mine)]
            if "of" in todo[0]:
                have, got = self.spares.swap(job.id, todo, got, have)
            else:
                got = self.spares.settled(self._ranked(job.id), got)
            recs, added = merge(have, got, self.same_seconds)
            self._write_ranked(job.id, recs)
            st = self._state(job.id)
            st["done"] = sorted(set(st.get("done", [])) | {s["seq"] for s in todo})
            st["batches"] = max(int(st.get("batches", 0)), n)
            read = next((u["read_at"] for u in st.get("unpriced", []) if u["batch"] == n), None)
            st["unpriced"] = [u for u in st.get("unpriced", []) if u["batch"] != n]
            st.setdefault("timing", []).append(
                {"batch": n, **({"read_at": read} if read else {}), "stills": len(todo), "seconds": round(time.time() - t0, 2),
                 "first_arrived": min(s.get("at", t0) for s in todo), "named_at": time.time()})
            self._save_state(job.id, st)
        waiting = self.counts(job.id)[1]
        lost = self.failures(job.id)["stills"]
        self.store.update(job.id, detail=f"{len(recs)} records, {waiting} waiting"
                          + (f", {lost} pictures could not be read" if lost else ""))
        print(f"live {job.id} b{n:04d}: {len(todo)} stills in {time.time() - t0:.1f}s, "
              f"{len(added)} new records", flush=True)
        if added and self.on_find:
            try:
                self.on_find(self.store.get(job.id) or job, added)
            except Exception as e:  # noqa: BLE001 - an alert never stops naming
                print(f"live alert for {job.id} not sent: {e}", flush=True)

    def _add_usage(self, job_id: str, bdir: Path, again: bool = False) -> None:
        """A batch's Discogs requests count toward its crate (accounts.usage). `again`: the
        batch is priced once more, so what is counted here is not counted then."""
        try:
            got = int(json.loads((bdir / "usage.json").read_text()).get("discogs_requests", 0))
        except (OSError, ValueError, AttributeError):
            return
        if again:
            (bdir / "usage.json").unlink(missing_ok=True)
        f = self.store.run_dir(job_id) / "usage.json"
        try:
            used = json.loads(f.read_text())
        except (OSError, ValueError):
            used = {}
        used["discogs_requests"] = int(used.get("discogs_requests", 0)) + got
        f.write_text(json.dumps(used))

    def _close(self, job: Job) -> None:
        """Every still is named and the phone has stopped: the crate is done. If its video
        arrived meanwhile, it goes on to the full run."""
        fresh = self.store.get(job.id) or job
        with self._lock:  # a batch given up keeps its quick price, as a price like any other
            recs = self._ranked(job.id)
            if sum(bool(r.pop("provisional", None)) for r in recs):
                self._write_ranked(job.id, recs)
        st = self._state(job.id)
        fields = {"status": "done", "stage": "Done", "detail": "", "finished": time.time(),
                  "error": (f"{st['failed']} pictures could not be read"
                            if st.get("failed") else "")}
        if fresh.rerun == "full":  # the whole video is here: run it now
            fields.update(status="queued")
        self.store.update(job.id, **fields)
        job = self.store.get(job.id) or job
        if self.on_end:
            try:
                self.on_end(job)
            except Exception as e:  # noqa: BLE001
                print(f"live end for {job.id}: {e}", flush=True)
        if self.after and job.status == "done":
            (self.dir(job.id) / "extras_due").touch()
            self._start_after(job)

    def _start_after(self, job: Job) -> None:
        if getattr(self.after, "first", None):
            self._unfolded.add(job.id)
        threading.Thread(target=self._after, args=(job,), daemon=True,
                         name="cg-live-after").start()

    def _after(self, job: Job) -> None:
        """A closed crate's extras, once no live crate waits for a name or a price: they ask
        Discogs about 200 times a crate, from the same allowance."""
        while self.busy():
            if self._stop.wait(5.0):
                return  # still due: the next start picks it up
        first, rest = getattr(self.after, "first", None), getattr(self.after, "rest", self.after)
        if first:  # every crate's names before any crate's cover checks (8 minutes a crate)
            with self._extras:
                if self._stop.is_set():
                    return
                try:
                    first(job)
                finally:
                    self._unfolded.discard(job.id)
            while self._unfolded:
                if self._stop.wait(1.0):
                    return
        with self._extras:  # one crate's at a time
            if self._stop.is_set():
                return
            rest(job)
            (self.dir(job.id) / "extras_due").unlink(missing_ok=True)

    def start(self) -> None:
        if self.after:  # cut off by a restart
            for f in sorted(self.store.root.glob("jobs/*/live/extras_due")):
                job = self.store.get(f.parent.parent.name)
                if job and job.status == "done" and not job.deleted_at:
                    self._start_after(job)
        self.threads = [threading.Thread(target=self._loop, args=(r,), daemon=True,
                                         name=f"cg-live-{i}")
                        for i, r in enumerate(self.runners)] + [
            threading.Thread(target=self._price_loop, args=(r,), daemon=True,
                             name=f"cg-live-price-{i}") for i, r in enumerate(self.pricers)]
        for t in self.threads:
            t.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._to_price.set()
        for r in [*self.runners, *self.pricers]:
            stop = getattr(r, "stop", None)
            if stop:
                stop()

    def poke(self) -> None:
        self._wake.set()

    def _loop(self, runner: BatchRunner) -> None:
        while not self._stop.is_set():
            try:
                busy = self.step(runner)
            except Exception as e:  # noqa: BLE001 - the loop must outlive any one crate
                print(f"live loop: {e}", flush=True)
                busy = False
            if not busy:
                self._wake.wait(1.0)
                self._wake.clear()


    def _price_loop(self, runner: BatchRunner) -> None:
        while not self._stop.is_set():
            try:
                busy = self.price_step(runner)
            except Exception as e:  # noqa: BLE001 - the loop must outlive any one crate
                print(f"live price loop: {e}", flush=True)
                busy = False
            if not busy:
                self._to_price.wait(1.0)
                self._to_price.clear()


def extras(store: Store) -> Callable[[Job], None]:
    """After a live crate closes: the closer look at the shop's stickers, then keeper scores
    and catalog cover art, as for a video."""
    from crategoblin.web.worker import job_env

    def steps(job: Job, names: list[str]) -> None:
        for step in names:
            busy = getattr(run, "busy", None)
            while busy and busy():  # a crate being filmed comes first, between every step
                time.sleep(5.0)
            subprocess.run([sys.executable, "-m", "crategoblin.cli", step,
                            str(store.run_dir(job.id))], env=job_env(job),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)

    def first(job: Job) -> None:  # half a minute: the dividers, and names for rows without
        steps(job, ["bins"] if getattr(job, "kind", "lp") == "45" else ["bins", "behind"])

    def rest(job: Job) -> None:
        labels = (["labelprint", "labelcheck", "onlabel"]
                  if getattr(job, "kind", "lp") == "45" else ["copies", "untitled"])
        steps(job, ["covercheck", "storenotes", *labels, "likely", "keepers", "variants", "art"])

    def run(job: Job) -> None:
        first(job)
        rest(job)
    run.first, run.rest = first, rest
    return run
