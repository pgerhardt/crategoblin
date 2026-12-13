import io
import json

from PIL import Image

from crategoblin.price import art


class FakeClient:
    def __init__(self, rels):
        self.rels = rels

    def release(self, rid):
        return self.rels[str(rid)]


def jpeg(w=300, h=200):
    b = io.BytesIO()
    Image.new("RGB", (w, h), (200, 30, 30)).save(b, "JPEG")
    return b.getvalue()


def test_art_only_for_sure_records_and_downloaded_once(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    recs = [{"kind": "master", "id": "1", "common_ids": ["11"], "check": False},
            {"kind": "release", "id": "22", "check": False},
            {"kind": "master", "id": "3", "common_ids": ["33"], "check": True},
            {"kind": "release", "id": "44", "check": False}]
    (run / "ranked.json").write_text(json.dumps(recs))
    rels = {"11": {"images": [{"type": "secondary", "uri": "u/b"}, {"type": "primary", "uri": "u/a"}]},
            "22": {"images": [{"type": "secondary", "uri": "u/c"}]},
            "33": {"images": [{"type": "primary", "uri": "u/d"}]},
            "44": {"images": []}}
    got, waits = [], []
    out = art.run(run, FakeClient(rels), {"spacing_seconds": 1.0}, tmp_path / "art", 144,
                  fetch=lambda u: got.append(u) or jpeg(), sleep=waits.append, log=lambda s: None)
    assert out == {"master-1": "11", "release-22": "22"}     # not the unsure one, not 44
    assert got == ["u/a", "u/c"] and waits == [1.0]
    assert Image.open(tmp_path / "art" / "11-t.jpg").size == (144, 144)
    again = art.run(run, FakeClient(rels), {}, tmp_path / "art", 144,
                    fetch=lambda u: 1 / 0, log=lambda s: None)   # kept on disk: no download
    assert again == out
    merged = art.merge([dict(r) for r in recs], run)
    assert [r.get("art") for r in merged] == ["11", "22", None, None]
    thumbed = art.merge([{**recs[0], "check": True}], run)      # the owner's thumbs-down
    assert "art" not in thumbed[0]


def test_not_a_picture_keeps_the_still(tmp_path):
    assert not art.save(b"<html>nope</html>", tmp_path / "1.jpg", 600, 144)
