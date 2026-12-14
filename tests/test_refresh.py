"""Nightly price refresh (price/refresh.py), offline."""
import json
import sqlite3

from crategoblin.price import refresh


class Fake:
    def __init__(self, stale):
        self.requests, self.stale, self.asked = 0, stale, []

    def cache_days(self, path):
        return 2.0

    def get(self, path, max_age_days=None):
        self.asked.append((path, max_age_days))
        if path in self.stale:
            self.requests += 1
        return {}


def crate(tmp_path, busy=""):
    jobs = tmp_path / "jobs"
    (jobs / "a" / "run").mkdir(parents=True)
    (jobs / "a" / "run" / "ranked.json").write_text(json.dumps([
        {"kind": "master", "id": "1", "common_ids": ["10", "11"], "pressing_ids": ["11"]},
        {"kind": "release", "id": "20"},
        {"kind": "master", "id": "3", "check": True, "common_ids": ["30"]}]))
    db = tmp_path / "jobs.db"
    c = sqlite3.connect(db)
    c.execute("create table jobs (status text, rerun text, deleted_at real)")
    c.execute("insert into jobs values ('done', '', null)")
    if busy:
        c.execute("insert into jobs values (?, '', null)", (busy,))
    c.commit()
    return jobs, db


def test_refreshes_what_goes_stale_tomorrow_within_the_budget(tmp_path):
    jobs, db = crate(tmp_path)
    assert refresh.paths(jobs, 60) == ["/masters/1", "/releases/10", "/releases/11",
                                       "/releases/20"]            # unsure names left out
    f = Fake({"/masters/1", "/releases/10", "/releases/11"})
    got = refresh.run(f, jobs, db, {"budget": 2, "ahead_days": 1.0})
    assert got["refreshed"] == 2 and got["requests"] == 2 and not got["skipped_busy"]
    assert f.asked[0] == ("/masters/1", 1.0)                       # 2-day answers older than 1


def test_nothing_while_the_app_is_busy(tmp_path):
    for status in ("uploading", "running", "live", "queued"):
        jobs, db = crate(tmp_path / status, busy=status)
        f = Fake(set())
        assert refresh.run(f, jobs, db, {})["skipped_busy"] and f.asked == []
