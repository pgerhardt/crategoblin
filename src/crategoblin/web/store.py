"""Jobs on disk: one SQLite table, one folder per job under [web].data_dir."""
from __future__ import annotations

import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

SCHEMA = """
create table if not exists jobs (
  id text primary key,
  name text not null,           -- the uploaded file's name
  size integer not null,        -- bytes expected
  received integer not null,    -- bytes uploaded so far
  status text not null,         -- uploading, queued, running, done, failed
  stage text not null default '',
  detail text not null default '',
  error text not null default '',
  usd real not null default 0,  -- Claude spend for this video
  created real not null,
  finished real,
  recorded real,                -- when the video was filmed (epoch seconds), if known
  seconds real,                 -- video length
  owner text not null default '' -- who uploaded it (Cloudflare Access email; '' locally)
)
"""
# everyone who has signed in through Cloudflare Access (for adopt_ownerless), and flags
PEOPLE = """
create table if not exists people (who text primary key, first_seen real not null);
create table if not exists flags (name text primary key, value text not null);
"""
# columns newer than the first jobs.db, added in this order
ADDED = {"recorded": "real", "seconds": "real", "owner": "text not null default ''"}


@dataclass
class Job:
    id: str
    name: str
    size: int
    received: int
    status: str
    stage: str
    detail: str
    error: str
    usd: float
    created: float
    finished: float | None
    recorded: float | None = None
    seconds: float | None = None
    owner: str = ""


class Store:
    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.db = sqlite3.connect(root / "jobs.db", check_same_thread=False)
        self.db.execute(SCHEMA)
        self.db.executescript(PEOPLE)
        have = {r[1] for r in self.db.execute("pragma table_info(jobs)")}
        for col, kind in ADDED.items():
            if col not in have:
                self.db.execute(f"alter table jobs add column {col} {kind}")
        self.db.commit()

    def dir(self, job_id: str) -> Path:
        return self.root / "jobs" / job_id

    def video(self, job: Job) -> Path:
        return self.dir(job.id) / ("video" + Path(job.name).suffix.lower()[:8])

    def run_dir(self, job_id: str) -> Path:
        return self.dir(job_id) / "run"

    def seen(self, who: str) -> None:
        """Note someone who signed in (once; for adopt_ownerless)."""
        if who:
            with self._lock:
                self.db.execute("insert or ignore into people (who, first_seen) values (?, ?)",
                                (who, time.time()))
                self.db.commit()

    def adopt_ownerless(self, who: str) -> int:
        """Give jobs with no owner (from before sign-in) to `who`, once, and only while
        `who` is the one person who has ever signed in. Returns how many were adopted."""
        if not who:
            return 0
        with self._lock:
            if self.db.execute("select 1 from flags where name = 'adopted'").fetchone():
                return 0
            people = [r[0] for r in self.db.execute("select who from people limit 2")]
            if people != [who]:
                return 0
            n = self.db.execute("update jobs set owner = ? where owner = ''", (who,)).rowcount
            self.db.execute("insert into flags (name, value) values ('adopted', ?)",
                            (str(n),))
            self.db.commit()
        return n

    def create(self, name: str, size: int, owner: str = "") -> Job:
        job_id = uuid.uuid4().hex[:12]
        self.dir(job_id).mkdir(parents=True)
        with self._lock:
            self.db.execute("insert into jobs (id, name, size, received, status, created, owner)"
                            " values (?, ?, ?, 0, 'uploading', ?, ?)",
                            (job_id, name, size, time.time(), owner))
            self.db.commit()
        return self.get(job_id)

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            row = self.db.execute("select * from jobs where id = ?", (job_id,)).fetchone()
        return Job(*row) if row else None

    def recent(self, owner: str, n: int = 20) -> list[Job]:
        """This person's latest jobs, never anyone else's."""
        with self._lock:
            rows = self.db.execute("select * from jobs where owner = ? "
                                   "order by created desc limit ?", (owner, n)).fetchall()
        return [Job(*r) for r in rows]

    def active(self, owner: str) -> int:
        """Jobs of this person still uploading, queued or running."""
        with self._lock:
            return self.db.execute(
                "select count(*) from jobs where owner = ? and status in "
                "('uploading', 'queued', 'running')", (owner,)).fetchone()[0]

    def update(self, job_id: str, **fields) -> None:
        cols = ", ".join(f"{k} = ?" for k in fields)
        with self._lock:
            self.db.execute(f"update jobs set {cols} where id = ?", (*fields.values(), job_id))
            self.db.commit()

    def next_queued(self) -> Job | None:
        with self._lock:
            row = self.db.execute("select * from jobs where status = 'queued' "
                                  "order by created limit 1").fetchone()
        return Job(*row) if row else None

    def requeue_interrupted(self) -> int:
        """Jobs left running by a restart go back in the queue (stages resume from disk)."""
        with self._lock:
            n = self.db.execute("update jobs set status = 'queued' where status = 'running'"
                                ).rowcount
            self.db.commit()
        return n
