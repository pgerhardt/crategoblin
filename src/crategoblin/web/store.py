"""Jobs on disk: one SQLite table, one folder per job under [web].data_dir."""
from __future__ import annotations

import hashlib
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
# thumbs up / down on a record, kept for later review (see `cg ratings export`). A record
# is the job plus the moment of video (rkey); kind and id say which match was rated, and a
# re-run that names that moment differently leaves the rating marked stale.
RATINGS = """
create table if not exists ratings (
    owner text not null, job text not null, rkey text not null,
    verdict integer not null,            -- 1 good catch, -1 false positive, 2 hold (review)
    kind text not null, id text not null, t real not null,
    artist text, title text, value real, tier text, flip integer, checked integer,
    conf real, why text, method text, source text, crop text, still text,
    version text, at real not null, stale integer not null default 0,
    primary key (owner, job, rkey));
"""
# columns newer than the first jobs.db, added in this order
ADDED = {"recorded": "real", "seconds": "real", "owner": "text not null default ''",
         "fingerprint": "text not null default ''",  # quick check, see fingerprint()
         "sha256": "text not null default ''",       # the whole video's SHA-256
         "rerun": "text not null default ''",        # '', 'full' or 'prices' while redoing
         "same_as": "text not null default ''",      # a repeat upload: the job it repeats
         "kind": "text not null default 'lp'",       # 'lp', or '45' for a stack of singles
         "deleted_at": "real",  # set: deleted by its owner (kept on disk)
         "carried": "text not null default ''"}    # sent again: the job whose verdicts it took over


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
    fingerprint: str = ""
    sha256: str = ""
    rerun: str = ""
    same_as: str = ""
    kind: str = "lp"                 # "lp", or "45": a stack of 7-inch singles
    deleted_at: float | None = None  # deleted by its owner: hidden everywhere, kept on disk
    carried: str = ""                # sent again: the job whose verdicts it took over


EARLIER = "from the earlier upload"  # the origin of a verdict carried to a second upload


def fingerprint(path: Path, size: int, mb: float) -> str:
    """A quick stand-in for the whole-file hash, the same one upload.js computes before
    sending: the size, and the SHA-256 of the first, middle and last `mb` MB read one
    after another. Only a shortcut: a repeat is confirmed by the whole-file SHA-256."""
    n = min(size, int(mb * 1024 * 1024))
    h = hashlib.sha256()
    with path.open("rb") as f:
        for at in (0, (size - n) // 2, size - n):
            f.seek(at)
            h.update(f.read(n))
    return f"{size}:{h.hexdigest()}"


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


MARKS = """
create table if not exists marks (
  owner text not null, job text not null, rkey text not null, name text not null,
  value text not null, note text, kind text, id text, artist text, title text,
  at real not null, primary key (owner, job, rkey, name));
"""


class Store:
    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.db = sqlite3.connect(root / "jobs.db", check_same_thread=False)
        self.db.execute(SCHEMA)
        self.db.executescript(PEOPLE)
        self.db.executescript(RATINGS)
        rcols = {r[1] for r in self.db.execute("pragma table_info(ratings)")}
        if "priced_common" not in rcols:
            self.db.execute("alter table ratings add column priced_common integer")
        if "correction" not in rcols:  # the real name, given with "Incorrect" on Review
            self.db.execute("alter table ratings add column correction text")
        if "origin" not in rcols:  # where a verdict came from: '' tapped, or e.g. "pmg notes 2026-12-13"
            self.db.execute("alter table ratings add column origin text not null default ''")
        if "catno_fix" not in rcols:  # the right catalog number, when only that was wrong
            self.db.execute("alter table ratings add column catno_fix text")
        if "pick" not in rcols:  # Fix match: the Discogs entry picked ("r123" / "m123")
            self.db.execute("alter table ratings add column pick text")
        # per person, per record: a pressing ruling ("up" / "common") and a "missed
        # value" flag with an optional note (cg cases export)
        self.db.executescript(MARKS)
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

    def sole_person(self) -> str:
        """The one person who has ever signed in, or '' when none or several have."""
        with self._lock:
            people = [r[0] for r in self.db.execute("select who from people limit 2")]
        return people[0] if len(people) == 1 else ""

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

    def same_video(self, owner: str, fingerprint: str = "", sha256: str = "",
                   not_id: str = "", name: str = "", size: int = 0) -> Job | None:
        """This person's latest job for the same video that is finished or under way
        (a failed one does not count): by whole-file hash or, as shortcuts before
        uploading, by fingerprint, or by file name and exact size, of a job whose
        whole-file hash is known."""
        if sha256:
            where, args = "sha256 = ?", (sha256,)
        elif fingerprint:
            where, args = "fingerprint = ? and sha256 != ''", (fingerprint,)
        elif name and size:
            where, args = "name = ? and size = ? and sha256 != ''", (name, size)
        else:
            return None
        with self._lock:
            row = self.db.execute(
                f"select * from jobs where owner = ? and {where} and id != ? and same_as = ''"
                " and deleted_at is null and status in ('done', 'queued', 'running') order by "
                # sent more than once: the one this person ruled on most, else the latest
                "(select count(*) from ratings where job = jobs.id and stale = 0) desc, "
                "created desc limit 1",
                (owner, *args, not_id)).fetchone()
        return Job(*row) if row else None

    def backfill_hashes(self, mb: float) -> int:
        """Hashes for videos stored before repeats were caught (one pass, at start)."""
        with self._lock:
            rows = self.db.execute("select * from jobs where sha256 = '' and status in "
                                   "('done', 'queued', 'running', 'failed')").fetchall()
        n = 0
        for job in (Job(*r) for r in rows):
            video = self.video(job)
            if video.exists() and video.stat().st_size == job.size:
                self.update(job.id, fingerprint=fingerprint(video, job.size, mb),
                            sha256=sha256_of(video))
                n += 1
        return n

    def rate(self, owner: str, job: str, rkey: str, verdict: int, row: dict) -> None:
        """Set (1 / -1) or clear (0) this person's rating of one record."""
        with self._lock:
            if verdict == 0:
                self.db.execute("delete from ratings where owner = ? and job = ? and rkey = ?",
                                (owner, job, rkey))
            else:
                cols = ["owner", "job", "rkey", "verdict", "at", "stale", *row]
                self.db.execute(
                    f"insert or replace into ratings ({', '.join(cols)}) values "
                    f"({', '.join('?' * len(cols))})",
                    (owner, job, rkey, verdict, time.time(), 0, *row.values()))
            self.db.commit()

    def mark(self, owner: str, job: str, rkey: str, name: str, value: str | None,
             r: dict | None = None, note: str | None = None) -> None:
        """Set (or with value None clear) one of this person's marks on a record:
        name "pressing" ("up" / "common") or "missed" ("1", with a note)."""
        r = r or {}
        with self._lock:
            if value is None:
                self.db.execute("delete from marks where owner = ? and job = ? and rkey = ? "
                                "and name = ?", (owner, job, rkey, name))
            else:
                self.db.execute(
                    "insert or replace into marks values (?,?,?,?,?,?,?,?,?,?,?)",
                    (owner, job, rkey, name, value, note, r.get("kind"),
                     str(r.get("id") or ""), r.get("artist"), r.get("title"), time.time()))
            self.db.commit()

    def marks(self, owner: str, job: str, name: str) -> dict[str, dict]:
        """rkey -> {value, note, at} of this person's marks of one name on a job."""
        with self._lock:
            rows = self.db.execute("select rkey, value, note, at from marks where owner = ? "
                                   "and job = ? and name = ?", (owner, job, name)).fetchall()
        return {r[0]: {"value": r[1], "note": r[2], "at": r[3]} for r in rows}

    def all_marks(self, name: str, owner: str | None = None) -> list[dict]:
        """Every mark of one name (one person's, or everyone's), oldest first."""
        q = "select owner, job, rkey, value, note, kind, id, artist, title, at from marks " \
            "where name = ?" + (" and owner = ?" if owner else "") + " order by at"
        with self._lock:
            rows = self.db.execute(q, (name, owner) if owner else (name,)).fetchall()
        keys = ("owner", "job", "rkey", "value", "note", "kind", "id", "artist", "title", "at")
        return [dict(zip(keys, r)) for r in rows]

    def reviewed(self, owner: str, job: str) -> dict[str, dict]:
        """rkey -> {verdict, correction, kind, id, at, stale} for this person's verdicts."""
        with self._lock:
            rows = self.db.execute("select rkey, verdict, correction, kind, id, at, stale, "
                                   "catno_fix, pick "
                                   "from ratings where owner = ? and job = ?",
                                   (owner, job)).fetchall()
        return {r[0]: dict(zip(("verdict", "correction", "kind", "id", "at", "stale",
                                "catno_fix", "pick"), r[1:]))
                for r in rows}

    def ruled(self, job: str) -> set[str]:
        """The moments of a job's records the owner said something about: a verdict that
        still holds, a mark (discarded, same as, pressing, note), bought, or a favorite."""
        with self._lock:
            out = {r[0] for r in self.db.execute(
                "select rkey from ratings where job = ? and stale = 0", (job,)).fetchall()}
            have = {r[0] for r in self.db.execute(
                "select name from sqlite_master where type = 'table'").fetchall()}
            for t in {"marks", "bought", "favorites"} & have:
                out |= {r[0] for r in self.db.execute(
                    f"select rkey from {t} where job = ?", (job,)).fetchall()}
            return out

    def ratings(self, owner: str, job: str, current: dict[str, tuple[str, str]]) -> dict:
        """rkey -> verdict for this job's records as named now; a rating of a moment that
        is named differently now (a re-run changed the match) is marked stale."""
        with self._lock:
            rows = self.db.execute("select rkey, verdict, kind, id, stale from ratings "
                                   "where owner = ? and job = ?", (owner, job)).fetchall()
            out = {}
            for rkey, verdict, kind, id_, stale in rows:
                same = current.get(rkey) == (kind, id_)
                if same:
                    out[rkey] = verdict
                if stale != (not same):
                    self.db.execute("update ratings set stale = ? where owner = ? and job = ? "
                                    "and rkey = ?", (int(not same), owner, job, rkey))
            self.db.commit()
        return out

    def create(self, name: str, size: int, owner: str = "", kind: str = "lp") -> Job:
        job_id = uuid.uuid4().hex[:12]
        self.dir(job_id).mkdir(parents=True)
        kind = "45" if kind == "45" else "lp"
        with self._lock:
            self.db.execute("insert into jobs (id, name, size, received, status, created, owner,"
                            " kind) values (?, ?, ?, 0, 'uploading', ?, ?, ?)",
                            (job_id, name, size, time.time(), owner, kind))
            self.db.commit()
        return self.get(job_id)

    def carry(self, first: Job, again: Job) -> int:
        """Copy the owner's verdicts, fixes and marks on `first` to `again`, the same video
        sent a second time, when they said yes to that. Verdicts keep their moment and say
        where they came from (origin EARLIER). Returns how many verdicts were copied."""
        with self._lock:
            cols = [r[1] for r in self.db.execute("pragma table_info(ratings)")]
            put = [c for c in cols if c not in ("job", "origin")]
            n = self.db.execute(
                f"insert or ignore into ratings (job, origin, {', '.join(put)}) "
                f"select ?, ?, {', '.join(put)} from ratings where owner = ? and job = ? "
                "and stale = 0", (again.id, EARLIER, first.owner, first.id)).rowcount
            self.db.execute(
                "insert or ignore into marks select owner, ?, rkey, name, value, note, kind, id, "
                "artist, title, at from marks where owner = ? and job = ?",
                (again.id, first.owner, first.id))
            self.db.execute("update jobs set carried = ? where id = ?", (first.id, again.id))
            self.db.commit()
        return n

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            row = self.db.execute("select * from jobs where id = ?", (job_id,)).fetchone()
        return Job(*row) if row else None

    def recent(self, owner: str, n: int = 20) -> list[Job]:
        """This person's latest jobs, never anyone else's."""
        with self._lock:
            rows = self.db.execute("select * from jobs where owner = ? and same_as = '' "
                                   "and deleted_at is null order by created desc limit ?",
                                   (owner, n)).fetchall()
        return [Job(*r) for r in rows]

    def unfinished(self, owner: str, name: str, size: int) -> Job | None:
        """This person's upload of this clip that stopped part way, if any."""
        with self._lock:
            row = self.db.execute(
                "select * from jobs where owner = ? and name = ? and size = ? and "
                "status = 'uploading' and deleted_at is null order by created desc limit 1",
                (owner, name, size)).fetchone()
        return Job(*row) if row else None

    def active(self, owner: str) -> int:
        """Jobs of this person still uploading, queued or running."""
        with self._lock:
            return self.db.execute(
                "select count(*) from jobs where owner = ? and deleted_at is null and "
                "status in ('uploading', 'queued', 'running')", (owner,)).fetchone()[0]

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
