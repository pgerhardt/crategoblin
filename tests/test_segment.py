import numpy as np

from crategoblin.video.segment import segments


def _video(covers, frames_each=8, flip_frames=2, dim=6, seed=0):
    """Signatures for covers shown in turn, with noisy flip frames between them."""
    rng = np.random.default_rng(seed)
    sigs = []
    for level in covers:
        sigs += [np.full(dim, level, np.float32) + rng.normal(0, 1, dim) for _ in range(frames_each)]
        sigs += [rng.uniform(0, 255, dim).astype(np.float32) for _ in range(flip_frames)]
    sigs = np.array(sigs, np.float32)
    ts = np.arange(len(sigs)) * 0.1
    sharp = np.ones(len(sigs))
    return ts, sigs, sharp


def test_one_segment_per_cover():
    ts, sigs, sharp = _video([20, 120, 220, 60])
    segs = segments(ts, sigs, sharp, still_threshold=8, merge_threshold=14)
    assert len(segs) == 4
    assert all(s.t_end - s.t_start >= 0.3 for s in segs)


def test_same_cover_interrupted_is_merged():
    # The same cover on both sides of a brief disturbance is one record.
    ts, sigs, sharp = _video([100, 100], flip_frames=1)
    assert len(segments(ts, sigs, sharp, still_threshold=8, merge_threshold=14)) == 1


def test_best_frame_is_the_sharpest():
    ts, sigs, sharp = _video([50], flip_frames=0)
    sharp[5] = 9.0
    (seg,) = segments(ts, sigs, sharp)
    assert abs(seg.t_best - 0.5) < 1e-6
