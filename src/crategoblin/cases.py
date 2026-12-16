"""Regression cases: records the app got wrong once, kept so a later change cannot get them
wrong again (`cg cases`).

One TOML file per case under eval/cases/<kind>/ (missed-value: a dear record shown as
cheap; pressing-link: the pressing the video names, and its Discogs link; wrong-match: the
owner's correction of a name). Each says what the app said then, what is true or
suspected and who said so, and what a run must show now ([expect]). Its fixture under
eval/fixtures/<case id>/ holds the stored record and the Discogs answers the check
needs (or the catalog rows a correction resolves to), so cases run with no network and
no video: the videos stay on the box, cases name them by job id.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
import tomllib
from dataclasses import fields
from pathlib import Path

KINDS = ("missed-value", "pressing-link", "wrong-match", "repeats", "gem", "misprint")
DROP = ("submitter", "contributors", "images", "thumb", "videos", "notes", "uri",
        "resource_url", "community_contributors")
# what the pressing check sets: cleared before a case runs it again
CHECK_FIELDS = {"check_pressing": False, "value_upside": None, "upside_if": "",
                "upside_id": "", "upside_year": None, "upside_listed": None,
                "common_id": "", "reissue_note": "", "pressing": "", "pressing_ids": [],
                "tells": [], "editions": [], "suggested": {}}


def load(root: Path) -> list[dict]:
    """Every case under root/eval/cases, sorted by kind then id."""
    out = []
    for f in sorted((root / "eval" / "cases").glob("*/*.toml")):
        c = tomllib.loads(f.read_text())
        c.setdefault("id", f.stem)
        c.setdefault("kind", f.parent.name)
        c["file"] = f
        out.append(c)
    return out


def priced(row: dict):
    """The stored record as the ranker's Priced, the pressing check's own fields cleared."""
    from crategoblin.price.rank import Priced

    names = {f.name for f in fields(Priced)}
    p = Priced(**{k: v for k, v in row.items() if k in names})
    for k, v in CHECK_FIELDS.items():
        setattr(p, k, type(v)(v) if isinstance(v, (list, dict)) else v)
    return p


def replay_client(cfg: dict, cache: Path):
    """A Discogs client that answers only from the case's recorded answers."""
    from crategoblin.price.discogs import Client

    return Client({**cfg.get("discogs", {}), "cache_days": 1e9, "cache_days_for": {}}, cache,
                  token="")


def run_check(cfg: dict, row: dict, client) -> dict:
    """The pressing check (price/pressing.py) on one stored record, as the ranker runs it."""
    from crategoblin.price import pressing

    # as cg rank passes it: [album] with the job's [formats] (7-inch for a 45s crate)
    pcfg = {**cfg["pressing"], "common_pressings": (cfg.get("album") or {}).get(
        "common_pressings", 3), "formats": cfg.get("formats") or {},
        "suggestions": {**(cfg.get("suggestions") or {}), "cache_days": 1e9}}
    trust = cfg.get("price_trust") or {"min_have": 0, "max_listings": -1}
    q = pressing.check(client, priced(row), pcfg, trust, None, lambda r: r)
    return dict(q.__dict__)


def shown(cfg: dict, r: dict) -> dict:
    """What the lists make of a record: thin markets, the upside line, the Value bar."""
    from crategoblin.web import market, upside
    from crategoblin.web.app import discogs_url
    from crategoblin.web.push import rank

    min_tier = (cfg.get("push") or {}).get("min_tier", "gold")
    trust = cfg.get("price_trust") or {}
    market.annotate([r], int(trust.get("thin_listings", 1)), int(trust.get("few_owners", 0)))
    upside.annotate([r], cfg.get("pressing"), cfg.get("tiers"), min_tier)
    r["clears_value_bar"] = not r.get("check") and not r.get("thin") and (
        rank(r.get("tier")) >= rank(min_tier) or bool(r.get("upside_clears")))
    r["link"] = discogs_url(r)
    r["choices"] = " | ".join(label for _, label in upside.choices(r)) if r.get("editions") else ""
    return r


def catalog_db(rows: dict, where: Path) -> Path:
    """A catalog with only the case's rows (the tables Fix match reads)."""
    db = where / "catalog.db"
    con = sqlite3.connect(db)
    con.execute("create table releases (release_id integer, master_id integer, artist text, "
                "title text, label text, catno text, country text, year integer, fmt text)")
    con.execute("create table masters (master_id integer, main_release_id integer, "
                "fmts text)")
    for r in rows.get("releases", []):
        con.execute("insert into releases values (?,?,?,?,?,?,?,?,?)",
                    [r.get(k) for k in ("release_id", "master_id", "artist", "title", "label",
                                        "catno", "country", "year", "fmt")])
    for m in rows.get("masters", []):
        con.execute("insert into masters values (?,?,?)",
                    (m["master_id"], m["main_release_id"], m.get("fmts", "")))
    con.commit()
    con.close()
    return db


def run_fix(cfg: dict, row: dict, fix: dict, catalog: dict, kind: str) -> dict:
    """The owner's correction applied to the stored record (web/fixes.py), from the case's
    catalog rows only."""
    from crategoblin.web import verdicts
    from crategoblin.web.fixes import Fixes

    with tempfile.TemporaryDirectory() as d:
        db = catalog_db(catalog, Path(d))
        fx = Fixes({"tiers": cfg.get("tiers")}, Path(d), catalog=db, kinds=db)
        return fx.apply([dict(row)], {verdicts.rkey(row): fix}, verdicts.rkey, kind)[0]


def run_repeats(data: dict) -> dict:
    """Groups of sightings that are one physical copy (from pmg's forwarded notes): how
    many the store history joins as one record today (web/stores.same_record)."""
    from crategoblin.web import stores

    joined = [g["ids"] for g in data["groups"]
              if all(stores.same_record(g["rows"][0], r) for r in g["rows"][1:])]
    apart = [" / ".join(g["ids"]) for g in data["groups"] if g["ids"] not in joined]
    return {"groups": len(data["groups"]), "joined": len(joined), "apart": ", ".join(apart)}


def run_gate(cfg: dict, data: dict) -> dict:
    """The model's reading of one crop against the entry it picked (identify/vlm.py): does
    the pick pass the title and artist gates now; and the crate's rows around it as the
    fixed run named them (`rows`: artist - title)."""
    from crategoblin.identify import catalog, vlm

    vcfg = cfg.get("vlm") or {}
    e = data["entry"]
    c = catalog.Candidate("master", int(e.get("master_id") or 0), e["artist"], e["title"],
                          None, 0.0)
    rd = e["vlm_read"]
    named = (not vlm.series_sleeve(rd, vcfg) and vlm.title_fits(rd, c, vcfg.get("min_title_ratio", 0))
             and vlm.artist_fits(rd, c, vcfg.get("min_artist_ratio", 0),
                                 vcfg.get("min_artist_name_len", 5))
             and vlm.ocr_spelled(e, rd, c, vcfg) is None)
    rows = [f"{r['artist']} - {r['title']}" for r in data.get("rows", [])]
    return {"named_as_picked": named, "rows": " | ".join(rows)}


def run_handwriting(data: dict) -> dict:
    """Marker writing on a cover (identify/handwriting.py): a name that came from it is taken
    back, and the record's own name carries the "Check inside" line."""
    from crategoblin.identify import handwriting
    from crategoblin.web import copyfact

    e = dict(data["entry"])
    handwriting.take_back(e)
    r = copyfact.annotate("", [{**data["row"], "handwriting": e.get("handwriting", "")}], None)[0]
    return {"named_from_handwriting": bool(e.get("method")), "copy_fact": r.get("copy_fact", ""),
            "to_check": bool(e.get("note_named"))}


def check(got: dict, expect: dict) -> list[str]:
    """What fails of `expect` ({field: value}; "<field>_min" a floor, "<field>_has" text it
    must contain), [] when all holds."""
    import re

    bad = []
    for k0, want in expect.items():
        k = re.sub(r"_\d+$", "", k0)  # "rows_has_2": a second rows_has
        if k.endswith("_min"):
            f = k[:-4]
            v = got.get(f)
            if not isinstance(v, int | float) or v < want:
                bad.append(f"{f} = {v!r}, want at least {want}")
        elif k.endswith("_lacks"):
            f = k[:-6]
            if str(want).lower() in str(got.get(f) or "").lower():
                bad.append(f"{f} contains {want!r}")
        elif k.endswith("_has"):
            f = k[:-4]
            if str(want).lower() not in str(got.get(f) or "").lower():
                bad.append(f"{f} = {got.get(f)!r}, want it to contain {want!r}")
        elif got.get(k) != want and not (isinstance(want, str) and str(got.get(k)) == want):
            bad.append(f"{k} = {got.get(k)!r}, want {want!r}")
    return bad


def run(root: Path, cfg: dict, case: dict) -> tuple[bool, list[str]]:
    """Run one case from its fixture: (passed, what failed)."""
    from crategoblin.config import for_kind

    fx = root / "eval" / "fixtures" / case["id"]
    data = json.loads((fx / "case.json").read_text())
    cfg = for_kind(cfg, case.get("job_kind", "lp"))  # a 45s crate prices 7-inch singles
    row, expect = data.get("row"), case.get("expect") or {}
    if case["kind"] == "gem":
        from crategoblin.price import gems

        sig = gems.ruled(row, cfg.get("gems") or {})
        top = next((k for k in gems.SIGNALS if k in sig), "")
        got = {"gem": bool(sig), "gem_signal": top, "gem_why": sig.get(top, "")}
    elif case["kind"] == "misprint":
        from crategoblin.web.misprint import Misprints

        got = {"misprint": Misprints(None, cfg.get("misprints") or {}).why(row)}
    elif case.get("runs") == "vlm-gate":
        got = run_gate(cfg, data)
    elif case.get("runs") == "handwriting":
        got = run_handwriting(data)
    elif case.get("runs") == "repeats":
        got = run_repeats(data)
    elif case["kind"] == "wrong-match" or case.get("runs") == "fix":
        got = run_fix(cfg, row, data["fix"], data.get("catalog") or {}, case.get("job_kind", "lp"))
        got = shown(cfg, got)
    else:
        with tempfile.TemporaryDirectory() as d:  # the client may not write the fixture
            cache = Path(d) / "discogs_api"
            shutil.copytree(fx / "discogs_api", cache)
            got = run_check(cfg, row, replay_client(cfg, cache))
        if data.get("variants"):  # what the pages make of run/variants.json on top of it
            from crategoblin.web import variants, verdicts

            pcfg = cfg["pressing"]
            got = variants.foreign([got], {verdicts.rkey(row): data["variants"]}, verdicts.rkey,
                                   True, (pcfg.get("home_countries") or ["US"])[0],
                                   {**pcfg, **(cfg.get("variants") or {})})[0]
        got = shown(cfg, got)
    bad = check(got, expect)
    return not bad, bad


class Recorder:
    """A cache-only Discogs client that notes every answer it gives (to record a case)."""

    def __init__(self, client):
        self.c, self.paths = client, []
        self.requests = 0

    def get(self, path, params=None, max_age_days=None):
        import urllib.parse

        full = path + ("?" + urllib.parse.urlencode(sorted(params.items())) if params else "")
        self.paths.append(full)
        return self.c.get(path, params, max_age_days)

    def __getattr__(self, name):  # master(), release(), marketplace_stats() call get()
        fn = getattr(type(self.c), name, None)
        if callable(fn):
            return lambda *a, **k: fn(self, *a, **k)
        return getattr(self.c, name)


def trim(d):
    """A recorded answer without what no check reads (people, pictures), at any depth."""
    if isinstance(d, dict):
        return {k: trim(v) for k, v in d.items() if k not in DROP}
    if isinstance(d, list):
        return [trim(x) for x in d]
    return d


def record(root: Path, cfg: dict, case_id: str, row: dict, extra: dict | None = None,
           data_root: Path | None = None) -> Path:
    """Write eval/fixtures/<case_id>/: the stored record and the Discogs answers its pressing
    check reads, from the box's cache (no network)."""
    from crategoblin.price.discogs import Client

    real = Client(cfg["discogs"], (data_root or root) / cfg["discogs"].get("cache_dir",
                                                                           "data/discogs_api"),
                  token="")
    rec = Recorder(real)
    run_check(cfg, row, rec)
    fx = root / "eval" / "fixtures" / case_id
    (fx / "discogs_api").mkdir(parents=True, exist_ok=True)
    for p in dict.fromkeys(rec.paths):
        src = real._cache_path(p)
        if src.exists():  # the answer, less what no check reads (people, pictures)
            (fx / "discogs_api" / src.name).write_text(json.dumps(trim(json.loads(
                src.read_text()))))
    keep = {k: v for k, v in row.items() if not k.startswith(("prev_", "next_", "find_"))}
    (fx / "case.json").write_text(json.dumps({"row": keep, **(extra or {})}, indent=1))
    return fx


def export(store_db: Path, out: Path) -> int:
    """The app's "Flag as missed value" marks, as rows to turn into cases."""
    import csv
    import time

    con = sqlite3.connect(f"file:{store_db}?mode=ro", uri=True)
    try:
        rows = con.execute("select job, rkey, kind, id, artist, title, note, at from marks "
                           "where name = 'missed' order by at").fetchall()
    except sqlite3.OperationalError:
        rows = []
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["job", "t", "kind", "id", "artist", "title", "note", "flagged_utc"])
        for job, rkey, kind, rid, artist, title, note, at in rows:
            w.writerow([job, rkey, kind, rid, artist, title, note or "",
                        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at))])
    return len(rows)
