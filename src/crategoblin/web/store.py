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
  seconds real                  -- video length
)
"""
ADDED = {"recorded": "real", "seconds": "real"}  # columns newer than the first jobs.db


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


class Store:
    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.db = sqlite3.connect(root / "jobs.db", check_same_thread=False)
        self.db.execute(SCHEMA)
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

    def create(self, name: str, size: int) -> Job:
        job_id = uuid.uuid4().hex[:12]
        self.dir(job_id).mkdir(parents=True)
        with self._lock:
            self.db.execute("insert into jobs (id, name, size, received, status, created) "
                            "values (?, ?, ?, 0, 'uploading', ?)",
                            (job_id, name, size, time.time()))
            self.db.commit()
        return self.get(job_id)

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            row = self.db.execute("select * from jobs where id = ?", (job_id,)).fetchone()
        return Job(*row) if row else None

    def recent(self, n: int = 20) -> list[Job]:
        with self._lock:
            rows = self.db.execute("select * from jobs order by created desc limit ?",
                                   (n,)).fetchall()
        return [Job(*r) for r in rows]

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
