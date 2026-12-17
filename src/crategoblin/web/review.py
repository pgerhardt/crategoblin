"""Review: one record per screen, large, with Correct / Incorrect / Hold.

The verdicts are the same per-person ratings as the thumbs on the list (Correct is a thumbs
up, Incorrect a thumbs down, Hold a third state that changes nothing shown), with the real
name given on Incorrect. `cg review export JOB` turns them into answer-key rows.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from crategoblin.web import verdicts

READS = ("predictions_claude.json", "predictions_vlm.json", "predictions_ocr.json")
KEY_COLUMNS = ["t_start", "t_end", "artist", "title", "alt_artist", "alt_title", "label",
               "catno", "master_id", "confidence", "notes", "exclude", "release_id"]


def unsure(r: dict) -> bool:
    """Records the app itself is not sure of: in Check these or Check pressing."""
    return bool(r.get("check") or r.get("check_pressing"))


def spans(at: str) -> list[tuple[float, float]]:
    """'3.9-5.3,15.3-17.3' -> [(3.9, 5.3), (15.3, 17.3)]; a single time stands for 1.5 s."""
    out = []
    for part in (at or "").split(","):
        a, _, b = part.strip().partition("-")
        try:
            lo = float(a)
            out.append((lo, float(b) if b else lo + 1.5))
        except ValueError:
            continue
    return out


def reads_by_crop(run: Path) -> dict[str, dict]:
    """What the model read on each crop (label, catalog number), from the run's files."""
    out: dict[str, dict] = {}
    for name in reversed(READS):  # the later stage's reading wins
        f = run / name
        if f.exists():
            for e in json.loads(f.read_text()):
                if e.get("crop") and e.get("vlm_read"):
                    out[e["crop"]] = e["vlm_read"]
    return out


def pick(recs: list[dict], only: str, at: str = "") -> list[dict]:
    """The records to review, in the order they were seen in the video."""
    recs = sorted(recs, key=lambda r: float(r.get("t") or 0))
    if at:
        want = spans(at)
        return [r for r in recs if any(lo - 0.6 <= float(r["t"]) <= hi + 0.6 for lo, hi in want)]
    return [r for r in recs if unsure(r)] if only == "unsure" else recs


DOUBT = ("low", "medium")  # answer-key rows whose own confidence is not high


def key_doubts(keys: Path | None, video: str) -> list[tuple[float, float]]:
    """Time spans of the answer key rows for this video (eval/truth/<stem>.csv) that the
    key itself marks low or medium confidence: worth pmg's verdict."""
    if not keys:
        return []
    f = keys / f"{Path(video).stem}.csv"
    if not f.is_file():
        return []
    out = []
    with f.open(newline="") as fh:
        for row in csv.DictReader(fh):
            if (row.get("confidence") or "").strip().lower() in DOUBT:
                try:
                    out.append((float(row["t_start"]), float(row["t_end"])))
                except (KeyError, ValueError):
                    continue
    return out


def queue(recs: list[dict], doubts: list[tuple[float, float]]) -> list[tuple[int, dict]]:
    """The records of one crate that wait for a verdict, with their priority: 0 = the app
    is unsure (Check these / Check pressing), 1 = the answer key itself is unsure."""
    out = []
    for r in sorted(recs, key=lambda r: float(r.get("t") or 0)):
        t = float(r.get("t") or 0)
        if unsure(r):
            out.append((0, r))
        elif any(lo - 0.6 <= t <= hi + 0.6 for lo, hi in doubts):
            out.append((1, r))
    return out


def sightings(run: Path) -> dict[tuple[str, str], list[dict]]:
    """Every crop that named each record, in video order: [{t, crop}]."""
    f = run / "predictions.json"
    out: dict[tuple[str, str], list[dict]] = {}
    if not f.exists():
        return out
    for e in sorted(json.loads(f.read_text()), key=lambda e: float(e.get("t") or 0)):
        k = (("master", str(e["master_id"])) if e.get("master_id") else
             ("release", str(e["release_id"])) if e.get("release_id") else None)
        if k and e.get("crop"):
            out.setdefault(k, []).append({"t": float(e["t"]), "crop": e["crop"]})
    return out


def guess(r: dict) -> dict:
    """What the app read off a record it could not name ("may say: Artist – Title"), to fill
    in under "Name it": {"artist", "title"}, or {}."""
    if r.get("artist") or r.get("title"):
        return {}
    said = next((w[9:] for w in r.get("why") or [] if w.startswith("may say: ")), "").strip()
    artist, dash, title = said.partition(" – ")
    return {"artist": artist if dash else "", "title": title if dash else artist} if said else {}


def isit(r: dict, reads: dict[str, dict]) -> dict:
    """What to look up for "Is it this?" on a record no Discogs entry was found for: what was
    read as its name, label and number; {} for any other record. `reads`: reads_by_crop."""
    if r.get("renamed") or r.get("fixed_url") or r.get("wrong_only") or r.get("divider") or r.get("nameless"):
        return {}
    g = guess(r) or ({"artist": r.get("artist") or "", "title": r.get("title") or ""}
                     if r.get("kind") == "read" and r.get("title") else {})
    if g and g["artist"].lower() in ("unknown", "unknown artist"):
        g = {**g, "artist": ""}
    read = reads.get(r.get("crop") or "") or {}
    return {**g, "label": read.get("label") or "", "catno": read.get("catalog_number_label")
            or read.get("catalog_number") or ""} if g else {}


def cards(job, run: Path, recs: list[dict], done: dict[str, dict],
          crate: list[dict] | None = None) -> list[dict]:
    """One card per record: what to show and the verdict already given (if any); with the
    whole `crate`, the record just before it (a flip can name one sleeve twice, Logos at
    IMG_5962 1:31) and every time it was seen."""
    reads = reads_by_crop(run)
    seen = sightings(run)
    order = sorted(crate or [], key=lambda x: float(x.get("t") or 0))
    out = []
    for r in recs:
        k = verdicts.rkey(r)
        d = done.get(k) or {}
        same = (d.get("kind"), str(d.get("id"))) == (r.get("kind"), str(r.get("id")))
        crop = r.get("crop") or ""
        label = f"{Path(crop).stem}_r0.jpg" if crop else ""
        read = reads.get(crop) or {}
        out.append({
            "r": r, "job": job, "rkey": k, "crop": crop,
            "label_img": label if label and (run / "labels" / label).exists() else "",
            "read_label": read.get("label") or "",
            "read_catno": read.get("catalog_number_label") or read.get("catalog_number") or "",
            "verdict": d.get("verdict", 0) if same else 0,
            "correction": (d.get("correction") or "") if same else "",
            "catno_fix": (d.get("catno_fix") or "") if same else "",
            "pick": (d.get("pick") or "") if same else "",
            "changed": bool(d) and not same,  # a re-run named this moment differently
            "seen": [s for s in seen.get((r.get("kind"), str(r.get("id"))), [])] if len(
                seen.get((r.get("kind"), str(r.get("id"))), [])) > 1 else [],
            "prev": _before(order, r, done), "guess": guess(r),
            "isit": {} if d or r.get("row_ruled") else isit(r, reads),
            # a record without a name: what it stood between in the crate
            "sides": [] if r.get("title") or r.get("artist") else [
                ("before", _beside(order, r, done, -1)), ("after", _beside(order, r, done, 1))],
        })
    return out


def _beside(order: list[dict], r: dict, done: dict[str, dict], way: int) -> dict | None:
    """The record next to `r` in its crate (way -1: before it, 1: after), under the name the
    owner gave it if any. Views the owner took out of the crate are passed over."""
    t = float(r.get("t") or 0)
    near = [x for x in order if (float(x.get("t") or 0) - t) * way > 0 and not x.get("row_ruled")]
    if not near:
        return None
    x = near[-1] if way < 0 else near[0]
    k = verdicts.rkey(x)
    d = done.get(k) or {}
    said = _said(x, done)
    sure = bool(said) or d.get("verdict") == 1 or not (x.get("check") or x.get("wrong_only"))
    return {"rkey": k, "t": float(x.get("t") or 0), "crop": x.get("crop") or "",
            "title": said or x.get("title") or "", "artist": "" if said else x.get("artist") or "",
            "sure": sure}


def _said(x: dict, done: dict[str, dict]) -> str:
    """The name the owner gave this record in place of the app's, or ""."""
    d = done.get(verdicts.rkey(x)) or {}
    same = (d.get("kind"), str(d.get("id"))) == (x.get("kind"), str(x.get("id")))
    return (d.get("correction") or "") if same else ""


def _before(order: list[dict], r: dict, done: dict[str, dict]) -> dict | None:
    """The record seen just before `r` in its crate, under the name the owner gave it if any,
    and whether it is the same one."""
    t = float(r.get("t") or 0)
    prev = [x for x in order if float(x.get("t") or 0) < t]
    if not prev:
        return None
    p = prev[-1]
    said = _said(p, done)
    return {"t": float(p.get("t") or 0), "artist": "" if said else p.get("artist") or "",
            "title": said or p.get("title") or "unnamed", "crop": p.get("crop") or "",
            "same": (p.get("kind"), str(p.get("id"))) == (r.get("kind"), str(r.get("id"))),
            "close": t - float(p.get("t") or 0) <= 2.0}


def export(db: Path, run: Path, job_id: str, out: Path, owner: str | None = None) -> int:
    """Write a job's Review verdicts as answer-key rows (KEY_COLUMNS plus verdict,
    correction, who, at): Correct keeps the app's name and ids at high confidence,
    Incorrect carries the real name given (ids left to fill in), Hold stays undecided.
    Returns the number of rows."""
    import sqlite3

    recs = {verdicts.rkey(r): r for r in json.loads((run / "ranked.json").read_text())}
    con = sqlite3.connect(db)
    q = ("select rkey, verdict, correction, kind, id, owner, at, stale, catno_fix, pick "
         "from ratings "
         "where job = ?" + (" and owner = ?" if owner else "") + " order by t")
    rows = con.execute(q, (job_id, owner) if owner else (job_id,)).fetchall()
    con.close()
    lines = []
    for rkey, verdict, correction, kind, id_, who, at, stale, catno_fix, chosen in rows:
        r = recs.get(rkey) or {}
        t = float(rkey)
        said = f"{r.get('artist') or ''} - {r.get('title') or ''}".strip(" -")
        row = dict.fromkeys(KEY_COLUMNS, "")
        row.update(t_start=f"{t:.1f}", t_end=f"{t + 1.5:.1f}", label="", catno=r.get("catno") or "")
        if verdict == 1:
            row.update(artist=r.get("artist") or "", title=r.get("title") or "",
                       confidence="high", notes="review: correct")
            row["master_id" if kind == "master" else "release_id"] = (
                id_ if kind in ("master", "release") else "")
        elif verdict == -1:
            artist, _, title = (correction or "").partition(" - ")
            row.update(artist=artist.strip() if title else "",
                       title=(title or artist).strip(), confidence="low" if correction else "",
                       notes=f"review: incorrect (app said {said})")
            if chosen and chosen[1:].isdigit():  # Fix match: the Discogs entry picked
                row["master_id" if chosen[0] == "m" else "release_id"] = chosen[1:]
                row.update(confidence="high",
                           notes=f"review: incorrect, picked {chosen} (app said {said})")
        else:
            row.update(artist=r.get("artist") or "", title=r.get("title") or "",
                       confidence="hold", notes=f"review: hold (app said {said})")
        if catno_fix:
            row["catno"] = catno_fix
            row["notes"] += f"; catalog number corrected (app read {r.get('catno') or 'none'})"
        if stale:
            row["notes"] += "; a re-run has since named this moment differently"
        row.update(verdict={1: "correct", -1: "incorrect", 2: "hold"}.get(verdict, str(verdict)),
                   correction=correction or "", who=who, at=f"{at:.0f}")
        lines.append(row)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=[*KEY_COLUMNS, "verdict", "correction", "who", "at"])
        w.writeheader()
        w.writerows(lines)
    return len(lines)
