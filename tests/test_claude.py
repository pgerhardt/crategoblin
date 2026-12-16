"""Claude fallback, replayed from recorded replies (no network)."""
import json
import os
import sqlite3
from pathlib import Path

import pytest
from PIL import Image

from crategoblin.identify import catalog, claude

FIX = Path(__file__).parent / "fixtures"
REPLIES = json.loads((FIX / "claude_replies.json").read_text())
CFG = {
    "model": "claude-haiku-5-5", "escalate_model": "claude-sonnet-5-5",
    "max_tokens": 2000, "est_input_tokens": 2500, "image_long_side": 256,
    "effort": {"claude-haiku-5-5": "low", "claude-sonnet-5-5": "medium"},
    "prices": {"claude-haiku-5-5": {"input": 0.10, "output": 0.50},
               "claude-sonnet-5-5": {"input": 2.0, "output": 10.0}},
    "search_candidates": 20, "verify_candidates": 5, "fts_candidates": 200,
    "min_title_ratio": 85, "min_artist_ratio": 85, "min_artist_name_len": 5,
    "min_candidate_score": 30, "retitle_ratio": 90,
}


class Replay:
    def __init__(self, *names):
        self.replies = [REPLIES[n] for n in names]
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, model, kwargs):
        self.calls.append((model, kwargs))
        return self.replies.pop(0)


@pytest.fixture
def con(tmp_path):
    db = tmp_path / "catalog.db"
    catalog.build(db, FIX / "discogs_masters.xml", FIX / "discogs_releases.xml",
                  log=lambda s: None)
    c = catalog.connect(db)
    yield c
    c.close()


@pytest.fixture
def run(tmp_path):
    d = tmp_path / "run"
    d.mkdir()
    Image.new("RGB", (64, 64), "white").save(d / "crop_0001.jpg")
    return d


def entry():
    return {"t": 1.0, "crop": "crop_0001.jpg", "candidates": [],
            "vlm_read": {"is_record": True, "artist": "Kitty Wells", "title": "Singing On Sunday"}}


def test_haiku_names_the_crop_and_is_metered(con, run):
    send = Replay("haiku_pick")
    out, meter = claude.identify_run(run, con, CFG, [entry()], 2.0, send, log=lambda s: None)
    e = out[0]
    assert (e["method"], e["release_id"]) == ("claude-haiku-5-5", "5001")
    assert meter.spent == pytest.approx((1180 * 0.10 + 210 * 0.50) / 1e6)
    model, kwargs = send.calls[0]
    assert model == "claude-haiku-5-5"
    assert "temperature" not in kwargs and "top_p" not in kwargs and "thinking" not in kwargs
    assert kwargs["output_config"]["effort"] == "low"
    # cached: a second run makes no call and costs nothing
    out, meter = claude.identify_run(run, con, CFG, [entry()], 2.0, Replay(), log=lambda s: None)
    assert out[0]["method"] == "claude-haiku-5-5" and meter.spent == 0


def test_unsure_haiku_escalates_to_sonnet(con, run):
    send = Replay("haiku_unsure", "sonnet_pick")
    out, meter = claude.identify_run(run, con, CFG, [entry()], 2.0, send, log=lambda s: None)
    assert [m for m, _ in send.calls] == ["claude-haiku-5-5", "claude-sonnet-5-5"]
    assert out[0]["method"] == "claude-sonnet-5-5"
    assert set(meter.by_model) == {"claude-haiku-5-5", "claude-sonnet-5-5"}


def test_gates_apply_to_claudes_answer(con, run):
    out, _ = claude.identify_run(run, con, CFG, [entry()], 2.0, Replay("haiku_wrong_artist"),
                                 log=lambda s: None)
    assert "method" not in out[0] and out[0]["claude_read"]["rejected"]


def test_refusal_names_nothing(con, run):
    out, _ = claude.identify_run(run, con, CFG, [entry()], 2.0, Replay("refusal"),
                                 log=lambda s: None)
    assert "method" not in out[0]


def test_budget_stops_before_calling(con, run):
    send = Replay("haiku_pick")
    out, meter = claude.identify_run(run, con, CFG, [entry()], 0.0001, send, log=lambda s: None)
    assert send.calls == [] and meter.spent == 0 and "method" not in out[0]


def test_ledger_caps_all_runs_together(con, run, tmp_path):
    ledger = tmp_path / "spend.json"
    ledger.write_text(json.dumps({"usd": 9.9999, "calls": 1}))
    send = Replay("haiku_pick")
    claude.identify_run(run, con, {**CFG, "max_usd_total": 10.0}, [entry()], 2.0, send,
                        ledger=ledger, log=lambda s: None)
    assert send.calls == []


def test_load_env_keeps_existing_values(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("# c\nCG_TEST_A=from_file\nexport CG_TEST_B='quoted'\n")
    monkeypatch.setenv("CG_TEST_A", "already")
    monkeypatch.delenv("CG_TEST_B", raising=False)
    claude.load_env(env)
    assert os.environ["CG_TEST_A"] == "already" and os.environ["CG_TEST_B"] == "quoted"


def test_shared_cache_gives_the_same_answer_in_a_new_run_folder(con, run, tmp_path):
    cfg = {**CFG, "answer_cache": str(tmp_path / "answers.json")}
    out, _ = claude.identify_run(run, con, cfg, [entry()], 2.0, Replay("haiku_pick"),
                                 log=lambda s: None)
    other = tmp_path / "run2"
    other.mkdir()
    (other / "crop_0001.jpg").write_bytes((run / "crop_0001.jpg").read_bytes())
    again, meter = claude.identify_run(other, con, cfg, [entry()], 2.0, Replay(),
                                       log=lambda s: None)
    assert again[0]["release_id"] == out[0]["release_id"] and meter.spent == 0
    # a different picture under the same file name is asked afresh
    Image.new("RGB", (64, 64), "black").save(other / "crop_0001.jpg")
    with pytest.raises(IndexError):
        claude.identify_run(other, con, cfg, [entry()], 2.0, Replay(), log=lambda s: None)


def test_an_unsure_answer_needs_a_word_of_its_title_on_the_cover():
    elo = catalog.Candidate("master", 1, "Electric Light Orchestra", "Out Of The Blue", 1977, 0.0)
    e = {"ocr_text": "RA", "vlm_read": {"artist": "ULTRA", "title": ""}}
    assert not claude.title_seen(e, elo)
    assert claude.title_seen({**e, "ocr_text": "RA | OF THE BLUE"}, elo)


def test_part_of_a_title_two_albums_share_names_neither(monkeypatch):
    def c(i, title):
        return catalog.Candidate("master", i, "Eddy Arnold", title, None, 0.0)
    albums = [c(1, "The Wonderful World Of Eddy Arnold"), c(2, "My World"), c(3, "Cattle Call")]
    monkeypatch.setattr(catalog, "search", lambda *a, **k: albums)
    e = {"ocr_text": "EDDY ARNOLD", "vlm_read": {"artist": "EDDY ARNOLD", "title": "WORLD"}}
    assert claude.rival_title(None, e, albums[0], {})
    assert not claude.rival_title(None, {"ocr_text": "WONDERFUL WORLD"}, albums[0], {})
    assert not claude.rival_title(None, {"ocr_text": "CATTLE"}, albums[2], {})


def test_a_sure_reading_that_spells_out_one_record_names_it(monkeypatch):
    def c(i, artist, title):
        return catalog.Candidate("master", i, artist, title, None, 0.0)
    band = "Stanley Polaski And His Orchestra"
    rows = [c(1, band, "Beer And Pretzel Polkas"), c(2, band, "Polkas"),
            c(3, band, "Polkas Vol. 2")]
    monkeypatch.setattr(catalog, "search", lambda *a, **k: rows)
    e = {"ocr_text": "BEER AND PRETZEL POLKAS"}
    d = {"artist": band, "title": "Polka Party: Beer and Pretzel Polkas", "confident": True}
    assert claude.spelled_record(None, d, e, {}) is rows[0]
    assert claude.spelled_record(None, {**d, "confident": False}, e, {}) is None
    assert claude.spelled_record(None, d, {"ocr_text": "HAWAII"}, {}) is None
    rows[:] = [c(1, "Tchaikovsky, Artur Rodzinski", "Symphony No. 6 Pathetique")]
    d = {"artist": "Tchaikovsky", "title": "Symphony No. 6 Pathetique", "confident": True}
    assert claude.spelled_record(None, d, {"ocr_text": "SYMPHONY PATHETIQUE"}, {}) is None


def test_an_unsure_answer_takes_the_credit_that_was_read():
    def c(i, artist, title="Little Brown Jug"):
        return catalog.Candidate("master", i, artist, title, None, 0.0)
    plain = c(1, "The Universal-International Orchestra")
    full = c(2, "The Universal-International Orchestra Conducted By Joseph Gershenson",
             "Little Brown Jug / A String Of Pearls")
    e = {"ocr_text": "Conducted By | JOSEPH GERSHENSON"}
    assert claude.fuller_credit(plain, [plain, full], e) is full
    assert claude.fuller_credit(plain, [plain, full], {"ocr_text": "DECCA"}) is plain
    nobody = c(3, "Unknown Artist", "The Three Little Pigs")
    assert claude.nobody_credited(nobody, {"artist": "The Rocking Horse Orchestra"})
    assert not claude.nobody_credited(nobody, {"artist": ""}, {"artist": "Various"})
    assert not claude.nobody_credited(
        nobody, {"artist": "Playhour Records (no artist credited)"}, {"label": "Playhouse Records"})
    assert not claude.nobody_credited(nobody, {"artist": "Playhour", "label": "Playhouse Records"})
    lady = c(4, "Unknown Artist", "My Fair Lady: Words And Music")
    assert not claude.nobody_credited(lady, {"artist": "My Fair Lady"})
    assert not claude.nobody_credited(plain, {"artist": "The Rocking Horse Orchestra"})


def test_a_soundtrack_is_found_by_its_long_title(monkeypatch):
    film = catalog.Candidate("master", 1, "William Goldstein", "Music From The Original Motion "
                             "Picture Soundtrack Bingo Long Traveling All Stars", None, 0.0)
    monkeypatch.setattr(catalog, "search", lambda *a, **k: [film])
    d = {"artist": "Billy Dee Williams", "title": "The Bingo Long Traveling All-Stars",
         "confident": True}
    e = {"ocr_text": "Original Motion Picture Soundtrack | BINGO LONG TRAVELING"}
    assert claude.soundtrack(None, d, e, {}) is film
    assert claude.soundtrack(None, {**d, "confident": False}, e, {}) is None
    assert claude.soundtrack(None, d, {"ocr_text": "BINGO LONG TRAVELING"}, {}) is None
    assert claude.soundtrack(None, {**d, "title": "Bingo Long"}, e, {}) is None


def test_a_label_number_act_and_side_name_a_single(monkeypatch):
    jack = catalog.Candidate("master", 1, "El Boy With The Ralph Sayho Calypso Singers",
                             "Jack, Jack, Jack / Tonight My Heart She Is Crying", None, 0.0)
    again = catalog.Candidate("master", 2, jack.artist, jack.title, None, 0.0)  # a pressing
    monkeypatch.setattr(catalog, "by_catno", lambda *a, **k: [jack, again])
    d = {"artist": "Ralph Sayho Calypso Singers", "title": "Jack, Jack, Jack", "confident": True}
    e = {"vlm_read": {"catalog_number": "RR-220"}}
    assert claude.spelled_label(None, d, e).text == jack.text
    assert claude.spelled_label(None, d, {}) is None
    assert claude.spelled_label(None, {**d, "title": "Calypso"}, e) is None
    assert claude.spelled_label(None, {**d, "artist": "Harry Belafonte"}, e) is None


def test_the_same_words_in_another_order_are_the_same_title(monkeypatch):
    rows = [catalog.Candidate("master", 1, "Various", "Greatest Western Hits, Vol. 1", None, 0.0),
            catalog.Candidate("master", 2, "Various", "Greatest Western Hits No. 2", None, 0.0)]
    monkeypatch.setattr(catalog, "search", lambda *a, **k: rows)
    d = {"artist": "Various Artists", "title": "Number Two Greatest Western Hits",
         "confident": True}
    e = {"ocr_text": "Number Two | GREATEST WESTERN HITS"}
    db = sqlite3.connect(":memory:")
    db.execute("create table releases (master_id, title)")
    assert claude.same_wording(db, d, e, {}) is rows[1]
    assert claude.same_wording(db, {**d, "confident": False}, e, {}) is None
    assert claude.same_wording(db, {**d, "artist": "Ray Price"}, e, {}) is None
    assert claude.same_wording(db, d, {"ocr_text": "HAWAII"}, {}) is None
    rows[:] = [catalog.Candidate("master", i, "Barry Manilow", "Barry Manilow", None, 0.0)
               for i in (3, 4)]
    db.executemany("insert into releases values (?, ?)",
                   [(3, "Barry Manilow I"), (4, "Barry Manilow II")])
    d = {"artist": "Barry Manilow", "title": "Barry Manilow I", "confident": True}
    assert claude.same_wording(db, d, {"ocr_text": "BARRY | MANILOW | I"}, {}) is rows[0]


def test_a_sure_pick_stands_when_the_print_bears_it_out():
    farce = catalog.Candidate("master", 1, "Smothers Brothers", "Tour De Farce: American History "
                              "And Other Unrelated Subjects", None, 0.0)
    d = {"artist": "The Smothers Brothers", "confident": True,
         "title": "Ahead of Their Time: American History and Other Unrelated Subjects"}
    e = {"ocr_text": "TOUR DE FARCE AMERICAN HISTORY AND OTHER UNRELATED SUBJECTS"}
    assert claude.printed_pick(None, d, e, farce)
    assert not claude.printed_pick(None, {**d, "confident": False}, e, farce)
    assert not claude.printed_pick(None, d, {"ocr_text": "AMERICAN HISTORY"}, farce)
    other = catalog.Candidate("master", 7, "The Smothers Brothers", "American History", None, 0.0)
    assert claude.printed_pick(None, d, e, farce, [farce])
    assert not claude.printed_pick(None, d, e, farce, [farce, other])  # which of their records?
    assert not claude.printed_pick(None, d, {**e, "candidates": [
        {"kind": "master", "id": "7", "artist": "The Smothers Brothers",
         "title": "American History"}]}, farce, [farce])
    best = catalog.Candidate("master", 8, "Smothers Brothers", "Golden Hits", None, 0.0)
    assert claude.printed_pick(None, d, e, farce, [farce, best])  # not what the sleeve says
    west = catalog.Candidate("release", 2, "The Longines Symphonette",
                             "The Treasury Of The Golden West Volume I", None, 0.0)
    assert not claude.printed_pick(
        None, {"title": "The Treasury of the Golden West", "confident": True},
        {"ocr_text": "THE TREASURY | OF THE | GOLDEN WEST | VOLUMETI"}, west)
    db = sqlite3.connect(":memory:")
    db.execute("create table releases (release_id, master_id, catno)")
    db.execute("insert into releases values (9, 3, '2050')")
    tux = catalog.Candidate("master", 3, "Unknown Artist",
                            "Tuxedo Junction - A Tribute To Glenn Miller", None, 0.0)
    d = {"artist": "Unknown Artist", "title": "Tuxedo Junction", "confident": True}
    assert claude.printed_pick(db, d, {"vlm_read": {"catalog_number": "R 2050"}}, tux)
    assert not claude.printed_pick(db, d, {"vlm_read": {"catalog_number": "R 2051"}}, tux)


def test_the_paid_step_searches_with_the_number_on_the_label(monkeypatch):
    """Coke Time (CEP-6144X): the first reading said CS-8141X, the label's close-up the number."""
    asked = []
    monkeypatch.setattr(claude.vlm, "candidates_for",
                        lambda con, d, ocr, cfg, **k: asked.append(d["catalog_number"]) or [])
    read = {"artist": "Eddie Fisher", "title": "I'm Walking Behind You",
            "catalog_number": "CS-8141X", "catalog_number_label": "CEP-6144X"}
    claude._cands(None, read, {}, {"label_number": True})
    claude._cands(None, read, {}, {})
    claude._cands(None, {**read, "catalog_number_label": None}, {}, {"label_number": True})
    assert asked == ["CEP-6144X", "CS-8141X", "CS-8141X"]
    assert read["catalog_number"] == "CS-8141X"


def test_an_unsure_name_that_contradicts_the_label_number_is_asked_again(monkeypatch):
    """CEP-6144X is on two Eddie Fisher EPs: the Coca-Cola one and the Planters one."""
    def single(i, title):
        return catalog.Candidate("release", i, "Eddie Fisher", title, 1953, 0.0)

    monkeypatch.setattr(claude.catalog, "by_catno", lambda con, n, limit=50: [
        single(1, "Coke Time"), single(2, "Coke Time"), single(3, "Planters Peanut Time")])

    class Says:
        stopped, prompts = False, []

        def __init__(self, choice, confident):
            self.reply = {"stop_reason": "end_turn", "text": json.dumps(
                {"choice": choice, "confident": confident})}

        def ask(self, crop, model, prompt):
            self.prompts.append(prompt)
            return self.reply

    polka = single(9, "Just Another Polka")
    e = {"ocr_text": "Drink | CEP-5144X | EDDIE FISHER",
         "vlm_read": {"catalog_number": "CS-8141X", "catalog_number_label": "CEP-6144X"}}

    def ask(says, entry=e, unsure=polka):
        got = claude.by_label_number(says, None, Path("x.jpg"), entry, "m", unsure)
        return got and got.title

    assert claude.by_label_number(Says(1, True), None, Path("x.jpg"), e, "m", polka).id == 1
    assert ask(Says(1, True)) == "Coke Time"
    assert "CEP-6144X" in Says.prompts[0] and "2. Eddie Fisher - Planters" in Says.prompts[0]
    assert ask(Says(1, False)) is None and ask(Says(0, True)) is None
    asked = len(Says.prompts)
    short = {**e, "vlm_read": {"catalog_number": "C-32A"}}
    assert ask(Says(1, True), short) == "Just Another Polka"
    assert ask(Says(1, True), unsure=single(2, "Coke Time")) == "Coke Time"
    assert ask(Says(1, True), {**e, "ocr_text": "PERRY COMO"}) == "Just Another Polka"
    assert len(Says.prompts) == asked


def test_a_label_number_outweighs_text_printed_the_other_way_round(con, run, monkeypatch):
    """The sampler's title runs upside down on its own label; its number finds the record."""
    sampler = catalog.Candidate("master", 5, "Various", "Perfect For Dancing Sampler", 1955, 0.0,
                                exact=True)
    monkeypatch.setattr(claude, "_cands", lambda *a: [sampler])
    monkeypatch.setattr(claude, "answer", lambda r: {
        "artist": "Various", "title": "Perfect For Dancing Sampler", "choice": 1,
        "confident": True})

    class Asked:
        def ask(self, *a):
            return None

    lines = [{"text": "PERFECT FOR DANCING SAMPLER", "upside_down": 0.99}]

    def pick(**cfg):
        return claude.try_model(Asked(), con, run / "crop_0001.jpg", entry(),
                                {**CFG, "max_upside_down_conf": 0.95, **cfg}, "m", lines)[0]

    assert pick() is None  # an LP: the sleeve flipped forward was read
    assert pick(upside_down_exact=True) is sampler
    sampler = catalog.Candidate("master", 5, "Various", "Perfect For Dancing Sampler", 1955, 0.0)
    assert pick(upside_down_exact=True) is None  # no number: the guard stands


def test_the_text_readers_record_returns_when_claude_reads_the_same_name():
    was = {"artist": "Robert Palmer", "title": "Addictions Volume 1", "master_id": "91096"}
    d = {"artist": "Robert Palmer", "title": "Addictions Volume I"}
    assert claude.same_as_text(d, {"overruled": was}).id == 91096
    assert claude.same_as_text({**d, "title": "Riptide"}, {"overruled": was}) is None
    assert claude.same_as_text(d, {}) is None
