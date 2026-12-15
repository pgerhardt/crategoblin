"""45s mode: a job uploaded as a stack of 7-inch singles (jobs.kind = '45')."""
import base64
import json
import sqlite3

from fastapi.testclient import TestClient

from crategoblin import config, evalscore
from crategoblin.identify import catalog, claude, vlm
from crategoblin.web.app import create_app
from crategoblin.web.worker import job_env

CFG = {"web": {"data_dir": "web", "chunk_mb": 10, "max_upload_mb": 5, "poll_seconds": 2,
               "thumb_px": 40, "max_active_jobs": 9}}
B64 = lambda s: base64.b64encode(s.encode()).decode()


def test_singles_tables_apply_to_45s_jobs_only():
    cfg = config.load(config.DEFAULT_PATH)
    lp, s = config.for_kind(cfg, "lp"), config.for_kind(cfg, "45")
    assert lp is cfg and lp["formats"]["allowed"] == ["LP"]
    assert s["kind"] == "45" and s["formats"]["allowed"] == ['7"']
    assert s["vlm"]["prompt"] == "label" and s["vlm"]["catno_first"]
    assert s["vlm"]["model"] == cfg["vlm"]["model"]        # other keys kept
    assert not s["good_listen"]["enabled"] and cfg["good_listen"]["enabled"]
    assert s["video"]["merge_threshold"] != cfg["video"]["merge_threshold"]
    assert s["identify"]["merge_by_catno"] and not cfg["identify"].get("merge_by_catno")


def test_the_environment_names_the_kind(monkeypatch, tmp_path):
    monkeypatch.setenv("CG_KIND", "45")
    assert "CG_KIND" not in job_env(type("J", (), {"kind": "lp"})())
    assert job_env(type("J", (), {"kind": "45"})())["CG_KIND"] == "45"
    assert config.load()["formats"]["allowed"] == ['7"']
    monkeypatch.delenv("CG_KIND")
    assert config.load()["formats"]["allowed"] == ["LP"]


def test_an_upload_says_its_kind(tmp_path):
    c = TestClient(create_app(CFG, tmp_path, lambda *a: None, start_worker=False))
    kinds = {}
    for meta in ("45", "lp", "", "78"):
        h = {"Tus-Resumable": "1.0.0", "Upload-Length": "10",
             "Upload-Metadata": f"filename {B64(f'IMG_{meta or 1}.MOV')}"
             + (f",kind {B64(meta)}" if meta else "")}
        r = c.post("/files", headers=h)
        assert r.status_code == 201, r.text
        kinds[meta] = r.headers["X-Job"]
    db = sqlite3.connect(tmp_path / "web" / "jobs.db")
    got = dict(db.execute("select id, kind from jobs").fetchall())
    assert [got[kinds[k]] for k in ("45", "lp", "", "78")] == ["45", "lp", "lp", "lp"]
    page = c.get("/upload").text
    assert "IMG_45 · 45s" in page
    # the switch is on the page, unchecked unless this phone remembered it (shown, not hidden)
    box = page[page.index('id="kind45"') - 40:page.index('id="kind45"') + 20]
    assert 'type="checkbox"' in box and "checked" not in box and "hidden" not in box
    assert "45s: a stack of 7-inch singles" in page


def tiny_catalog(tmp_path):
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.executescript(catalog.SCHEMA)
    con.executemany("INSERT INTO releases VALUES (?,?,?,?,?,?,?,?,?)", [
        (1, None, "Billy Joe Royal", "Down In The Boondocks / Oh, What A Night", "Columbia",
         "4-43305", "US", 1965, '7"'),
        (2, None, "Someone Else", "Another Song / B", "Okeh", "4-43305", "US", 1966, '7"'),
        (3, None, "Billy Joe Royal", "Down In The Boondocks", "Columbia", "CS 9203", "US",
         1965, "LP")])
    con.execute("INSERT INTO releases_fts(releases_fts) VALUES ('rebuild')")
    con.commit()
    con.close()
    return catalog.Catalog(db, ['7"'])


def test_a_catalog_number_finds_the_pressing_on_its_label(tmp_path):
    cat = tiny_catalog(tmp_path)
    ids = lambda catno, label="": [c.id for c in catalog.by_catno(cat, catno, label)]
    assert ids("4-43305", "Columbia") == [1]
    assert sorted(ids("4-43305")) == [1, 2]
    assert ids("443305", "Columbia") == [1]       # the dash not read
    assert ids("4 43305", "COLUMBIA RECORDS") == [1]
    assert ids("CS 9203") == []                   # an LP: not a 7-inch
    assert ids("43") == [] and ids("") == []
    assert ids("4-43305-A", "Columbia") == [1]    # the side letter pressed after the number
    assert ids("4-43305 B", "Columbia") == [1]


def test_a_label_reading_is_matched_by_number_then_by_side(tmp_path):
    cat = tiny_catalog(tmp_path)
    cfg = {**config.for_kind(config.load(config.DEFAULT_PATH), "45")["vlm"]}
    read = {"is_record": True, "artist": "Billy Joe Royal", "title": "Down In The Boondocks",
            "label": "Columbia", "catalog_number": "4-43305", "other_text": ""}
    got = vlm.candidates_for(cat, read, [], cfg)
    assert got and (got[0].kind, got[0].id) == ("release", 1)
    side = catalog.Candidate("release", 1, "Billy Joe Royal",
                             "Down In The Boondocks / Oh, What A Night", 1965, 0.0)
    assert vlm.title_fits(read, side, 85, sides=True)
    assert vlm.title_fits({**read, "title": "Oh, What A Night"}, side, 85, sides=True)
    assert not vlm.title_fits({**read, "title": "Hush"}, side, 85, sides=True)
    assert vlm.extract_prompt(cfg) == vlm.SINGLES_EXTRACT_PROMPT
    assert vlm.extract_prompt({}) == vlm.EXTRACT_PROMPT
    assert "A-side / B-side" in vlm.verify_prompt([side], cfg)
    assert "centre label" in claude.prompt_for([side], cfg)
    assert "centre label" not in claude.prompt_for([side], {})


def test_cg_eval_takes_a_45s_key(tmp_path):
    key = tmp_path / "45s.csv"
    key.write_text("t_start,t_end,artist,title,alt_artist,alt_title,label,catno,master_id,"
                   "confidence,notes,release_id\n"
                   "1.0,2.0,Billy Joe Royal,Down In The Boondocks,,,Columbia,4-43305,,high,,1\n"
                   "3.0,4.0,The Monkees,I'm A Believer,,,Colgems,66-1002,,high,,\n")
    truth = evalscore.load_truth(key)
    assert truth[0].release_id == "1"
    by_id = {"t": 1.5, "artist": "Billy Joe Royal", "title": "x", "release_id": "1"}
    other = {**by_id, "release_id": "2", "title": "Down In The Boondocks / Oh, What A Night"}
    assert evalscore.same_record(truth[0], by_id)
    assert not evalscore.same_record(truth[0], other)      # another pressing named
    b_side = {"t": 3.5, "artist": "The Monkees", "title": "(I'm Not Your) Steppin' Stone / "
              "I'm A Believer"}
    assert evalscore.same_record(truth[1], b_side)
    assert not evalscore.same_record(truth[1], {**b_side, "title": "Daydream Believer / X"})
    (tmp_path / "p.json").write_text(json.dumps([by_id, b_side]))
    r = evalscore.score(truth, evalscore.load_predictions(tmp_path / "p.json"))
    assert r.right == 2 and r.wrong == 0


def test_the_details_show_the_catalog_number(tmp_path):
    from test_ratings import done_job

    app, c, job, recs = done_job(tmp_path)
    recs[0]["catno"] = "4-43305"
    (app.state.store.run_dir(job) / "ranked.json").write_text(json.dumps(recs))
    page = c.get(f"/jobs/{job}/results").text
    assert "Catalog no." in page and "4-43305" in page


def test_a_jobs_kind_can_be_corrected(tmp_path):
    from test_ratings import done_job

    app, c, job, _ = done_job(tmp_path)
    s = app.state.store
    page = c.get(f"/jobs/{job}/results").text
    assert 'value="as45">Re-run as 45s' in page
    r = c.post(f"/jobs/{job}/rerun", content="what=as45", follow_redirects=False)
    assert r.status_code == 303
    j = s.get(job)
    assert (j.kind, j.status, j.rerun) == ("45", "queued", "full")
    # a job still waiting its turn just changes kind (no re-run)
    s.update(job, status="queued", rerun="")
    assert "These are LPs" in c.get(f"/jobs/{job}").text
    c.post(f"/jobs/{job}/rerun", content="what=aslp", follow_redirects=False)
    j = s.get(job)
    assert (j.kind, j.status, j.rerun) == ("lp", "queued", "")
    assert c.post(f"/jobs/{job}/rerun", content="what=as78").status_code == 400


def test_neighbours_with_one_label_number_are_one_single():
    from crategoblin.identify import merge

    def e(t, catno, name=None):
        d = {"t": t, "vlm_read": {"catalog_number": catno}}
        if name:
            d.update(artist=name, title="Song", master_id=name, method="vlm")
        return d

    got = merge.merge_adjacent([e(1.0, "ED 2124"), e(1.6, "ED-2124", "A"), e(2.2, "ED2124", "B"),
                                e(3.0, "ED 2125", "C"), e(9.0, "ED 2125", "C")],
                               max_gap=3.0, absorb_unnamed=False, by_catno=True)
    assert [(x.get("artist"), sorted([x["t"], *x.get("merged_t", [])])) for x in got] == [
        ("A", [1.0, 1.6, 2.2]), ("C", [3.0]), ("C", [9.0])]   # far apart: two copies
    plain = merge.merge_adjacent([e(1.0, "ED 2124", "A"), e(1.6, "ED 2124", "B")], 3.0, False)
    assert len(plain) == 2                                     # LP jobs: unchanged


def test_a_prompt_echo_is_not_a_catalog_number(tmp_path):
    class Echo:
        def ask(self, crop, prompt):
            return '{"is_record": true, "title": "X", "catalog_number": "4-43305"}'

    assert vlm.read_crop(Echo(), tmp_path / "c.jpg", {"prompt": "label"})["catalog_number"] == ""
    # the examples stay in the prompt (reads were better with them, 2026-12-12): an echo is dropped
    for x in ("4-43305", "F-4142"):
        assert x in vlm.SINGLES_EXTRACT_PROMPT and catalog._plain_catno(x) in vlm.PROMPT_ECHOES


def test_catalog_number_and_label_skip_the_title_check(tmp_path):
    cat = tiny_catalog(tmp_path)
    cfg = config.for_kind(config.load(config.DEFAULT_PATH), "45")["vlm"]
    read = {"is_record": True, "artist": "Billy Joe Royal", "title": "Hush",   # a song not in the title
            "label": "Columbia", "catalog_number": "4-43305", "other_text": ""}
    got = vlm.candidates_for(cat, read, [], cfg)
    assert got[0].exact and got[0].id == 1
    assert not vlm.candidates_for(cat, {**read, "label": ""}, [], cfg)   # no label read: gated
    assert not vlm.candidates_for(cat, read, [], {**cfg, "catno_label_exact": False})


def test_a_45_named_from_a_song_title_alone_waits_when_the_label_disagrees():
    from crategoblin.price.rank import Priced, label_doubt

    def p(artist, title, read, catnos, names=()):
        q = Priced(1.0, artist, title, "release", "1")
        q.reads, q.catno, q.catnos, q.names = [read], read.get("catalog_number", ""), catnos, list(names)
        return q
    # the same song by someone else, another catalog number: wait
    tango = p("Les Baxter & His Orchestra", "The Moon Was Yellow / Romantic Rio",
              {"artist": "Tango Orchestra", "title": "The Moon Was Yellow", "catalog_number": "EBF-182"},
              ["45 CG36"])
    assert label_doubt(tango) == "catalog number and artist on the label differ"
    # an EP filed under its album: a song on the label is one of its tracks: sure
    ep = p("Glenn Miller And His Orchestra", "The Glenn Miller Story Vol.2",
           {"artist": "The Universal International Orchestra", "title": "Pennsylvania 6-5000",
            "catalog_number": "ED 2125"}, ["ED 2125"], ["Pennsylvania 6-5000", "Moonlight Serenade"])
    assert label_doubt(ep) == ""
    # the catalog number alone, nothing else read on the label agrees: wait
    alone = p("Somebody", "Other Song", {"artist": "Nobody Known", "title": "Different Words",
                                         "catalog_number": "45-123"}, ["45-123"])
    assert label_doubt(alone) == "catalog number only"
    # a right match: artist agrees
    right = p("Teresa Brewer", "Ricochet / Till I Waltz Again With You",
              {"artist": "Teresa Brewer", "title": "Ricochet", "catalog_number": "9-61043"}, ["9-61043"])
    assert label_doubt(right) == ""


def test_labels_are_read_while_ocr_runs(tmp_path):
    import json as _json

    from crategoblin.identify import vlm

    (tmp_path / "predictions.json").write_text(_json.dumps([{"t": 1.0, "crop": "a.jpg"},
                                                            {"t": 2.0, "crop": "b.jpg"}]))
    from PIL import Image

    for i, n in enumerate(("a.jpg", "b.jpg")):
        Image.new("RGB", (40, 30), (i * 90, 10, 10)).save(tmp_path / n)
    asked = []
    cfg = {"model": "m", "answer_cache": str(tmp_path / "answers"), "workers": 2, "prompt": "label"}
    n = vlm.read_all(tmp_path, cfg, transport=lambda msgs, c: asked.append(1) or "{}")
    assert n == 2 and len(asked) == 2
    again = vlm.Client(cfg, tmp_path / "vlm_cache", transport=lambda m, c: 1 / 0)
    assert again.ask(tmp_path / "a.jpg", vlm.extract_prompt(cfg)) == "{}"   # cached for identify


def test_a_label_reading_artist_and_one_side_is_a_strong_match():
    from crategoblin import config
    from crategoblin.price import confidence as conf

    e = {"method": "ocr", "score": 82.8, "runner_up_score": 62.5, "artist": "Ronnie Self",
         "title": "Ain't I'm A Dog / Rocky Road Blues",
         "ocr_text": "ROCKY | ROAD BLUES | COLUMBIA | - B. Monroe | 45 RPM | RONNIE SELF"}
    cfg = config.load()
    singles, lp = config.for_kind(cfg, "45")["confidence"], cfg["confidence"]
    assert conf.confidence(e, 1, singles) == (1.0, [])
    assert conf.confidence(e, 1, lp)[1] == ["weak text match"]       # LPs unchanged
    other = {**e, "ocr_text": "ROCKY | COLUMBIA | 45 RPM | RONNIE SELF"}
    assert conf.confidence(other, 1, singles)[1] == ["weak text match"]  # no side's title


def test_the_catalog_number_read_off_the_label_alone_outvotes_the_frames(tmp_path):
    import cv2
    import numpy as np

    from crategoblin.identify import labelcrop
    con = sqlite3.connect(tmp_path / "b.db")
    con.executescript(catalog.SCHEMA)
    con.execute("INSERT INTO releases VALUES (?,?,?,?,?,?,?,?,?)",
                (4, None, "Bell Singer", "A Song", "Bell", "45-150", "US", 1968, '7"'))
    con.execute("INSERT INTO releases_fts(releases_fts) VALUES ('rebuild')")
    con.commit()
    con.close()
    cat = catalog.Catalog(tmp_path / "b.db", ['7"'])
    cfg = {**config.for_kind(config.load(config.DEFAULT_PATH), "45")["vlm"]}
    read = {"is_record": True, "artist": "Bell Singer", "title": "A Song",
            "label": "Bell", "catalog_number": "Bell 45-159", "other_text": ""}  # misread
    turns = [{"label": "Bell", "catalog_number": n}
             for n in ("45-150", "Bell 45-150", "", "45-150")]
    got = vlm.vote_catno(cat, read, turns, cfg)
    assert got["catalog_number"] == "45-150" and got["catalog_number_read"] == "Bell 45-159"
    # a number most turns agree on but that is not on that label in the catalog: no change
    assert vlm.vote_catno(cat, read, [{"catalog_number": "9-99999"}] * 4, cfg) == read
    assert vlm.vote_catno(cat, read, [], cfg) == read
    # the label circle is found in a frame and cut out in four turns
    img = np.full((600, 800, 3), 40, np.uint8)
    img = cv2.GaussianBlur(cv2.circle(img, (420, 300), 180, (230, 230, 230), -1), (5, 5), 0)
    cv2.imwrite(str(tmp_path / "crop.jpg"), img)
    x, y, r = labelcrop.find(img)
    assert abs(x - 420) < 15 and abs(y - 300) < 15 and abs(r - 180) < 20
    assert len(labelcrop.crops(tmp_path, "crop.jpg")) == 4


def test_a_title_alone_is_no_match_on_another_companys_label(tmp_path):
    """"The Pick Of The Country" read on an RCA Victor cover, no artist: the RCA compilation,
    not Roy Drusky's album of that name on Mercury (IMG_5926 1:06)."""
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.executescript(catalog.SCHEMA)
    con.executemany("INSERT INTO releases VALUES (?,?,?,?,?,?,?,?,?)", [
        (1, None, "Roy Drusky", "The Pick Of The Country", "Mercury", "SRW 1", "US", 1966, "LP"),
        (2, None, "Various", "The Pick Of The Country", "RCA Victor", "LPM 2", "US", 1963, "LP"),
        (3, None, "Elvis Presley", "Elvis", "RCA Victor", "LPM 3", "US", 1956, "LP")])
    con.execute("INSERT INTO releases_fts(releases_fts) VALUES ('rebuild')")
    con.commit()
    con.close()
    cat, cfg = catalog.Catalog(db, ["LP"]), config.load(config.DEFAULT_PATH)["vlm"]
    read = {"is_record": True, "artist": "", "title": "The Pick Of The Country",
            "label": "RCA VICTOR", "catalog_number": "", "other_text": ""}
    ids = lambda d: [c.id for c in vlm.candidates_for(cat, d, [], cfg)]
    assert ids(read) == [2]
    assert sorted(ids({**read, "label": "Stereophonic"})) == [1, 2]  # no label's name
    assert sorted(ids({**read, "label": ""})) == [1, 2]
    # a label no record of that title is on is a misread ("COLUMBIA" for Capitol): no help
    assert sorted(ids({**read, "label": "Columbia"})) == [1, 2]


def test_a_printed_number_and_title_name_a_cover_whose_artist_was_misread(tmp_path):
    """IMG_5962 0:02 "STAGECOACH", "A Martin Rackin Production", S/6077 read as 5/6077; and
    IMG_5960 0:07 "Lonesome Country" by "Crazy Katman", ABCS-618."""
    db = tmp_path / "c.db"
    con = sqlite3.connect(db)
    con.executescript(catalog.SCHEMA)
    con.executemany("INSERT INTO releases VALUES (?,?,?,?,?,?,?,?,?)", [
        (1, None, "Jerry Goldsmith", "Stagecoach (Original Motion Picture Score)", "Mainstream",
         "S/6077", "US", 1966, "LP"),
        (2, None, "Curly Putman", "Lonesome Country Of Curly Putman", "ABC", "ABCS-618", "US",
         1967, "LP"),
        (3, None, "Somebody", "Another Record", "X", "T2107", "US", 1964, "LP")])
    con.execute("INSERT INTO releases_fts(releases_fts) VALUES ('rebuild')")
    con.commit()
    con.close()
    cat, cfg = catalog.Catalog(db, ["LP"]), config.load(config.DEFAULT_PATH)["vlm"]

    def ids(d, *texts):
        return [c.id for c in vlm.number_hits(cat, d, [{"text": t, "conf": 0.9} for t in texts],
                                              cfg)]
    assert ids({"artist": "A Martin Rokin Production", "title": "STAGECOACH"}, "5/6077",
               "ORIGINAL MOTION PICTURE SCORE", "MAINSTREAM") == [1]
    assert ids({"artist": "Crazy Katman", "title": "Lonesome Country"}, "T2107",
               "STEREO ABCS-618") == [2]
    assert ids({"artist": "Crazy Katman", "title": "Country"}, "STEREO ABCS-618") == []
