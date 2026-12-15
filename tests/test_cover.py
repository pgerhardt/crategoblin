"""Finding and cutting out the front cover, offline on drawn frames."""
import cv2
import numpy as np

from crategoblin.identify import cover


def frame(quad, h=1600, w=900):
    img = np.full((h, w, 3), 200, np.uint8)
    cv2.fillConvexPoly(img, np.array(quad, np.int32), (30, 60, 200))
    cv2.putText(img, "LP", tuple(np.array(quad).mean(0).astype(int)), cv2.FONT_HERSHEY_SIMPLEX,
                4, (255, 255, 255), 8)
    return img


def test_find_quad_finds_a_tilted_cover_and_straightens_it_square():
    quad = [(120, 620), (800, 660), (780, 1330), (100, 1300)]
    q = cover.find_quad(frame(quad), {})
    assert q is not None and np.abs(q - np.array(quad)).max() < 25
    sq = cover.straighten(frame(quad), q)
    assert sq.shape[0] == sq.shape[1] and sq.shape[0] > 600
    assert sq[sq.shape[0] // 2, 20].tolist() == [30, 60, 200]      # all cover, no shelf


def test_find_quad_gives_none_without_a_cover():
    assert cover.find_quad(np.full((1600, 900, 3), 200, np.uint8), {}) is None
    sliver = [(100, 700), (800, 700), (800, 760), (100, 760)]     # not cover-shaped
    assert cover.find_quad(frame(sliver), {}) is None


def test_corners_from_answer_accepts_points_or_a_box_and_rejects_nonsense():
    shape = (2000, 1000, 3)
    pts = '```json {"corners": [[100, 400], [900, 420], [880, 780], [120, 760]]} ```'
    q = cover.corners_from_answer(pts, shape)
    assert q is not None and q[1].tolist() == [900.0, 840.0]
    box = '{"corners": [[22, 487, 919, 784], [22, 487, 919, 784]]}'
    assert cover.corners_from_answer(box, shape)[2].tolist() == [919.0, 1568.0]
    for bad in ('{"corners": []}', "no idea", '{"corners": [[1, 2], [3, 4]]}',
                '{"corners": [[156, 462], [995, 657], [995, 657], [156, 462]]}',  # a line
                '{"corners": [[0, 0], [50, 0], [50, 50], [0, 50]]}'):             # tiny
        assert cover.corners_from_answer(bad, shape) is None


def test_cut_keeps_full_resolution_and_stays_inside_the_frame():
    img = np.zeros((2160, 3840, 3), np.uint8)
    q = np.array([[100, 500], [3000, 520], [3000, 2100], [100, 2100]], np.float32)
    c = cover.cut(img, q, 0.05)
    assert c.shape[1] > 2900 and c.shape[0] <= 2160


def test_straighten_frame_only_for_a_tilted_sane_quadrilateral():
    img = frame([(120, 620), (800, 660), (780, 1330), (100, 1300)])
    tilted = np.array([(120, 620), (800, 660), (780, 1330), (100, 1300)], np.float32)
    box = np.array([(100, 600), (800, 600), (800, 1300), (100, 1300)], np.float32)
    assert cover.straighten_frame(img, tilted, {}) is not None
    assert cover.straighten_frame(img, box, {}) is None              # nothing to straighten
    bent = np.array([(100, 600), (800, 600), (450, 650), (100, 1300)], np.float32)
    assert cover.straighten_frame(img, bent, {}) is None             # not a cover outline


def test_make_thumbs_straightens_good_corners_and_leaves_the_rest_plain(tmp_path):
    import json

    img = frame([(120, 620), (800, 660), (780, 1330), (100, 1300)])
    for n in ("crop_a.jpg", "crop_b.jpg"):
        cv2.imwrite(str(tmp_path / n), img)
    (tmp_path / "ranked.json").write_text(json.dumps(
        [{"crop": "crop_a.jpg"}, {"crop": "crop_b.jpg"}, {"crop": "crop_a.jpg"}, {}]))
    good = '{"corners": [[133, 388], [889, 413], [867, 831], [111, 813]]}'

    def ask(path, prompt):
        assert prompt == cover.CORNERS_PROMPT
        return good if path.name == "crop_a.jpg" else '{"corners": []}'

    done = cover.make_thumbs(tmp_path, ask, 48, {})
    assert done == {"crop_a.jpg": "straight", "crop_b.jpg": "plain"}
    th = cv2.imread(str(tmp_path / "covers" / "crop_a.jpg"))
    assert th.shape == (48, 48, 3) and abs(int(th[24, 4][2]) - 200) < 30   # cover to the edge
    assert not (tmp_path / "covers" / "crop_b.jpg").exists()
    assert json.loads((tmp_path / "covers" / "index.json").read_text()) == done


def test_a_record_is_pictured_by_its_view_with_the_larger_cover(tmp_path):
    """The crop the list uses shows the record before fallen over this one's lower half; a
    glimpse a moment earlier shows it whole (283205C9 0:28, Helen Reddy behind Allan Sherman)."""
    import json

    for n in ("own.jpg", "whole.jpg", "same.jpg", "alone.jpg"):
        cv2.imwrite(str(tmp_path / n), np.full((1600, 900, 3), 90, np.uint8))
    (tmp_path / "predictions.json").write_text(json.dumps(
        [{"t": 28.0, "crop": "own.jpg"}, {"t": 27.4, "crop": "whole.jpg", "glimpse": True},
         {"t": 40.0, "crop": "alone.jpg"}, {"t": 41.0, "crop": "same.jpg"}]))
    (tmp_path / "predictions_vlm.json").write_text(json.dumps(
        [{"t": 28.0, "crop": "own.jpg", "title": "A", "glimpse_crops": ["whole.jpg"]},
         {"t": 41.0, "crop": "alone.jpg", "title": "B", "merged_t": [41.0]}]))
    box = {"own.jpg": (500, 700), "whole.jpg": (300, 800), "same.jpg": (300, 620),
           "alone.jpg": (300, 600)}

    def ask(crop, prompt):
        a, b = box[crop.name]
        return json.dumps({"corners": [[100, a], [900, a], [900, b], [100, b]]})

    cfg = {"min_area": 0.1, "pick_gain": 1.25}
    got = cover.pick_pictures(tmp_path, ask, cfg, ["own.jpg", "alone.jpg"])
    assert got == {"own.jpg": "whole.jpg"}  # the other's second view is hardly larger
    assert cover.picture_of(tmp_path, "own.jpg") == "whole.jpg"
    assert cover.picture_of(tmp_path, "alone.jpg") == "alone.jpg"
    assert cover.pick_pictures(tmp_path, ask, {**cfg, "pick_gain": 0}, ["own.jpg"]) == {}
