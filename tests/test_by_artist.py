"""A tap on an artist's name: everything by them among one's own records."""
import json
import sqlite3

from crategoblin.web import by_artist
from test_place import make, upload, video  # the same made-up crate


def test_bands_behind_a_name_and_shared_credits_go_with_the_act():
    for credit in ("Dave Burgess & The Toppers", "Dave Burgess", "Dave Burgess (2)"):
        assert "dave burgess" in by_artist.acts(credit), credit
    assert "tex beneke" in by_artist.acts("Tex Beneke And His Orchestra")
    assert "steve miller" in by_artist.acts("The Steve Miller Band")
    assert {"paul kantner", "jefferson starship"} <= by_artist.acts("Paul Kantner, Jefferson Starship")
    # no single word is split off, and singers named after someone are their own act
    assert "simon" not in by_artist.acts("Simon & Garfunkel") and by_artist.acts("Various") == set()
    assert "ray charles" not in by_artist.acts("The Ray Charles Singers")


def test_other_names_come_from_the_artists_table(tmp_path):
    db = tmp_path / "artists.db"
    con = sqlite3.connect(db)
    con.executescript("create table artists (id integer, name text, realname text);"
                      "create table links (a integer, b integer, kind text);"
                      "create table variations (id integer, name text);")
    con.executemany("insert into artists values (?,?,'')", [
        (1, "Ronnie Self"), (2, "Ron Alias"), (3, "Barry"), (4, "Some Group")])
    con.executemany("insert into links values (?,?,?)", [
        (1, 2, "alias"), (3, 1, "alias"), (4, 1, "member")])
    con.executemany("insert into variations values (?,?)", [(1, "Ronny Self"), (1, "Other Orchestra")])
    con.commit()
    names = by_artist.Names(db).of("Ronnie Self")
    assert names == {"ronnie self", "ron alias", "ronny self"}
    assert by_artist.Names(None).of("Ronnie Self") == {"ronnie self"}
    assert by_artist.Names(None).of("Various") == set()
    rows = [{"r": r} for r in (
        {"artist": "Ronny Self", "title": "A"}, {"artist": "Ronnie Selfridge", "title": "B"},
        {"artist": "", "title": "", "check": True, "text": "45 RPM | RONNIE SELF | C"},
        {"artist": "X", "title": "D", "text": "RONNIE SELF"},          # sure of another: not listed
        {"artist": "Ronnie Self", "title": "E", "wrong_only": True})]  # ruled not by them
    by, seen = by_artist.find(rows, names)
    assert [x["r"]["title"] for x in by] == ["A"] and [x["r"]["title"] for x in seen] == [""]


def test_the_name_opens_the_page_and_shows_where_each_is(tmp_path):
    app, c, _ = make(tmp_path)
    job = upload(c, video(1))
    app.state.worker.run_one()
    recs = json.loads((app.state.store.run_dir(job) / "ranked.json").read_text())
    r = next(r for r in recs if r.get("title") and r.get("artist"))
    sheet = c.get(f"/jobs/{job}/sheet?t={r['t']:.1f}").text
    assert 'class="by" href="/artist?name=' in sheet
    assert 'data-go="/artist?name=' in c.get("/finds").text
    page = c.get("/artist", params={"name": r["artist"], "job": job}).text
    assert f"/jobs/{job}/sheet?t={r['t']:.1f}" in page and 'class="spot"' in page
    assert "Nothing by this artist" in c.get("/artist?name=Nobody+Known").text
    assert c.get("/artist").status_code == 200
