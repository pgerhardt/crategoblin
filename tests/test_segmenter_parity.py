"""The made-up flip in segmenter_parity.json still cuts as recorded (the iPhone app's Swift
port is checked against the same file: ios/SegmenterCheck)."""
import json
from pathlib import Path

import numpy as np

from crategoblin.video import segment

FIX = Path(__file__).parent / "fixtures" / "segmenter_parity.json"


def test_python_segmenter_matches_the_parity_file():
    d = json.loads(FIX.read_text())
    ts = np.array([f["t"] for f in d["frames"]])
    sigs = np.array([f["sig"] for f in d["frames"]], dtype=np.float32)
    sharp = np.array([f["sharp"] for f in d["frames"]])
    segs = segment.segments(ts, sigs, sharp, d["still_threshold"], d["merge_threshold"],
                            d["min_seconds"], d["best_frame_trim"])
    got = [(round(s.t_start, 3), round(s.t_end, 3), round(s.t_best, 3)) for s in segs]
    assert got == [(s["t_start"], s["t_end"], s["t_best"]) for s in d["segments"]]
    assert len(got) > 15
