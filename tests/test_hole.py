"""What shows through a 45's centre hole is the record underneath (IMG_5966 0:04.8): it is
painted over before the label is read."""
import cv2
import numpy as np

from crategoblin.identify import labelcrop


def label(hole_r=90):
    img = np.full((1200, 900, 3), 60, np.uint8)
    cv2.circle(img, (450, 600), 400, (15, 15, 15), -1)
    cv2.circle(img, (450, 600), 210, (40, 140, 230), -1)
    cv2.circle(img, (450, 600), hole_r, (230, 230, 230), -1)
    cv2.putText(img, "OTHER", (395, 612), 0, 1.1, (0, 0, 0), 3)
    return img


def test_the_centre_hole_is_found_and_painted_over(tmp_path):
    at = labelcrop.hole(label())
    assert at and abs(at[0] - 450) < 8 and abs(at[1] - 600) < 8 and abs(at[2] - 90) < 8
    f = tmp_path / "c.jpg"
    cv2.imwrite(str(f), label())
    out = labelcrop.filled(f)
    assert out != f and labelcrop.filled(f) == out
    middle = cv2.imread(str(out))[560:640, 400:500]
    assert int(middle.max()) - int(middle.min()) < 12  # no lettering left


def test_a_frame_with_no_big_hole_is_read_as_it_is(tmp_path):
    f = tmp_path / "c.jpg"
    cv2.imwrite(str(f), np.full((1200, 900, 3), 60, np.uint8))
    assert labelcrop.hole(label(hole_r=14)) is None  # an LP-sized hole
    assert labelcrop.filled(f) == f
