"""Questions 1 to 4 and 9 to 13 of 2026-12-16, applied in one tested step (docs/rollout-2026-12-16.md).

    rollout.py switch   --yes 1,2,3,9,11             config.toml of this checkout: those switches on
    rollout.py apply    --yes 1,3,4,9,10,11 --web W  back the lists up, then change them
    rollout.py look     --yes ... --web W --out F    what the pages show, and answers kept
    rollout.py compare  BEFORE AFTER                 two looks side by side
    rollout.py undo     --web W --backup DIR         every list back as it was

W is the app's folder (data/web) or a copy of it. Nothing paid can run: the key is blanked. A row
the owner answered is never touched. `apply` stops between crates when a live crate or an upload
starts; run it again to go on. jobs.db is backed up, never changed."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "src"))
SWITCHES = {1: ("cover_check", "enabled"), 2: ("web", "album_unread"),
            3: ("singles.label_check", "enabled"), 9: ("web", "divider_rows"),
            11: ("variants", "picture_disc"), 12: ("singles.label_print", "enabled")}
# question 10: the photo is another album or edition than the sure name (docs/unnamed-2026-12-16.md):
# crate, moment, the entry listed now, the one on the photo, points of its cover that agree
WRONG = [("518fe4b90597", 178.0, "master", "74510", "master", "74511", 125),
         ("9db7b4517ca8", 108.5, "master", "355763", "master", "188901", 101),
         ("12e4119b0ae0", 12.9, "master", "1104244", "master", "314713", 27),
         ("c3e8c177dacc", 76.4, "master", "564103", "master", "421434", 80),
         ("c3e8c177dacc", 106.1, "master", "617391", "master", "1384088", 101),
         ("6a15376bd1cb", 83.8, "master", "617391", "master", "1384088", 124),
         ("6a15376bd1cb", 114.0, "master", "177283", "release", "5089364", 69),
         ("e12e188298b7", 41.8, "master", "408830", "master", "1048776", 82),
         ("62be91c58cd5", 80.0, "master", "563167", "master", "538660", 80),
         ("5b0aecdcd06a", 5.0, "master", "3346840", "master", "381640", 392)]
# question 13: sure names whose listed cover does not match and whose sleeve, seen by eye, is another
# record (docs/rollout-2026-12-16.md)
MORE = [("518fe4b90597", 2.8, "master", "281405", "master", "26035", 99),
        ("518fe4b90597", 58.7, "master", "109675", "master", "214246", 99),
        ("518fe4b90597", 137.0, "release", "13887471", "master", "27194", 152),
        ("9db7b4517ca8", 174.8, "master", "302940", "master", "911149", 99),
        ("12e4119b0ae0", 4.5, "master", "94112", "master", "299489", 64),
        ("e00a5a257d6f", 45.9, "master", "40193", "master", "40198", 79),
        ("e00a5a257d6f", 92.5, "master", "65218", "master", "81117", 99),
        ("e00a5a257d6f", 106.4, "release", "5079234", "master", "70762", 99),
        ("e00a5a257d6f", 158.5, "master", "95260", "master", "71248", 99),
        ("0a33b7a745c9", 2.1, "release", "8463041", "master", "672708", 34),
        ("0a33b7a745c9", 79.3, "master", "337123", "master", "515913", 33),
        ("2e0e0791d23a", 87.6, "master", "602099", "master", "30631", 64),
        ("2e0e0791d23a", 137.1, "master", "1066356", "master", "432528", 99),
        ("4fab9949f075", 95.0, "master", "869054", "master", "315432", 70),
        ("5b0aecdcd06a", 6.6, "release", "5834170", "master", "863248", 339),
        ("5b0aecdcd06a", 17.0, "master", "885531", "release", "9029587", 205),
        ("c3e8c177dacc", 31.3, "master", "552727", "master", "817625", 99)]
# question 12: sure 45s whose label prints the number and the songs of another entry
WRONG_45 = [("31bcd4a504b1", 57.9, "master", "554329", "release", "4783150", "EPAT-405"),
            ("31bcd4a504b1", 65.0, "master", "1165560", "release", "3550364", "ED 2124"),
            ("31bcd4a504b1", 83.8, "master", "309138", "release", "2478148", "EPA-5008")]


def jobs(web: Path) -> list[tuple[str, str]]:
    con = sqlite3.connect(f"file:{web / 'jobs.db'}?mode=ro", uri=True)
    rows = con.execute("select id, kind from jobs where deleted_at is null and status = 'done' "
                       "and same_as = '' order by created").fetchall()
    con.close()
    return [(j, k) for j, k in rows if (web / "jobs" / j / "run" / "ranked.json").exists()]


def busy(web: Path) -> bool:
    con = sqlite3.connect(f"file:{web / 'jobs.db'}?mode=ro", uri=True)
    n = con.execute("select count(*) from jobs where deleted_at is null and (status in "
                    "('queued','running','uploading','live') or rerun != '')").fetchone()[0]
    con.close()
    return bool(n)


def switch(text: str, yes: set[int]) -> str:
    """config.toml with the switches of these questions on."""
    for q in sorted(yes & set(SWITCHES)):
        table, key = SWITCHES[q]
        pat = re.compile(rf"(^\[{re.escape(table)}\][^\n]*\n(?:(?!\[).*\n)*?{key}\s*=\s*)false", re.MULTILINE)
        text, n = pat.subn(r"\g<1>true", text)
        if n != 1:
            raise SystemExit(f"question {q}: [{table}] {key} = false not found once")
    return text


def backup(web: Path, root: Path) -> Path:
    """Every list and step file of every crate, and the answers."""
    to = root / time.strftime("rollout-%Y%m%d-%H%M%S")
    to.mkdir(parents=True)
    src, dst = sqlite3.connect(f"file:{web / 'jobs.db'}?mode=ro", uri=True), sqlite3.connect(to / "jobs.db")
    src.backup(dst)
    src.close(), dst.close()
    for j, _ in jobs(web):
        (to / j).mkdir()
        for f in (web / "jobs" / j / "run").glob("*.json"):
            shutil.copy2(f, to / j / f.name)
    return to


def cg(web_root: Path, kind: str, step: str, run: Path) -> str:
    env = {**os.environ, "ANTHROPIC_API_KEY": "", "PYTHONPATH": str(HERE / "src"),
           "CG_KIND": kind if kind == "45" else "", "CG_DATA_ROOT": str(web_root)}
    code = ("import os, sys; from pathlib import Path; from crategoblin import cli; "
            "cli.ROOT = Path(os.environ['CG_DATA_ROOT']); sys.exit(cli.main(sys.argv[1:]) or 0)")
    r = subprocess.run([sys.executable, "-c", code, step, str(run)], check=False, env=env,
                       text=True, capture_output=True, cwd=web_root)
    if r.returncode:
        raise SystemExit(f"{step} {run}: {r.stderr[-800:]}")
    return r.stdout


def correct(job: str, run: Path, root: Path, wrong: list[tuple], ok: str) -> list[str]:
    """The record on the photo in place of the sure name, priced like any other."""
    from crategoblin import cli, config
    from crategoblin.identify import catalog, covercheck

    cli.ROOT, cfg = root, config.load()
    if ok == "print_ok":
        os.environ["CG_KIND"] = "45"
        cfg = config.for_kind(cfg, "45")
    con = catalog.connect(root / cfg["catalog"]["db_path"], cfg["formats"]["allowed"])
    rows, keep, todo, said = json.loads((run / "ranked.json").read_text()), covercheck.ruled(run), [], []
    preds = covercheck.predictions(run)
    for j, t, kind, was, kind2, now, proof in wrong:
        if j != job:
            continue
        key = f"{t:.1f}"
        r = next((r for r in rows if f"{float(r['t']):.1f}" == key), None)
        if r is None or key in keep or (r["kind"], str(r["id"])) != (kind, was):
            said.append(f"{job} {key}: left as it is")
            continue
        table, col = ("masters", "master_id") if kind2 == "master" else ("releases", "release_id")
        got = con.execute(f"select artist, title from {table} where {col} = ?", (int(now),)).fetchone()
        if got is None:
            raise SystemExit(f"{kind2} {now} is not in the catalog")
        e = dict(preds.get(r["crop"]) or {"crop": r["crop"]})
        e.update(artist=got[0], title=got[1], master_id=None, release_id=None, t=r["t"], row=key, behind=True)
        e[f"{kind2}_id"], e[ok] = int(now), proof
        e.pop("unnamed", None)
        todo.append(e)
        said.append(f"{job} {key}: {r['title']} ${r.get('value')}")
    if todo:
        rc, priced = cli._price_apart(run, todo)
        n = covercheck.put_back(run, priced, todo) if rc == 0 else 0
        if n != len(todo):
            raise SystemExit(f"{job}: {n} of {len(todo)} corrections went in")
        covercheck.remember(run, [{k: v for k, v in e.items() if k != "behind"} for e in todo])
    return said


def apply(web: Path, root: Path, yes: set[int], to: Path | None) -> None:
    to = to or backup(web, (web if web != root / "data/web" else root / "data/web").parent / "backups")
    done = to / "done.txt"
    had = set(done.read_text().split()) if done.exists() else set()
    print(f"backup: {to}", flush=True)
    for job, kind in jobs(web):
        if job in had:
            continue
        if busy(web):
            raise SystemExit(f"a crate or upload is running: stopped. Go on with --backup {to}")
        run, t0, said = web / "jobs" / job / "run", time.time(), []
        steps = ([("behind", 4)] if kind != "45" else []) + (
            [("covercheck", 1)] if kind != "45" else [("labelprint", 12), ("labelcheck", 3)])
        for step, q in steps:
            if q in yes:
                said += [x for x in cg(root, kind, step, run).splitlines()
                         if x.startswith(("behind:", "label print:", "cover check:", "label check:", "covers "))]
        if 10 in yes and kind != "45":
            said += correct(job, run, root, WRONG, "cover_ok")
        if 13 in yes and kind != "45":
            said += correct(job, run, root, MORE, "cover_ok")
        if 12 in yes and kind == "45":
            said += correct(job, run, root, WRONG_45, "print_ok")
            os.environ.pop("CG_KIND", None)
        if 9 in yes:
            cg(root, kind, "bins", run)
        for step in ("likely", "keepers", "variants", "art"):
            cg(root, kind, step, run)
        with done.open("a") as f:
            f.write(job + "\n")
        print(job, kind, f"{time.time() - t0:.0f} s", *said, sep=" | ", flush=True)
    print("applied")


def undo(web: Path, frm: Path) -> None:
    """The saved files back, files that were not there before gone. Answers given since stay in
    jobs.db; those about a name that goes away are listed."""
    if busy(web):
        raise SystemExit("a crate or upload is running: nothing undone")
    con = sqlite3.connect(f"file:{web / 'jobs.db'}?mode=ro", uri=True)
    old = sqlite3.connect(f"file:{frm / 'jobs.db'}?mode=ro", uri=True)
    for t in ("ratings", "marks", "bought"):
        had = set(old.execute(f"select job, rkey, at from {t}").fetchall())
        for j, k, at in con.execute(f"select job, rkey, at from {t}").fetchall():
            if (j, k, at) not in had:
                print(f"answered since the change: {j} at {k} ({t})")
    for d in sorted(x for x in frm.iterdir() if x.is_dir()):
        run = web / "jobs" / d.name / "run"
        for f in run.glob("*.json"):
            if not (d / f.name).exists():
                f.unlink()
        for f in d.glob("*.json"):
            tmp = run / (f.name + ".undo")
            shutil.copy2(f, tmp)
            os.utime(tmp)  # the pages read a file again when its time changes
            tmp.replace(run / f.name)
    print("undone")


def look(web: Path, root: Path, yes: set[int], out: Path) -> None:
    """Every visit as the pages show it with these switches on, from a copy of the answers."""
    from crategoblin import config
    from crategoblin.web import answers
    from crategoblin.web.app import create_app

    cfg = config.load()
    for q, (table, key) in SWITCHES.items():
        node = cfg
        for part in table.split("."):
            node = node.setdefault(part, {})
        node[key] = q in yes
    cfg["places"] = {**(cfg.get("places") or {}), "provider": "none"}
    cfg["push"] = {**(cfg.get("push") or {}), "enabled": False}
    got: dict = {"visits": {}, "rows": {}, "answers": 0, "bad": [], "orphans": []}
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        src = sqlite3.connect(f"file:{web / 'jobs.db'}?mode=ro", uri=True)
        dst = sqlite3.connect(Path(tmp) / "jobs.db")
        src.backup(dst)
        src.close(), dst.close()
        for x in web.iterdir():
            if not x.name.startswith("jobs.db"):
                (Path(tmp) / x.name).symlink_to(x)
        cfg["web"].update(data_dir=tmp, require_access=False, adopt_ownerless=False)
        app = create_app(cfg, root, lambda *a: None, start_worker=False)
        flow, store = app.state.flow, app.state.store
        for (own,) in store.db.execute("select distinct owner from visits").fetchall():
            n, bad, orphans = answers.check(flow, own)
            got["answers"] += n
            got["bad"] += bad
            got["orphans"] += orphans
            kept = {(j, k) for t in ("ratings", "marks", "bought") for j, k in store.db.execute(
                f"select job, rkey from {t} where owner = ?", (own,)).fetchall()}
            for v in flow.visits.all(own):
                asks, rest = flow.review_counts(own, v)
                c = {"review": asks, "not asked": rest, "sure": 0, "unsure": 0, "unnamed": 0,
                     "dividers": 0, "album not read": 0}
                for x in flow.visit_records(own, v)["sure"]:
                    r, job = x["r"], x["job"].id if "job" in x else ""
                    k = ("dividers" if r.get("divider") else "unnamed" if not (
                        r.get("title") or r.get("artist")) else "unsure" if r.get("check") else "sure")
                    c[k] += 1
                    c["album not read"] += bool(flow.unread(r))
                    at = f"{float(r['t']):.1f}"
                    got["rows"][f"{v.id} {x.get('n')} {at}"] = {
                        "artist": r.get("artist"), "title": r.get("title"), "value": r.get("value"),
                        "id": f"{r.get('kind')}/{r.get('id')}", "check": bool(r.get("check")),
                        "divider": r.get("divider"), "unread": bool(flow.unread(r)), "job": job,
                        "variants": [z["label"] for z in r.get("variants") or []],
                        "answered": (job, at) in kept}
                got["visits"][v.id] = c
    out.write_text(json.dumps(got, indent=1, default=str))
    for v, c in got["visits"].items():
        print(v, c)
    print(f"answers {got['answers']}, shown otherwise {len(got['bad'])}, "
          f"without a row {len(got['orphans'])}")


def compare(a: Path, b: Path) -> int:
    """What changed between two looks; exit code 1 when an answered row or an answer moved."""
    A, B = json.loads(a.read_text()), json.loads(b.read_text())
    moved = 0
    for k in sorted({*A["rows"], *B["rows"]}):
        x, y = A["rows"].get(k), B["rows"].get(k)
        if x == y:
            continue
        ans = bool((x or y)["answered"] or (y or x)["answered"])
        moved += ans
        def s(r):
            return "no row" if r is None else (
                f"Divider: {r['divider']}" if r["divider"] else f"{r['artist']} | {r['title']} "
                f"${r['value']} {r['id']}" + " unsure" * r["check"] + " ALBUM NOT READ" * r["unread"]
                + "".join(f" [{z}]" for z in r["variants"]))
        print("ANSWERED " * ans + k, s(x), "=>", s(y))
    for v in A["visits"]:
        print(v, A["visits"][v], "=>", B["visits"].get(v))
    new = [x for x in B["bad"] if x not in A["bad"]] + [x for x in B["orphans"] if x not in A["orphans"]]
    print(f"answered rows that changed: {moved}; answers newly shown otherwise: {len(new)}")
    for x in new:
        print("  ", x)
    return int(bool(moved or new))


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("do", choices=["switch", "apply", "look", "compare", "undo"])
    p.add_argument("files", nargs="*", type=Path)
    p.add_argument("--yes", default="", help="the questions answered yes, as 1,2,9")
    p.add_argument("--web", type=Path)
    p.add_argument("--root", type=Path, default=HERE, help="the checkout that has data/")
    p.add_argument("--backup", type=Path)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    yes = {int(x) for x in a.yes.split(",") if x}
    if a.do == "switch":
        f = HERE / "config.toml"
        f.write_text(switch(f.read_text(), yes))
    elif a.do == "apply":
        apply(a.web.resolve(), a.root.resolve(), yes, a.backup)
    elif a.do == "look":
        look(a.web.resolve(), a.root.resolve(), yes, a.out.resolve())
    elif a.do == "undo":
        undo(a.web.resolve(), a.backup.resolve())
    else:
        return compare(*a.files)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
