import numpy as np

from crategoblin.video.segment import detail_shared, gray_band, segments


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


def test_two_covers_alike_are_kept_apart_when_their_detail_differs():
    a, b = np.full(576, 100.0), np.full(576, 112.0)  # 12 apart: under merge_threshold
    sigs = np.array([a] * 6 + [a + 60] + [b] * 6)
    ts, sharp = np.arange(13) / 10, np.ones(13)
    asked = []

    def differ(x, y):
        asked.append((x, y))
        return True
    assert len(segments(ts, sigs, sharp, 8, 14)) == 1
    assert len(segments(ts, sigs, sharp, 8, 14, differ=differ, differ_above=7)) == 2
    assert len(asked) == 1 and asked[0][0] < 0.6 < asked[0][1]
    assert len(segments(ts, sigs, sharp, 8, 14, differ=lambda x, y: False)) == 1
    assert len(segments(ts, sigs, sharp, 8, 14, differ=differ, differ_above=13)) == 1
    # a moment too short to be a look is never split off
    assert len(segments(ts[:9], sigs[:9], sharp[:9], 8, 14, differ=differ)) == 1


def test_detail_shared_tells_a_moved_cover_from_another():
    rng = np.random.default_rng(0)

    def cover(seed_rng):
        small = seed_rng.integers(0, 255, (71, 40, 3), dtype=np.uint8)
        return gray_band(np.kron(small, np.ones((8, 8, 1), np.uint8)))
    one, two = cover(rng), cover(rng)
    assert detail_shared(one, np.roll(one, 12, axis=1)) > 0.4
    assert detail_shared(one, two) < 0.23


def test_a_cover_slid_evenly_off_the_next_makes_two_segments():
    a, b = np.full(576, 100.0), np.full(576, 130.0)
    sigs = np.array([a] * 6 + [a + 10, a + 20] + [b] * 6)  # no step over still_threshold
    ts, sharp = np.arange(14) / 10, np.ones(14)
    assert len(segments(ts, sigs, sharp, 12, 14)) == 1
    two = segments(ts, sigs, sharp, 12, 14, slid=lambda x, y: True)
    assert [(round(s.t_start, 1), round(s.t_end, 1)) for s in two] == [(0.0, 0.6), (0.8, 1.4)]
    assert len(segments(ts, sigs, sharp, 12, 14, slid=lambda x, y: False)) == 1


def test_the_still_before_a_slide_is_taken_while_the_cover_was_held():
    a, b = np.full(576, 100.0), np.full(576, 130.0)
    sigs = np.array([a] * 8 + [a + 6, a + 12] + [a + 12] * 2 + [a + 20] + [b] * 6)
    ts, sharp = np.arange(19) / 10, np.ones(19)
    sharp[4], sharp[10] = 2, 3  # sharpest while slipping
    first = segments(ts, sigs, sharp, 12, 14, slid=lambda x, y: y > 1.2)[0]
    assert (round(first.t_best, 1), round(first.t_end, 1)) == (0.4, 1.2)
