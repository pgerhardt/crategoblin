"""Score a pipeline run against a hand-checked answer key.

Answer key CSV columns: t_start,t_end,artist,title,label,catno,master_id,notes
Predictions JSON: [{"t": seconds, "artist": ..., "title": ..., "master_id": ...}, ...]
A prediction with no artist/title/master_id is a crop that was found but not named.
"""

from __future__ import annotations

import csv
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from rapidfuzz import fuzz


@dataclass(frozen=True)
class Truth:
    t_start: float
    t_end: float
    artist: str
    title: str
    master_id: str = ""


@dataclass
class Score:
    truth_records: int = 0
    predictions: int = 0
    found: int = 0            # truth records with at least one crop
    duplicates: int = 0       # extra crops on an already-found record
    not_a_record: int = 0     # crops matching no truth record
    right: int = 0            # truth records with a correct identification
    wrong: int = 0            # truth records whose only identifications are wrong

    def _pct(self, n: int, d: int) -> float:
        return round(100.0 * n / d, 1) if d else 0.0

    def summary(self) -> dict:
        d = asdict(self)
        d.update(
            found_pct=self._pct(self.found, self.truth_records),
            duplicate_pct=self._pct(self.duplicates, self.predictions),
            not_a_record_pct=self._pct(self.not_a_record, self.predictions),
            right_pct=self._pct(self.right, self.truth_records),
            wrong_pct=self._pct(self.wrong, self.truth_records),
        )
        return d


def load_truth(path: Path) -> list[Truth]:
    with open(path, newline="") as f:
        return [
            Truth(float(r["t_start"]), float(r["t_end"]), r["artist"].strip(),
                  r["title"].strip(), (r.get("master_id") or "").strip())
            for r in csv.DictReader(f)
        ]


def load_predictions(path: Path) -> list[dict]:
    return json.loads(Path(path).read_text())


def _norm(s: str) -> str:
    return " ".join(str(s or "").lower().split())


def same_record(truth: Truth, pred: dict, threshold: float = 85) -> bool | None:
    """True/False if the prediction names a record; None if it names nothing."""
    pid = str(pred.get("master_id") or "").strip()
    artist, title = _norm(pred.get("artist")), _norm(pred.get("title"))
    if not pid and not (artist or title):
        return None
    if pid and truth.master_id:
        return pid == truth.master_id
    return fuzz.token_set_ratio(f"{artist} {title}", _norm(f"{truth.artist} {truth.title}")) >= threshold


def score(truth: list[Truth], preds: list[dict], slack: float = 0.5,
          threshold: float = 85) -> Score:
    s = Score(truth_records=len(truth), predictions=len(preds))
    hits: dict[int, list[dict]] = {}
    for p in preds:
        t = float(p["t"])
        covering = [i for i, tr in enumerate(truth) if tr.t_start - slack <= t <= tr.t_end + slack]
        if not covering:
            s.not_a_record += 1
            continue
        # Slack makes neighbours overlap: prefer the record this prediction names,
        # then the one whose midpoint is nearest.
        named = [i for i in covering if same_record(truth[i], p, threshold)]
        pool = named or covering
        best = min(pool, key=lambda i: abs((truth[i].t_start + truth[i].t_end) / 2 - t))
        hits.setdefault(best, []).append(p)
    for i, ps in hits.items():
        s.found += 1
        s.duplicates += len(ps) - 1
        verdicts = [same_record(truth[i], p, threshold) for p in ps]
        if any(v is True for v in verdicts):
            s.right += 1
        elif any(v is False for v in verdicts):
            s.wrong += 1
    return s


def scoreboard_line(name: str, s: Score, when: str, note: str = "") -> str:
    d = s.summary()
    return (f"| {when} | {name} | {d['truth_records']} | {d['found_pct']} | {d['duplicate_pct']} "
            f"| {d['not_a_record_pct']} | {d['right_pct']} | {d['wrong_pct']} | {note} |")


SCOREBOARD_HEADER = (
    "# Scoreboard\n\nOne line per scored run. Targets: found >= 90, duplicates <= 20, "
    "not a record <= 10, right >= 80, wrong <= 5.\n\n"
    "| When | Run | Records | Found % | Duplicate % | Not a record % | Right % | Wrong % | Note |\n"
    "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
)
