import json
from pathlib import Path

import pytest

from crategoblin.identify import catalog, ocr
from crategoblin.identify.catalog import Candidate

FIX = Path(__file__).parent / "fixtures"
LINES = json.loads((FIX / "ocr_lines.json").read_text())
CFG = {"use_cuda": False, "min_line_conf": 0.6, "min_line_chars": 2, "query_lines": 6,
       "candidates": 30, "fts_candidates": 200, "head_lines": 3, "token_match_ratio": 80,
       "min_query_chars": 4, "min_score": 70, "min_margin": 5}


def test_build_query_tallest_confident_lines_first():
    q = ocr.build_query(LINES["crop_0001_0002.0s.jpg"])
    assert q == "Julian Bream Plays Bach"  # "RCA" is tall but low-confidence
    q = ocr.build_query(LINES["crop_0000_0001.0s.jpg"], max_lines=3)
    assert q == "S.R.O. HERB ALPERT & THE TIJUANA BRASS"


def _c(text, score, id=1):
    artist, title = text.split(" - ")
    return Candidate("master", id, artist, title, None, -1.0, score)


def test_choose_needs_score_and_margin():
    best, runner = ocr.choose([_c("A - B", 95), _c("C - D", 80)], 90, 5)
    assert best.title == "B" and runner == 80
    assert ocr.choose([_c("A - B", 85)], 90, 5)[0] is None            # too low
    assert ocr.choose([_c("A - B", 95), _c("C - D", 93)], 90, 5)[0] is None  # too close


def test_choose_ignores_same_named_duplicates():
    # Two masters with the same artist and title are not rivals.
    best, runner = ocr.choose([_c("A - Bee", 95, 1), _c("A - Bee", 95, 2)], 90, 5)
    assert best.id == 1 and runner is None


@pytest.fixture
def run(tmp_path):
    db = tmp_path / "catalog.db"
    catalog.build(db, FIX / "discogs_masters.xml", FIX / "discogs_releases.xml",
                  log=lambda s: None)
    run = tmp_path / "run"
    run.mkdir()
    preds = [{"t": float(i + 1), "crop": name} for i, name in enumerate(LINES)]
    preds.append({"t": 9.0})  # segmented without a crop
    (run / "predictions.json").write_text(json.dumps(preds))
    (run / ocr.CACHE_NAME).write_text(json.dumps(LINES))  # recorded OCR: no model runs
    con = catalog.connect(db)
    yield run, con
    con.close()


def test_ocr_score_prefers_the_candidate_that_explains_the_headline():
    lines = LINES["crop_0000_0001.0s.jpg"]
    full = ocr.ocr_score(lines, "Herb Alpert & The Tijuana Brass S.R.O.")
    assert full > 90
    assert ocr.ocr_score(lines, "Brass Brass") < 50  # in the text, but explains little of it
    assert ocr.ocr_score(lines, "Herb Alpert & The Tijuana Brass Whipped Cream") < full
    # words OCR ran together still count
    run_together = [{"text": "SOUTHPACIFIC", "conf": 0.9, "height": 50.0}]
    assert ocr.ocr_score(run_together, "South Pacific") == 100


def test_config_has_identify_keys():
    from crategoblin import config
    assert set(CFG) <= set(config.load()["identify"])


def _no_ocr(path):
    raise AssertionError(f"OCR should come from the cache, not run on {path}")


def test_identify_run(run):
    run_dir, con = run
    out = ocr.identify_run(run_dir, con, CFG, ocr=_no_ocr, log=lambda s: None)
    assert len(out) == 5
    herb, bream, vague, blank, nocrop = out
    assert (herb["master_id"], herb["method"]) == ("100", "ocr")
    assert herb["artist"] == "Herb Alpert & The Tijuana Brass" and herb["title"] == "S.R.O."
    assert "HERB ALPERT" in herb["ocr_text"] and herb["score"] >= 90
    assert bream["master_id"] == "300"
    for p in (vague, blank, nocrop):
        assert not {"artist", "title", "master_id", "method"} & set(p)
    assert vague["ocr_text"] == "GREAT SONGS"
    assert nocrop == {"t": 9.0}


def test_identify_run_ocrs_uncached_crops_once(run):
    run_dir, con = run
    (run_dir / ocr.CACHE_NAME).unlink()
    calls = []

    def fake(path):
        calls.append(path.name)
        return LINES[path.name]

    ocr.identify_run(run_dir, con, CFG, ocr=fake, log=lambda s: None)
    assert sorted(calls) == sorted(LINES)
    ocr.identify_run(run_dir, con, CFG, ocr=_no_ocr, log=lambda s: None)  # now cached
