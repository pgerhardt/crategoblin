"""Stores and repeat visits ("bin sessions"), offline."""
import json
import re

from crategoblin.web import stores
from crategoblin.web.stores import Sighting, Stores, gone, history, joined, same_record
from crategoblin.web.visits import Visit, Visits
from test_visits import filmed, make, upload, video  # noqa: F401 - pytest fixture


def rec(kind, id_, artist, title, **kw):
    return {"kind": kind, "id": id_, "artist": artist, "title": title, "t": 1.0, **kw}


def test_records_match_by_album_then_name():
    a = rec("master", "10", "Julian Bream", "The Woods So Wild")
    assert same_record(a, rec("master", "10", "J. Bream", "Woods"))
    rel = rec("release", "77", "Bream", "Other name")
    assert not same_record(a, rel)
    assert same_record(a, rel, master_of=lambda rid: "10")          # its master, from the catalog
    unsure = rec("master", "99", "Julian Bream", "The Woods So Wild", check=True)
    assert same_record(a, unsure)                                    # by name
    assert not same_record(a, rec("master", "11", "Andrés Segovia", "The Woods So Wild"))
    hits = rec("master", "1", "Various", "Greatest Hits")
    assert not same_record(hits, rec("master", "2", "Various", "Greatest Hits"))  # too generic
    assert same_record(rec("master", "1", "Various", "Military Gold Collection"),
                       rec("master", "2", "Various", "Military Gold Collection", check=True))
    assert not same_record(hits, rec("master", "2", "Various", "Greatest Hits", check=True))


def visit(id_, started, name="", lat=None, lon=None):
    return Visit(id_, "me", name, lat, lon, started, None, "")


def test_history_new_and_gone():
    v1 = visit("a" * 12, 1.0)
    old = [Sighting(v1, 2, "j1", rec("master", "10", "Bream", "Woods So Wild")),
           Sighting(v1, 1, "j1", rec("master", "20", "Segovia", "My Favorite Works"))]
    now = [rec("master", "10", "Bream", "Woods So Wild"), rec("master", "30", "Kendalls", "Old Love")]
    assert history(now, old) == 1
    assert now[0]["seen_before"][0]["crate"] == 2 and not now[0]["new_here"]
    assert now[1]["new_here"] and now[1]["seen_before"] == []
    assert [s.r["id"] for s in gone(now, old)] == ["20"]


def test_same_store_by_name_or_where_filmed_not_where_started():
    a = visit("a" * 12, 1.0, "Hillcrest Hope Thrift Store")
    assert joined(a, visit("b" * 12, 2.0, "hillcrest hope thrift store"), 150)
    # started from the same car park, filmed 4 km apart
    x, y = visit("c" * 12, 1.0, "", 39.0, -105.0), visit("d" * 12, 2.0, "", 39.0, -105.0)
    assert joined(x, y, 150)
    assert not joined(x, y, 150, {x.id: (39.0, -105.0), y.id: (39.036, -105.0)})
    # two named shops next door to each other stay apart
    assert not joined(visit("e" * 12, 1, "Goodwill", 39.0, -105.0),
                      visit("f" * 12, 2, "Savers", 39.0, -105.0006), 150)


def test_stores_join_by_hand_and_keep_apart(tmp_path, filmed):  # noqa: F811
    app, _c, _ = make(tmp_path)
    vs = Visits(app.state.store)
    a = vs.start("", "Goodwill on Lamar")
    b = vs.start("", "Thrift Town")
    for v in (a, b):
        vs.add(f"job{v.id[:9]}", v.id)
    st = Stores(vs, 150, locate=lambda v: None)
    st.v.all = lambda owner: [vs.get(a.id), vs.get(b.id)]  # crates without jobs: listed anyway
    assert len(st.all("")) == 2
    st.link(b.id, a.id)
    assert [len(s.visits) for s in st.all("")] == [2]
    st.link(b.id, "-")
    assert len(st.all("")) == 2


def test_a_repeat_visit_shows_new_records_history_and_gone(tmp_path, filmed):  # noqa: F811
    app, c, _ = make(tmp_path)
    c.post("/visits", data={"name": "Goodwill on Lamar"})
    v1 = app.state.store.db.execute("select id from visits").fetchone()[0]
    filmed[1] = (1_000_100.0, 80.0)
    j1 = upload(c, video(1), "IMG_1.MOV", v1)
    while app.state.worker.run_one():
        pass
    assert "here</a>" not in c.get(f"/visits/{v1}").text      # a first visit: no history
    c.post("/visits", data={"name": "Goodwill on Lamar"})
    v2 = app.state.store.db.execute("select id from visits where id != ?", (v1,)).fetchone()[0]
    filmed[2] = (1_000_900.0, 80.0)
    j2 = upload(c, video(2), "IMG_2.MOV", v2)
    while app.state.worker.run_one():
        pass
    f = app.state.store.run_dir(j2) / "ranked.json"
    recs = json.loads(f.read_text())
    recs = [r for r in recs if r["title"] != "Love Is..."]      # sold since
    recs.append({**recs[0], "id": "5555", "title": "Brand New Arrival", "t": 30.0})
    f.write_text(json.dumps(recs))
    page = c.get(f"/visits/{v2}").text
    assert f'href="/stores/{v1}">visit 2 here' in page and ">New 1<" in page
    new = c.get(f"/visits/{v2}?view=records&only=new").text
    assert "Brand New Arrival" in new and "Concierto" not in new
    res = c.get(f"/jobs/{j2}/results").text
    assert "Seen here before" in res and f"/jobs/{j1}/results?open=" in res
    assert "New: not seen on an earlier visit" in res
    store = c.get(f"/stores/{v2}", follow_redirects=False)
    assert store.status_code == 303 and store.headers["location"] == f"/stores/{v1}"
    sp = c.get(f"/stores/{v1}").text
    assert sp.count('href="/visits/') == 2 and "Not seen this time" in sp
    gone_part = sp[sp.index("Not seen this time"):]
    assert "Love Is..." in gone_part and "Concierto" not in gone_part
    rows = re.findall(r'<a class="rec find".*?</a>', gone_part, re.DOTALL)
    assert len(rows) == 1


def test_another_persons_visits_are_never_this_store(tmp_path, filmed):  # noqa: F811
    app, c, _ = make(tmp_path)
    c.post("/visits", data={"name": "Goodwill on Lamar"})
    mine = app.state.store.db.execute("select id from visits").fetchone()[0]
    theirs = Visits(app.state.store).start("bob@example.com", "Goodwill on Lamar")
    assert c.get(f"/stores/{theirs.id}").status_code == 404
    assert c.post(f"/visits/{mine}/store", data={"to": theirs.id}).status_code == 404
    assert c.post(f"/visits/{theirs.id}/store", data={"to": "-"}).status_code == 404
    flow_stores = stores.Stores(Visits(app.state.store), 150)
    assert all(v.owner == "" for s in flow_stores.all("") for v in s.visits)
