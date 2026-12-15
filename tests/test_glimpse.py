"""Records seen only for a moment between two flips (segment.py glimpses, merge.add_glimpses).
The case: 283205C9 0:34, "25 Most Beloved Melodies" shows whole at 34.5 for two tenths of a
second, then the Kostelanetz LP in front falls back over it and the picture settles there."""
import numpy as np

from crategoblin.identify import merge
from crategoblin.video import segment


def e(t, artist, title, method="vlm", mid=None, **kw):
    return {"t": t, "artist": artist, "title": title, "method": method,
            "master_id": mid or title, **kw}


KOST = [e(33.9, "André Kostelanetz", "Wonderland Of Sound", "ocr", score=99),
        e(34.9, "André Kostelanetz", "Wonderland Of Sound")]
BELOVED = e(34.5, "Various", "25 Most Beloved Melodies", "ocr", score=85.7, glimpse=True)


def test_a_short_still_run_is_a_glimpse_only_when_asked_for():
    levels = [0] * 6 + [90, 180] + [60] * 2 + [150] + [200] * 6
    ts = np.arange(len(levels)) / 10
    sigs = np.array([[v] * 4 for v in levels], dtype=np.float32)
    sharp = np.ones(len(levels))
    old = segment.segments(ts, sigs, sharp, 12, 14, 0.3)
    new = segment.segments(ts, sigs, sharp, 12, 14, 0.3, glimpse_seconds=0.15)
    assert [s for s in new if not s.glimpse] == old
    assert len(new) == len(old) + 1 and next(s for s in new if s.glimpse).t_start > 0.7


def test_a_glimpsed_record_lands_between_its_neighbours():
    out = merge.add_glimpses(merge.merge_adjacent(list(map(dict, KOST)), 3.0, False),
                             [dict(BELOVED)])
    assert [(p["t"], p["title"]) for p in out] == [
        (33.9, "Wonderland Of Sound"), (34.5, "25 Most Beloved Melodies")]


def test_a_glimpse_of_a_listed_or_uncertain_record_adds_nothing():
    rows = [dict(KOST[0])]
    again = e(34.5, "André Kostelanetz", "Wonderland Of Sound", "ocr", score=99, glimpse=True)
    banner = e(41.7, "Various", "Living Stereo", "ocr", score=77.4, glimpse=True)
    title_only = e(77.4, "Various", "The King Is Coming", glimpse=True,
                   vlm_read={"artist": "Bill Mckee"})
    paid = e(45.9, "Various", "Dixieland", "claude-x", glimpse=True, score=100)
    assert merge.add_glimpses(rows, [again, banner, title_only, paid]) == rows
    sure = e(27.5, "Sonny James", "True Love's A Blessing", glimpse=True,
             vlm_read={"artist": "SONNY JAMES"})
    assert len(merge.add_glimpses(rows, [sure])) == 2
