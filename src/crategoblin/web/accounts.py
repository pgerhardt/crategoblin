"""Accounts: one per Cloudflare Access identity (groundwork for more than one person).

There is no password and no sign-up here. Online, Cloudflare Access is the only way in and
the email it signs is the account: the first request that carries a new one creates the
user row. Who may sign in at all is decided in Cloudflare (pmg adds people there).

Every row of data already names its owner by that identity: jobs, visits (and through
them crates), ratings and Review verdicts, alert settings and phone subscriptions. Pages
and files are looked up through the owner (job_or_404, the visit checks), so one person
never sees another's; /art (catalog covers) is shared, stills and results are not.

The LAN / Tailscale listener has no identity of its own. It acts as the box's LAN user:
the person who had the box alone when accounts were added (kept in flags as
'lan_user'), so it keeps working for pmg after anyone else signs in.

Identities are kept in jobs.db only: never in git, logs or reports.
"""
from __future__ import annotations

import json
import time
from datetime import UTC, datetime

SCHEMA = """
create table if not exists users (
  identity text primary key,       -- the email Cloudflare Access signs
  created real not null,
  last_seen real not null,
  discogs_user text not null default '',    -- linked Discogs username ('' = not linked)
  discogs_token text not null default '',   -- OAuth 1.0a access token and secret
  discogs_secret text not null default '',
  discogs_pending text not null default '', -- request token + secret while linking (json)
  discogs_at real                           -- when linked
);
"""


class Accounts:
    def __init__(self, store):
        self.store, self.db, self._lock = store, store.db, store._lock
        with self._lock:
            self.db.executescript(SCHEMA)
            self.db.commit()
        self.migrate()

    def migrate(self) -> int:
        """A user row for everyone who already owns something (people who signed in,
        owners of jobs and visits), and the LAN user while there is only one. Run on
        every start; adds only what is missing. Returns how many rows were added."""
        now = time.time()
        with self._lock:
            before = self.db.execute("select count(*) from users").fetchone()[0]
            self.db.execute("insert or ignore into users (identity, created, last_seen) "
                            "select who, first_seen, first_seen from people where who != ''")
            for table in ("jobs", "visits"):
                cols = {r[1] for r in self.db.execute(f"pragma table_info({table})")}
                if "owner" in cols:
                    self.db.execute(
                        "insert or ignore into users (identity, created, last_seen) "
                        f"select owner, ?, ? from {table} where owner != '' group by owner",
                        (now, now))
            self._first_is_lan()
            added = self.db.execute("select count(*) from users").fetchone()[0] - before
            self.db.commit()
        return added

    def signed_in(self, identity: str) -> None:
        """Access let `identity` in: its user row exists from now on."""
        if not identity:
            return
        now = time.time()
        with self._lock:
            self.db.execute("insert or ignore into users (identity, created, last_seen) "
                            "values (?, ?, ?)", (identity, now, now))
            self.db.execute("update users set last_seen = ? where identity = ?",
                            (now, identity))
            self._first_is_lan()
            self.db.commit()

    def _first_is_lan(self) -> None:
        """While there is exactly one user and no LAN user yet, that user is it (under
        the lock, before commit)."""
        users = [r[0] for r in self.db.execute("select identity from users limit 2")]
        if len(users) == 1 and not self.db.execute(
                "select 1 from flags where name = 'lan_user'").fetchone():
            self.db.execute("insert into flags (name, value) values ('lan_user', ?)",
                            (users[0],))

    def lan_user(self) -> str:
        """Who the LAN / Tailscale listener acts as ('' when nobody has signed in yet)."""
        with self._lock:
            row = self.db.execute("select value from flags where name = 'lan_user'").fetchone()
        return row[0] if row else ""

    def get(self, identity: str) -> dict:
        with self._lock:
            cur = self.db.execute("select * from users where identity = ?", (identity,))
            row = cur.fetchone()
            names = [d[0] for d in cur.description]
        return dict(zip(names, row, strict=True)) if row else {}

    # ---- Discogs link (OAuth 1.0a, web/discogs_link.py) -------------------------------

    def pending(self, identity: str, token: str = "", secret: str = "") -> dict:
        """Remember (or, with no token, read) the request token of a link under way."""
        with self._lock:
            if token:
                self.db.execute("update users set discogs_pending = ? where identity = ?",
                                (json.dumps({"token": token, "secret": secret,
                                             "at": time.time()}), identity))
                self.db.commit()
            row = self.db.execute("select discogs_pending from users where identity = ?",
                                  (identity,)).fetchone()
        try:
            return json.loads(row[0]) if row and row[0] else {}
        except ValueError:
            return {}

    def link(self, identity: str, username: str, token: str, secret: str) -> None:
        with self._lock:
            self.db.execute("update users set discogs_user = ?, discogs_token = ?, "
                            "discogs_secret = ?, discogs_pending = '', discogs_at = ? "
                            "where identity = ?", (username, token, secret, time.time(),
                                                   identity))
            self.db.commit()

    def unlink(self, identity: str) -> None:
        with self._lock:
            self.db.execute("update users set discogs_user = '', discogs_token = '', "
                            "discogs_secret = '', discogs_pending = '', discogs_at = null "
                            "where identity = ?", (identity,))
            self.db.commit()

    # ---- usage (groundwork for per-crate billing; nothing is charged) ------------------

    def usage(self, identity: str, month: str = "") -> dict:
        """This person's crates, records, Discogs lookups and Claude cost for a month
        ('YYYY-MM', default this one), counted from their finished jobs (each crate's
        run keeps its own counts: run/usage.json, claude cost in jobs.usd)."""
        month = month or datetime.now(UTC).strftime("%Y-%m")
        start = datetime.strptime(month, "%Y-%m").replace(tzinfo=UTC)
        end = start.replace(year=start.year + (start.month == 12),
                            month=start.month % 12 + 1)
        with self._lock:
            jobs = self.db.execute(
                "select id, usd from jobs where owner = ? and status = 'done' and same_as = '' "
                "and created >= ? and created < ?",
                (identity, start.timestamp(), end.timestamp())).fetchall()
        out = {"month": month, "crates": len(jobs), "records": 0, "discogs": 0,
               "claude_usd": 0.0}
        for jid, usd in jobs:
            out["claude_usd"] += float(usd or 0)
            run = self.store.run_dir(jid)
            try:
                out["records"] += len(json.loads((run / "ranked.json").read_text()))
            except (OSError, ValueError):
                pass
            try:
                out["discogs"] += int(json.loads((run / "usage.json").read_text())
                                      .get("discogs_requests", 0))
            except (OSError, ValueError):
                pass
        out["claude_usd"] = round(out["claude_usd"], 2)
        return out
