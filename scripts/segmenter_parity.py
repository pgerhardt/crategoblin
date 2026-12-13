"""Write tests/fixtures/segmenter_parity.json: a made-up crate flip (signatures and
sharpness per analysis frame) and the segments video/segment.py cuts from it. The iPhone
app's Swift port (ios/SegmenterCheck) must cut the same segments: `swift test` there."""
import json
import random
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from crategoblin.video import segment

rng = random.Random(7)
fps, n_sig = 10.0, 48  # (the real signature has 576 values; the logic does not care)
sigs, sharp = [], []
for cover in range(40):
    base = np.array([rng.uniform(0, 255) for _ in range(n_sig)], dtype=np.float32)
    frames = rng.choice([1, 2, 3, 5, 8, 12, 20])          # some too short to count
    for k in range(frames):
        if frames > 6 and k == frames // 2 and rng.random() < 0.5:  # a hand passes
            sigs.append(base + np.float32(rng.uniform(25, 40)))
            sharp.append(rng.uniform(10, 50))
            continue
        sigs.append(base + np.array([rng.gauss(0, 3) for _ in range(n_sig)], dtype=np.float32))
        sharp.append(rng.uniform(100, 900))
    for _ in range(rng.choice([1, 2])):                    # the flip between covers
        sigs.append(np.array([rng.uniform(0, 255) for _ in range(n_sig)], dtype=np.float32))
        sharp.append(rng.uniform(10, 50))
ts = np.round(np.arange(len(sigs)) / fps, 3)
sigs = [np.round(s, 2) for s in sigs]   # what the file holds is what both sides cut
sharp = [round(h, 2) for h in sharp]
cfg = {"still_threshold": 12.0, "merge_threshold": 14.0, "min_seconds": 0.3,
       "best_frame_trim": 0.2}
segs = segment.segments(ts, np.array(sigs), np.array(sharp), cfg["still_threshold"],
                        cfg["merge_threshold"], cfg["min_seconds"], cfg["best_frame_trim"])
out = {"fps": fps, **cfg,
       "frames": [{"t": round(float(t), 3), "sig": [round(float(x), 2) for x in s],
                   "sharp": round(float(h), 2)} for t, s, h in zip(ts, sigs, sharp)],
       "segments": [{"t_start": round(s.t_start, 3), "t_end": round(s.t_end, 3),
                     "t_best": round(s.t_best, 3)} for s in segs]}
dest = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("tests/fixtures/segmenter_parity.json")
dest.write_text(json.dumps(out))
print(f"{len(sigs)} frames, {len(segs)} segments -> {dest}")
