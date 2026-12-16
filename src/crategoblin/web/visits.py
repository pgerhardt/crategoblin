"""Store visits and the crates filmed in them.

A visit is one trip to one store: started on the phone (with the store's name), or made
up afterwards for videos sent outside a visit (one per day). A crate is one job in a
visit. Crate numbers are not stored: Crate 1 is the first one filmed, so a late or
repeated upload never leaves a gap or a double. Kept in their own tables in jobs.db, so
code that only knows the jobs table keeps working against the same file.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from crategoblin.identify import bins
from crategoblin.web.store import Job, Store

SCHEMA = """
create table if not exists visits (
  id text primary key,
  owner text not null,
  name text not null default '',   -- the store, as found nearby or typed
  lat real, lon real,              -- where it started (phone or first video)
  started real not null,           -- epoch seconds
  ended real,
  day text not null default ''     -- made up for loose videos: their filming day
);
create table if not exists crates (
  job text primary key,
  visit text not null,
  label text not null default ''   -- the person's own name for it, e.g. "Jazz bin"
);
"""

# jobs that are not crates of their own: a repeat upload, or a clip too short to be one
# (marked 'short' on arrival; older ones by their length)
HIDDEN = ("j.same_as != '' or j.status = 'short' or (j.seconds is not null and "
          "j.seconds < {min_clip})")
SHORT = "j.same_as = '' and (j.status = 'short' or (j.seconds is not null and j.seconds < {min_clip}))"


@dataclass
class Visit:
    id: str
    owner: str
    name: str
    lat: float | None
    lon: float | None
    started: float
    ended: float | None
    day: str


@dataclass
class Crate:
    job: Job
    n: int          # 1 for the first filmed in its visit
    label: str


def wall(job: Job) -> float:
    """When a crate was filmed, as wall-clock time read as UTC (as `recorded` is); while
    the video is still uploading, when the upload started on this box's clock."""
    if job.recorded:
        return job.recorded
    return job.created + (datetime.fromtimestamp(job.created).astimezone().utcoffset()
                          .total_seconds())


def day_of(job: Job) -> str:
    return datetime.fromtimestamp(wall(job), UTC).strftime("%Y-%m-%d")


class Visits:
    def __init__(self, store: Store, min_clip: float = 5.0):
        self.s, self.min_clip = store, float(min_clip)
        self.hide = HIDDEN.format(min_clip=self.min_clip)
        self.short = SHORT.format(min_clip=self.min_clip)
        self.db, self._lock = store.db, store._lock
        with self._lock:
            self.db.executescript(SCHEMA)
            if "deleted_at" not in {r[1] for r in self.db.execute("pragma table_info(visits)")}:
                self.db.execute("alter table visits add column deleted_at real")
            self.db.commit()

    # ---- visits ---------------------------------------------------------------------

    def start(self, owner: str, name: str = "", lat: float | None = None,
              lon: float | None = None) -> Visit:
        """A new visit; any visit of this person still open ends now."""
        vid, now = uuid.uuid4().hex[:12], time.time()
        with self._lock:
            self.db.execute("update visits set ended = ? where owner = ? and ended is null "
                            "and day = ''", (now, owner))
            self.db.execute("insert into visits (id, owner, name, lat, lon, started) "
                            "values (?, ?, ?, ?, ?, ?)", (vid, owner, name[:80], lat, lon, now))
            self.db.commit()
        return self.get(vid)

    def get(self, vid: str) -> Visit | None:
        with self._lock:
            row = self.db.execute("select id, owner, name, lat, lon, started, ended, day "
                                  "from visits where id = ? and deleted_at is null",
                                  (vid,)).fetchone()
        return Visit(*row) if row else None

    def open(self, owner: str, hours: float) -> Visit | None:
        """This person's visit under way: started on the phone, not ended, and not older
        than `hours` (a visit left open overnight is over)."""
        with self._lock:
            row = self.db.execute(
                "select id, owner, name, lat, lon, started, ended, day from visits "
                "where owner = ? and ended is null and day = '' and started > ? "
                "and deleted_at is null "
                "order by started desc limit 1", (owner, time.time() - hours * 3600)
            ).fetchone()
        return Visit(*row) if row else None

    def end(self, vid: str) -> None:
        """End it; one already over keeps the time it ended."""
        with self._lock:
            self.db.execute("update visits set ended = ? where id = ? and ended is null",
                            (time.time(), vid))
            self.db.commit()

    def reopen(self, vid: str) -> None:
        """Undo an End visit, unless this person has started another since."""
        with self._lock:
            self.db.execute("update visits set ended = null where id = ? and day = '' and not "
                            "exists (select 1 from visits o where o.owner = visits.owner and "
                            "o.ended is null and o.day = '' and o.deleted_at is null)", (vid,))
            self.db.commit()

    def rename(self, vid: str, name: str) -> None:
        self._set(vid, name=name.strip()[:80])

    def place(self, vid: str, name: str, lat: float, lon: float) -> None:
        """Name a visit after the store found where it was filmed, unless it has a name."""
        with self._lock:
            self.db.execute("update visits set name = ?, lat = coalesce(lat, ?), "
                            "lon = coalesce(lon, ?) where id = ? and name = ''",
                            (name[:80], lat, lon, vid))
            self.db.commit()

    def _set(self, vid: str, **fields) -> None:
        cols = ", ".join(f"{k} = ?" for k in fields)
        with self._lock:
            self.db.execute(f"update visits set {cols} where id = ?", (*fields.values(), vid))
            self.db.commit()

    def all(self, owner: str) -> list[Visit]:
        """This person's visits, latest first (loose videos are filed first)."""
        self.file_loose(owner)
        with self._lock:
            rows = self.db.execute(
                "select id, owner, name, lat, lon, started, ended, day from visits v "
                "where deleted_at is null and (owner = ? and exists (select 1 from crates c "
                "join jobs j on j.id = c.job where c.visit = v.id and j.deleted_at is null) "
                "or (owner = ? and day = '' and ended is null)) order by started desc",
                (owner, owner)).fetchall()
        return [Visit(*r) for r in rows]

    # ---- crates ---------------------------------------------------------------------

    def add(self, job_id: str, vid: str) -> None:
        with self._lock:
            self.db.execute("insert or ignore into crates (job, visit) values (?, ?)",
                            (job_id, vid))
            self.db.commit()

    def label(self, job_id: str, label: str) -> None:
        with self._lock:
            self.db.execute("update crates set label = ? where job = ?",
                            (label.strip()[:60], job_id))
            self.db.commit()

    def crates(self, vid: str) -> list[Crate]:
        """The visit's crates in filming order, numbered from 1."""
        with self._lock:
            rows = self.db.execute(
                f"select j.*, c.label from crates c join jobs j on j.id = c.job "
                f"where c.visit = ? and j.deleted_at is null and not ({self.hide})",
                (vid,)).fetchall()
        crates = sorted(((Job(*r[:-1]), r[-1]) for r in rows), key=lambda jl: wall(jl[0]))
        seen, kept = set(), []
        for job, label in crates:  # the same video sent again before repeats were caught
            same = job.sha256 or job.fingerprint
            if same and same in seen:
                continue
            seen.add(same)
            kept.append((job, label))
        crates = kept
        # a crate without a name of the person's own goes by the shop's divider ("Rock G-M")
        return [Crate(j, i + 1, label or bins.load(self.s.run_dir(j.id)))
                for i, (j, label) in enumerate(crates)]

    def hidden(self, vid: str) -> list[Job]:
        """Clips in this visit too short to be a crate."""
        with self._lock:
            rows = self.db.execute(
                "select j.* from crates c join jobs j on j.id = c.job where c.visit = ? "
                f"and j.deleted_at is null and {self.short} order by j.created",
                (vid,)).fetchall()
        return [Job(*r) for r in rows]

    def crate_of(self, job: Job) -> tuple[Visit, Crate] | None:
        """The visit a job belongs to and its place in it."""
        with self._lock:
            row = self.db.execute("select visit from crates where job = ?",
                                  (job.id,)).fetchone()
        if not row:
            return None
        visit = self.get(row[0])
        crate = next((c for c in self.crates(row[0]) if c.job.id == job.id), None)
        return (visit, crate) if visit and crate else None

    def file_loose(self, owner: str) -> int:
        """Put this person's videos sent outside a visit (before visits existed, or
        from another page) into one made-up visit per filming day."""
        with self._lock:
            rows = self.db.execute(
                "select * from jobs where owner = ? and same_as = '' and deleted_at is null "
                "and id not in (select job from crates)", (owner,)).fetchall()
        n = 0
        for job in (Job(*r) for r in rows):
            if job.status == "uploading":
                continue  # filed once its filming date is known
            d = day_of(job)
            with self._lock:
                row = self.db.execute("select id from visits where owner = ? and day = ?",
                                      (owner, d)).fetchone()
                if row:
                    vid = row[0]
                else:
                    vid = uuid.uuid4().hex[:12]
                    self.db.execute(
                        "insert into visits (id, owner, started, ended, day) "
                        "values (?, ?, ?, ?, ?)", (vid, owner, job.created, job.created, d))
                self.db.execute("update visits set started = min(started, ?) where id = ?",
                                (job.created, vid))
                self.db.execute("insert or ignore into crates (job, visit) values (?, ?)",
                                (job.id, vid))
                self.db.commit()
            n += 1
        return n

    # ---- deleting (soft: rows and files stay; `cg visits` lists and restores) -------

    def delete(self, vid: str) -> float:
        """Hide a visit and its crates everywhere. The jobs keep the same time as the
        visit, so restoring it brings back exactly these."""
        now = time.time()
        with self._lock:
            self.db.execute("update visits set deleted_at = ?, ended = coalesce(ended, ?) "
                            "where id = ?", (now, now, vid))
            self.db.execute("update jobs set deleted_at = ? where deleted_at is null and id in "
                            "(select job from crates where visit = ?)", (now, vid))
            self.db.commit()
        return now

    def restore(self, vid: str) -> bool:
        with self._lock:
            row = self.db.execute("select deleted_at from visits where id = ?",
                                  (vid,)).fetchone()
            if not row or row[0] is None:
                return False
            self.db.execute("update jobs set deleted_at = null where deleted_at = ? and id in "
                            "(select job from crates where visit = ?)", (row[0], vid))
            self.db.execute("update visits set deleted_at = null where id = ?", (vid,))
            self.db.commit()
        return True

    def deleted(self, owner: str = "") -> list[tuple[str, str, str, float, int]]:
        """(visit id, owner, name or day, deleted_at, crates) of deleted visits."""
        with self._lock:
            return self.db.execute(
                "select v.id, v.owner, coalesce(nullif(v.name, ''), v.day), v.deleted_at, "
                "(select count(*) from crates c where c.visit = v.id) from visits v "
                "where v.deleted_at is not null and (? = '' or v.owner = ?) "
                "order by v.deleted_at desc", (owner, owner)).fetchall()

    def finished_jobs(self, owner: str) -> list[tuple[Job, Visit, Crate]]:
        """Every finished crate of this person, with its visit and number."""
        out = []
        for v in self.all(owner):
            for c in self.crates(v.id):
                if c.job.status == "done":
                    out.append((c.job, v, c))
        return out
