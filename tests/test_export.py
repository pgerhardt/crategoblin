import csv

import pytest

np, cv2 = pytest.importorskip("numpy"), pytest.importorskip("cv2")

from crategoblin import export


def rec(t, crop, **k):
    return {"t": t, "crop": crop, "kind": "master", "id": "7", "artist": "A/B", "title": "C?", **k}


def test_kept_files_are_copied_and_only_the_missing_fetched(tmp_path):
    run, art, covers = (tmp_path / n for n in ("run", "art", "covers"))
    for d in (run, art, covers):
        d.mkdir()
    big = (np.random.default_rng(1).random((64, 36, 3)) * 255).astype(np.uint8)
    big = cv2.resize(big, (360, 640), interpolation=cv2.INTER_CUBIC)
    cv2.imwrite(str(run / "crop_0000_0001.0s.jpg"), big)
    cv2.imwrite(str(run / "crop_0001_0002.0s.jpg"), big[::4, ::4])
    (covers / "master-7.jpg").write_bytes(b"kept")
    (covers / "new.jpg").write_bytes(b"new")
    recs = [rec(62.0, "crop_0001_0002.0s.jpg", id="8"), rec(1.0, "crop_0000_0001.0s.jpg"),
            rec(70.0, "gone.jpg", check=True)]
    asked, at = [], []

    def fetch(kind, rid):
        asked.append((kind, rid))
        return covers / "new.jpg"

    def frame(t):
        at.append(t)
        if t > 60:
            raise ValueError("past the end")
        return big[:, :, ::-1]

    n = export.export(recs, run, "j", tmp_path / "out", art, covers, fetch, frame, 600, "http://x")
    text = (tmp_path / "out/index.csv").read_text(encoding="utf-8-sig")
    rows = list(csv.DictReader(text.splitlines()))
    assert asked == [("master", "8")]                       # not the kept one, not the unsure one
    assert [r["picture"] for r in rows] == ["kept picture", "frame taken again from the video",
                                            "no picture"]
    assert rows[0]["file"] == "001_0m01s_A B - C.jpg" and rows[1]["pixels"] == "360x640"
    assert (tmp_path / "out" / rows[0]["cover file"]).read_bytes() == b"kept"
    assert (tmp_path / "out" / rows[1]["cover file"]).read_bytes() == b"new"
    assert rows[2]["cover file"] == "" and "unsure" in rows[2]["cover"]
    assert rows[1]["app link"] == "http://x/jobs/j/results#rec=j/62.0"
    assert (n["covers"], n["fetched"], n["stills"], n["unsure"]) == (2, 1, 2, 1)
    with pytest.raises(FileExistsError):                    # nothing is written over
        export.export(recs, run, "j", tmp_path / "out", art, covers)


def test_a_release_row_takes_its_own_pressings_cover_first(tmp_path):
    for n in ("5.jpg", "9.jpg", "release-5.jpg", "master-7.jpg"):
        (tmp_path / n).touch()
    def kept(**r):
        f = export.kept_cover(r, tmp_path, tmp_path)
        return f and f.name
    assert kept(kind="release", id=5) == "5.jpg"
    assert kept(kind="master", id="7", common_ids=[9]) == "master-7.jpg"
    assert kept(kind="master", id="6", common_ids=[9]) == "9.jpg"
    assert kept(kind="master", id="6") is None
