"""Cover-model prep (docs/cover-model-plan.md): distortions and the test split, offline."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eval.cover_model import distort, pairs
from eval.cover_model.fetch_caa import discogs_url


def scan():
    img = np.zeros((300, 300, 3), np.uint8)
    cv2.rectangle(img, (40, 40), (260, 260), (30, 160, 220), -1)
    cv2.putText(img, "LP", (100, 180), cv2.FONT_HERSHEY_SIMPLEX, 3, (255, 255, 255), 6)
    return img


def test_distort_is_seeded_square_and_changes_the_picture():
    a = distort.distort(scan(), np.random.default_rng(3))
    b = distort.distort(scan(), np.random.default_rng(3))
    c = distort.distort(scan(), np.random.default_rng(4))
    assert a.shape == (256, 256, 3) and a.dtype == np.uint8
    assert np.array_equal(a, b) and not np.array_equal(a, c)
    clean = cv2.resize(scan(), (256, 256))
    assert np.abs(a.astype(int) - clean).mean() > 5


def test_every_distortion_runs_on_odd_sizes():
    rng = np.random.default_rng(0)
    cfg = {k: 1.0 for k in distort.DEFAULTS if k.startswith("p_")}
    for s in range(20):
        img = np.random.default_rng(s).integers(0, 255, (97 + s, 131, 3), dtype=np.uint8)
        assert distort.distort(img, rng, cfg).shape == (256, 256, 3)


def crates(tmp_path):
    jobs = tmp_path / "jobs"
    for j in ("job1", "job2", "job3"):
        run = jobs / j / "run"
        run.mkdir(parents=True)
        rows, amap = [], {}
        for i in range(4):
            crop = f"crop_{i:04d}_{i:04d}.0s.jpg"
            (run / crop).write_bytes(b"x")
            rows.append({"t": float(i), "kind": "master", "id": f"{j}{i}", "crop": crop,
                         "check": i == 3})
            if i < 3:
                amap[f"master-{j}{i}"] = f"{j}{i}"
        (run / "ranked.json").write_text(json.dumps(rows))
        (run / "art.json").write_text(json.dumps(amap))
    art = tmp_path / "art"
    art.mkdir()
    for k in ("job10", "job11", "job20"):
        (art / f"{k}.jpg").write_bytes(b"x")
    return jobs, art


def test_test_set_is_frozen_and_its_videos_never_train(tmp_path):
    jobs, art = crates(tmp_path)
    f = tmp_path / "test.json"
    t = pairs.freeze_test(jobs, art, f, n=2, n_out=1)
    assert len(t["queries"]) == 3 and f.exists()
    (art / "job30.jpg").write_bytes(b"x")  # the index grows; the test does not change
    assert pairs.freeze_test(jobs, art, f, n=2, n_out=1) == t
    p = pairs.train_pairs(jobs, t, {})
    assert p and not {Path(x["crop"]).parts[-3] for x in p} & set(t["jobs"])
    assert all(not x["key"].endswith("3") for x in p)  # unsure rows are not positives


def test_verdicts_weigh_pairs(tmp_path):
    jobs, _art = crates(tmp_path)
    t = {"jobs": [], "queries": []}
    p = pairs.train_pairs(jobs, t, {("job1", "0.0"): 1, ("job1", "1.0"): -1})
    by = {x["key"]: x["weight"] for x in p}
    assert by["job10"] == 2 and "job11" not in by and by["job12"] == 1


def test_discogs_keys_map_to_musicbrainz_lookups():
    assert discogs_url("m42") == ("release-group", "https://www.discogs.com/master/42")
    assert discogs_url("42") == ("release", "https://www.discogs.com/release/42")


def test_the_dump_keeps_only_discogs_master_links(tmp_path):
    import io
    import json as js
    import tarfile

    from eval.cover_model import mb_map
    rows = [{"id": "rg-1", "relations": [{"url": {"resource": "https://www.discogs.com/master/42"}}]},
            {"id": "rg-2", "relations": [{"url": {"resource": "https://www.discogs.com/release/7"}}]},
            {"id": "rg-3", "relations": [{"url": {"resource": "https://www.discogs.com/master/9"}}]},
            {"id": "rg-4", "relations": [{"url": {"resource": "https://www.discogs.com/master/9"}}]},
            {"id": "rg-5", "title": "no links"}]
    data = "\n".join(js.dumps(r) for r in rows).encode()
    src = tmp_path / "release-group.tar.xz"
    with tarfile.open(src, "w:xz") as tar:
        info = tarfile.TarInfo("mbdump/release-group")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    out = tmp_path / "map.tsv"
    mb_map.main([str(src), str(out)])
    assert out.read_text() == "m42\trg-1\n"   # master 9 is linked twice: kept out
