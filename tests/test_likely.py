"""Names Review may confirm six at a time (identify/likely.py)."""
import json

from PIL import Image

from crategoblin.identify import likely


def row(t, why, title="Doo-Wop", artist="Dion & The Belmonts", **kw):
    return {"t": t, "crop": f"c{t}.jpg", "title": title, "artist": artist, "check": True, "why": why,
            "kind": "master", "id": str(int(t)), **kw}


def test_only_a_matched_name_read_off_the_record_fits():
    ok = ["artist differs"]
    assert likely.fits(row(1.0, ok))
    assert not likely.fits(row(1.0, ok, check=False))          # sure: nothing to confirm
    assert not likely.fits(row(1.0, ["no title read, name only"]))
    assert not likely.fits(row(1.0, ["not found on Discogs"]))
    assert not likely.fits(row(1.0, ok, kind="read"))
    assert not likely.fits(row(1.0, ok, title="Michael Johnson", artist="Michael Johnson"))


def test_both_questions_must_say_yes_and_the_match_must_be_the_one_asked_about(tmp_path):
    recs = [row(float(i), ["artist differs"], title=f"Title {i}") for i in (1, 2, 3)]
    for r in recs:
        Image.new("RGB", (60, 80)).save(tmp_path / r["crop"])

    def model(messages, cfg):
        said = messages[0]["content"][1]["text"]
        if "Title 2" in said:
            return '{"main": "no", "where": "main"}'
        if "Title 3" in said:
            return '{"main": "yes", "where": "behind"}'
        return '{"main": "yes", "where": "main"}'
    likely.ask(tmp_path, recs, {"model": "m"}, model)
    assert [bool(r.get("likely")) for r in likely.merge([dict(r) for r in recs], tmp_path)] == [
        True, False, False]
    moved = dict(recs[0], id="999")  # a later price run matched it to another album
    assert "likely" not in likely.merge([moved], tmp_path)[0]
    (tmp_path / likely.FILE).write_text("not json")
    assert "likely" not in likely.merge([dict(recs[0])], tmp_path)[0]
    assert json.loads(json.dumps(recs))  # rows stay plain data
