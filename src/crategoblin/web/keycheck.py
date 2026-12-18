"""pmg's answers in the answer keys must be what the app shows (pmg, 2026-12-18: some of their
Dec 15 chat answers had gone into eval/truth only, never into the app: "that seems a bit
careless huh?").

A chat answer goes in one way only, `cg rule` (cli.py): the app's own /rate and /mark, the
same as a tap in Review, marked with where it came from. The answer key follows the app.

This check reads every answer-key row whose notes say it is pmg's (a name, not an excluded
row) and looks at the rows the app shows in that span on each upload of that video:
- a row the app shows with that name, or one pmg joined to the record before or after it,
  or took out (Not a record), agrees;
- a row pmg marked Wrong without a name agrees too: the app no longer shows its name as fact;
- a span where no row agrees, but a row shows another name or none, is a mismatch;
- where the key names the pressing (release_id), the row that agrees shows that pressing: its
  own release, the one pmg picked (Fix match), or the one marked (Which pressing), or pmg
  gave its catalog number (Fix details) and it is the key's.
A record shown with the name just outside the key's span (within NEAR seconds) is shown. A
span with no row at all (a record the app never listed) is told apart, not a mismatch.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

from crategoblin.web import answers, verdicts

SKIP = {"the", "and", "a", "of", "in", "with", "his", "her", "orchestra", "band", "its", "on",
        "to", "vol", "volume", "lp"}
JOINED = ("repeat", "after", "none", "discard")
NEAR = 2.0  # seconds: where a key's span and the app's chosen still sit a little apart


def words(s: str | None) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (s or "").lower().replace("&", "and"))) - SKIP


def same(key: set[str], got: set[str]) -> bool:
    common = key & got
    return bool(common) and len(common) >= min(2, len(key), len(got))


def agrees(r: dict, key: set[str], marks: dict, said: dict) -> bool:
    k = verdicts.rkey(r)
    if marks.get(k) in JOINED or r.get("row_ruled"):
        return True
    d = said.get(k) or {}
    if d.get("verdict") == -1 and not (d.get("correction") or d.get("pick")):
        return True  # Wrong, no name: not shown as fact
    return same(key, words(r.get("title"))) or same(key, words(r.get("title")) | words(r.get("artist")))


def pressing(r: dict, marks: dict, said: dict) -> str:
    """The release a row shows: the one marked, picked, or its own; "" when none is."""
    k = verdicts.rkey(r)
    if marks.get(k):
        return str(marks[k])
    pick = str((said.get(k) or {}).get("pick") or "")
    if pick.startswith("r"):
        return pick[1:]
    return str(r.get("id")) if r.get("kind") == "release" else ""


def check(flow, truth: Path) -> tuple[int, list[str], list[str]]:
    """(pmg answers looked at, mismatches, spans with no row), one line each."""
    store = flow.store
    jobs: dict[str, list[tuple[str, str]]] = {}
    for jid, name, owner in store.db.execute(
            "select id, name, owner from jobs where deleted_at is null and status = 'done'"):
        jobs.setdefault(Path(name).stem, []).append((jid, owner))
    n, bad, gone = 0, [], []
    for f in sorted(truth.glob("*.csv")):
        keyed = [t for t in csv.DictReader(f.open()) if "pmg" in (t.get("notes") or "")
                 and t.get("exclude") != "x" and (t.get("artist") or t.get("title"))]
        for jid, owner in jobs.get(f.stem, []):
            job = store.get(jid)
            rows = [x["r"] for x in answers._rows(flow, owner, job, None, None)]
            marks = {k: m["value"] for k, m in store.marks(owner, jid, "row").items()}
            chose = {k: m["value"] for k, m in store.marks(owner, jid, "pressing").items()}
            said = store.reviewed(owner, jid)
            for t in keyed:
                n += 1
                a, b = float(t["t_start"]) - 0.05, float(t["t_end"]) + 0.05
                here = [r for r in rows if a <= float(r.get("t") or 0) <= b]
                where = f"{f.stem} {jid} {t['t_start']}-{t['t_end']} {t['artist']} - {t['title']}"
                key = words(t["title"]) | words(t.get("alt_title"))
                ok = [r for r in here if agrees(r, key, marks, said)]
                if not ok:  # the still the app chose may sit just outside the key's span
                    ok = [r for r in rows if a - NEAR <= float(r.get("t") or 0) <= b + NEAR
                          and same(key, words(r.get("title")))]
                if not here and not ok:
                    gone.append(where)
                    continue
                if not ok:
                    shown = "; ".join(f"{verdicts.rkey(r)} {r.get('artist') or ''} - "
                                      f"{r.get('title') or '(no name)'}" for r in here)
                    bad.append(f"{where} | app: {shown}")
                    continue
                want = (t.get("release_id") or "").strip()
                if "not pinned" in t["notes"] or any((said.get(verdicts.rkey(r)) or {}).get(
                        "verdict") == verdicts.HOLD for r in ok):
                    want = ""  # pmg left the pressing open (Hold, "not pinned")
                named = [r for r in ok if r.get("title") and not marks.get(verdicts.rkey(r))]
                fix = {re.sub(r"[^a-z0-9]", "", str((said.get(verdicts.rkey(r)) or {}).get(
                    "catno_fix") or "").lower()) for r in named} - {""}
                num = re.sub(r"[^a-z0-9]", "", (t.get("catno") or "").lower())
                if num and any(num in x for x in fix):
                    continue  # pmg's pressing given by its number (Fix details), as the key's
                if want and named and not any(pressing(r, chose, said) == want for r in named):
                    shown = "; ".join(f"{verdicts.rkey(r)} r{pressing(r, chose, said) or '?'}"
                                      for r in named)
                    bad.append(f"{where} | pressing r{want}, app: {shown}")
    return n, bad, gone


def run(cfg: dict, root: Path, tmp: Path) -> tuple[int, list[str], list[str]]:
    """The check on a read-only copy of the live answers (as scripts/smoke.py does)."""
    import sqlite3

    from crategoblin.web.app import create_app

    live = root / "data" / "web"
    tmp.mkdir(parents=True)
    src, dst = sqlite3.connect(f"file:{live / 'jobs.db'}?mode=ro", uri=True), \
        sqlite3.connect(tmp / "jobs.db")
    src.backup(dst)
    src.close()
    dst.close()
    for x in live.iterdir():
        if not x.name.startswith("jobs.db"):
            (tmp / x.name).symlink_to(x)
    app = create_app({**cfg, "web": {**cfg["web"], "data_dir": str(tmp)}}, root,
                     lambda *a: None, start_worker=False)
    return check(app.state.flow, root / "eval" / "truth")
